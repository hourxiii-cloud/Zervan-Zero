#!/usr/bin/env python3
"""Build the PQC R8 cutover build (candidates/pqc-r8-cutover) from frozen PQC R8, deterministically.

Human Gate approval (2026-12-20): the cutover candidate is frozen R8 with the Human Gate's master gate key (K3)
fingerprint pinned, plus the envelope policy and module on main. This tool makes the package part. From the repository
root, on a clean checkout:

    python3 -I -B kit/cutover/make_cutover_build.py --fingerprint <96 hex> --work <new_dir>

What it changes relative to frozen R8 (candidates/pqc-r8, tag v52.0.0-rc.5), and nothing else:
  1. zpqc/trust_root.py   PROD_ROOT_FP = None  ->  PROD_ROOT_FP = bytes.fromhex("<fingerprint>")
  2. tests/test_custody.py T-O6-17's "assertIsNone(TR.PROD_ROOT_FP)" (true only while the pin is empty) becomes a check
                           that the built pin is exactly this fingerprint and is not a test key
  3. CUTOVER_BUILD.md      new: what this build is and how it was made
  4. evidence/             replaced by this build's own qualification run (R8's evidence is about R8, not this build)
  5. SHA256SUMS.txt        regenerated over the result
The fingerprint must be 48 bytes (96 hex), and neither the test root nor any test signing key. Then the full R8
qualification runs on the new package (same command as R-16), kit/tools/ci_gate.py must pass on its report, and
kit/cutover/check_cutover_build.py must PASS. <new_dir> must not exist; it holds the run's logs and output.
"""
import hashlib
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import time
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC = os.path.join(REPO, "candidates", "pqc-r8")
DST = os.path.join(REPO, "candidates", "pqc-r8-cutover")
R8_SUMS = "f9ed1f77127a5094003c782f897bc801b929dc9bcd0935accd94f159d2d753a2"  # tag v52.0.0-rc.5
SKYFALL_ZIP = os.path.join(REPO, "core", "ZERVAN_ZERO_RevB_Instantiation_Candidate_2026-12-01", "components",
                           "03_Skyfall_RevB_R2.zip")
SKYFALL_MODEL_SHA256 = "228afd848aee399779b867c7174208fd77a25124da81964bcf610e878533b282"  # as R-16
TRUST_OLD = "PROD_ROOT_FP = None  # bytes (48) -- set only in the Human Gate's cutover build\n"
TRUST_NEW = 'PROD_ROOT_FP = bytes.fromhex("{fp}")  # Human Gate cutover build: master gate key (K3) fingerprint\n'
TEST_OLD = "        self.assertIsNone(TR.PROD_ROOT_FP)  # the real root is pinned only in the Human Gate's cutover build\n"
TEST_NEW = ("        # cutover build: the pin as built (read from the source, since a production-build harness may reset it)\n"
            "        self.assertIn('PROD_ROOT_FP = bytes.fromhex(\"{fp}\")', open(TR.__file__, encoding=\"utf-8\").read())\n"
            "        self.assertNotIn(bytes.fromhex(\"{fp}\"), TR.TEST_DENY)\n")
TIMEOUT = 7200


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def git(*a):
    return subprocess.run(["git", "-C", REPO, *a], capture_output=True, text=True, check=True).stdout


def write_sums(root):
    files = sorted(os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/")
                   for d, _, fs in os.walk(root) for f in fs)
    files = [f for f in files if f != "SHA256SUMS.txt"]
    with open(os.path.join(root, "SHA256SUMS.txt"), "w", encoding="utf-8") as f:
        f.write("".join(f"{sha(os.path.join(root, p))}  {p}\n" for p in files))


def prepare_out(arg):
    out = os.path.realpath(arg)
    repo = os.path.realpath(REPO)
    if out == os.path.sep or os.path.dirname(out) == out:
        raise SystemExit("refusing to use the filesystem root as the work directory")
    if os.path.commonpath([out, repo]) in (out, repo):
        raise SystemExit("refusing a work directory inside (or above) the repository")
    if os.path.lexists(arg) or os.path.lexists(out):
        raise SystemExit("refusing an existing work path: give a new directory")
    os.mkdir(out, 0o700)
    os.chmod(out, 0o700)
    st = os.lstat(out)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or stat.S_IMODE(st.st_mode) != 0o700:
        raise SystemExit("work directory is not a private directory owned by this user")
    return out


def run(cmd, cwd, log):
    p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         start_new_session=True)
    try:
        out, _ = p.communicate(timeout=TIMEOUT)
        code = p.returncode
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        out, _ = p.communicate()
        code = -1
    with open(log, "w", encoding="utf-8") as f:
        f.write(out or "")
    return code, out or ""


def main():
    a = sys.argv[1:]
    if len(a) != 4 or a[0] != "--fingerprint" or a[2] != "--work":
        print(__doc__)
        return 64
    fp = a[1].strip().lower()
    if not re.fullmatch(r"[0-9a-f]{96}", fp):
        print("fingerprint must be exactly 96 hex characters (SHA-384, 48 bytes)")
        return 2
    sys.path.insert(0, SRC)
    import zpqc.trust_root as TR  # noqa: E402  (frozen R8's pins, read only)
    sys.path.pop(0)
    if bytes.fromhex(fp) == TR.TEST_ROOT_FP or bytes.fromhex(fp) in TR.TEST_DENY:
        print("refusing: that fingerprint is a TEST key, not the Human Gate's master gate key")
        return 2
    if git("status", "--porcelain", "--untracked-files=all"):
        print("repository not clean")
        return 2
    if sha(os.path.join(SRC, "SHA256SUMS.txt")) != R8_SUMS:
        print("frozen R8 SHA256SUMS is not the tag's value")
        return 2
    if os.path.lexists(DST):
        print(f"{os.path.relpath(DST, REPO)} already exists; nothing written")
        return 2
    try:
        work = prepare_out(a[3])
    except SystemExit as exc:
        print(exc)
        return 2

    shutil.copytree(SRC, DST, symlinks=False, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for rel, old, new in (("zpqc/trust_root.py", TRUST_OLD, TRUST_NEW.format(fp=fp)),
                          ("tests/test_custody.py", TEST_OLD, TEST_NEW.format(fp=fp))):
        p = os.path.join(DST, rel)
        s = open(p, encoding="utf-8").read()
        if s.count(old) != 1:
            print(f"{rel}: expected text not found exactly once; aborting")
            shutil.rmtree(DST)
            return 1
        with open(p, "w", encoding="utf-8") as f:
            f.write(s.replace(old, new))
    with open(os.path.join(DST, "CUTOVER_BUILD.md"), "w", encoding="utf-8") as f:
        f.write(f"""# PQC R8 cutover build

Frozen PQC R8 (`candidates/pqc-r8`, tag `v52.0.0-rc.5`, SHA256SUMS `{R8_SUMS}`) with the Human Gate's master gate
key (K3) fingerprint pinned in `zpqc/trust_root.py`. Built by `kit/cutover/make_cutover_build.py` (Human Gate approval
2026-12-20). Differences from frozen R8, and nothing else (checked by `kit/cutover/check_cutover_build.py`):

1. `zpqc/trust_root.py`: `PROD_ROOT_FP = bytes.fromhex("{fp}")`
2. `tests/test_custody.py`: T-O6-17 checks the built pin is exactly this fingerprint and not a test key (frozen R8
   asserted the pin was empty).
3. This file.
4. `evidence/`: this build's own qualification run.
5. `SHA256SUMS.txt`: regenerated.

The README is R8's, unchanged: where it says the production pin is empty, this build differs only as listed above.
Not frozen, not qualified until the Human Gate says so. Virtual/model scope.
""")
    write_sums(DST)  # provisional: R8's evidence, so the package's own integrity check passes before the run

    model = os.path.join(work, "model.py")
    z = zipfile.ZipFile(SKYFALL_ZIP)
    names = [n for n in z.namelist() if n.endswith("skyfall/model.py")]
    mb = z.read(names[0]) if len(names) == 1 else b""
    if hashlib.sha256(mb).hexdigest() != SKYFALL_MODEL_SHA256:
        print("frozen Skyfall model hash mismatch; nothing run")
        return 1
    with open(model, "wb") as f:
        f.write(mb)
    qout = os.path.join(work, "pqc")
    code, console = run([sys.executable, "-I", "-B", os.path.join(DST, "run_qualification.py"), qout,
                         "--model", model, "--kat", os.path.join(REPO, "kit", "vectors", "acvp"),
                         "--wycheproof", os.path.join(REPO, "kit", "vectors", "wycheproof"), "--trials", "200"],
                        REPO, os.path.join(work, "qualification.log"))
    print(f"qualification exit {code}")
    if code != 0:
        print("qualification failed; package left in place for inspection, not sealed (see the work directory log)")
        return 1
    gate, gout = run([sys.executable, "-I", "-B", os.path.join(REPO, "kit", "tools", "ci_gate.py"),
                      os.path.join(qout, "QUALIFICATION_REPORT.json")], REPO, os.path.join(work, "ci_gate.log"))
    print(gout.strip())
    if gate != 0:
        print("ci_gate failed; package not sealed")
        return 1

    ev = os.path.join(DST, "evidence")
    keep = sorted(os.listdir(ev))
    shutil.rmtree(ev)
    os.mkdir(ev)
    for name in keep:
        if name == "run_console.log":
            with open(os.path.join(ev, name), "w", encoding="utf-8") as f:
                f.write(console)
        elif os.path.isfile(os.path.join(qout, name)):
            shutil.copy2(os.path.join(qout, name), os.path.join(ev, name))
        else:
            print(f"qualification output lacks evidence file {name}; package not sealed")
            return 1
    for d, ds, fs in os.walk(DST):
        for x in list(ds):
            if x == "__pycache__":
                shutil.rmtree(os.path.join(d, x))
                ds.remove(x)
    write_sums(DST)
    print(f"cutover build written: {os.path.relpath(DST, REPO)}  SHA256SUMS {sha(os.path.join(DST, 'SHA256SUMS.txt'))}")
    code, out = run([sys.executable, "-I", "-B", os.path.join(REPO, "kit", "cutover", "check_cutover_build.py"), fp],
                    REPO, os.path.join(work, "check.log"))
    print(out.strip())
    return code


if __name__ == "__main__":
    raise SystemExit(main())
