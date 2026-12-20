#!/usr/bin/env python3
"""DEV-1 for PQC candidate R8: the alternative control for A1.5 scope narrowing, tested on the frozen code.

PQC R8 (frozen, tag v52.0.0-rc.5) reports DEV-1 "In-session scope narrowing (A1.5 authorization refresh 0x04)" as
NOT IMPLEMENTED: a 0x04 record terminates the session and narrowing takes effect through a new handshake. The Human
Gate accepted that mechanism permanently (kit/qualification/DEV-1_DISPOSITION.md). R8's own suite never sends a 0x04
record; this runner tests that path without touching the frozen candidate. From the repository root:

    python3 -I -B kit/qualification/run_dev1_auth_refresh.py <out_dir>

<out_dir> must not exist yet; its parent must. The runner creates it as a private directory (this user, mode 0700),
outside the repository and never the filesystem root. It never reuses, clears or deletes anything. Steps:
  1. Snapshot every tracked file (SHA-256) and the Git status; R8's SHA256SUMS must equal its frozen tag value; R8's
     report must list DEV-1 as NOT IMPLEMENTED and kit/tools/ci_gate.py must admit exactly that status for DEV-1.
  2. R8 is copied into <out_dir>/verified/ and every copied file is checked against its SHA256SUMS. Everything
     below runs from that copy only. Its zpqc/session.py must hold exactly one 0x04 branch, and it must terminate.
  3. The R8 test-export vault is built from the verified copy (cargo --release --locked, as R8's own unit tests use).
  4. kit/qualification/test_dev1_auth_refresh.py (T-DEV1-01..09) runs against the verified copy: all must PASS.
     Its observations of the sending side are recorded in the report as measured facts.
  5. Mutation check: two mutant copies replace the 0x04 branch (ignore the record; rekey instead of terminating).
     The same tests must FAIL on each mutant.
  6. The verified copy is re-checked, and the repository snapshot is taken again: every tracked file byte-identical,
     Git status unchanged.
DEV-1 control is PASS only if every check passes. Any runner error is recorded as FAIL and the report is still
written: <out_dir>/DEV1_REPORT.json and .md. Nothing is written inside the repository.
"""
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import time
import traceback

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HERE = os.path.dirname(os.path.abspath(__file__))
TESTS = os.path.join(HERE, "test_dev1_auth_refresh.py")
R8 = "pqc-r8"
R8_SUMS = "f9ed1f77127a5094003c782f897bc801b929dc9bcd0935accd94f159d2d753a2"  # tag v52.0.0-rc.5
BRANCH = '            self.terminate("auth refresh not implemented in this candidate (narrowing requires new session)")\n'
MUTANTS = {"ignore_record": "            pass\n", "rekey_instead": "            self.start_rekey()\n"}
EXPECTED_TESTS = 9
TIMEOUT = 600  # per step; the workflow allows 60 min for the build plus three test runs


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def git(*a):
    return subprocess.run(["git", "-C", REPO, *a], capture_output=True, text=True, check=True).stdout


def snapshot():
    files = [f for f in git("ls-files", "-z").split("\0") if f]
    lines = []
    for f in files:
        p = os.path.join(REPO, f)
        lines.append(f"{sha(p) if os.path.isfile(p) else 'MISSING'}  {f}")
    return {"tracked_files": len(files), "digest": hashlib.sha256("\n".join(lines).encode()).hexdigest(),
            "status": git("status", "--porcelain", "--untracked-files=all")}


def verify_copy(root, pinned):
    """Every file under root must be listed in root/SHA256SUMS.txt with a matching hash, and the reverse."""
    sums = os.path.join(root, "SHA256SUMS.txt")
    if not os.path.isfile(sums) or sha(sums) != pinned:
        return False, "SHA256SUMS.txt missing or not the frozen tag's"
    want = {}
    for line in open(sums, encoding="utf-8").read().splitlines():
        if line.strip():
            h, rel = line.split("  ", 1)
            want[rel] = h
    have = set()
    for d, dirs, files in os.walk(root):
        for f in files:
            rel = os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/")
            if rel != "SHA256SUMS.txt":
                have.add(rel)
    if have != set(want):
        return False, f"file set differs (extra {sorted(have - set(want))[:2]}, missing {sorted(set(want) - have)[:2]})"
    bad = [rel for rel, h in want.items() if sha(os.path.join(root, rel)) != h]
    return (not bad), (f"{len(bad)} file(s) differ, e.g. {bad[0]}" if bad else f"{len(want)} files verified")


def env(extra=None):
    e = os.environ.copy()
    e["PYTHONDONTWRITEBYTECODE"] = "1"
    e.pop("PYTHONPATH", None)
    e.update(extra or {})
    return e


def run(name, cmd, cwd, log_dir, extra_env=None):
    """Run a fixed argument list (no shell) in its own process group; on timeout stop the whole group."""
    t = time.time()
    p = subprocess.Popen(cmd, cwd=cwd, env=env(extra_env), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         start_new_session=True)
    try:
        stdout, stderr = p.communicate(timeout=TIMEOUT)
        code = p.returncode
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        stdout, stderr = p.communicate()
        stderr = (stderr or "") + f"\nTIMEOUT after {TIMEOUT} s: process group stopped"
        code = -1
    with open(os.path.join(log_dir, name + ".log"), "w", encoding="utf-8") as f:
        f.write((stdout or "") + ("\n--- stderr ---\n" + stderr if stderr else ""))
    return {"step": name, "exit": code, "seconds": round(time.time() - t, 1)}


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def prepare_out(arg):
    """Create a new private output directory: owned by this user, mode 0700, outside the repository, not the root.
    Any path that already exists is refused, so this runner never reuses, clears or deletes anything, and no other
    user can write into (or, under a sticky /tmp or a fresh CI temp folder, rename) the directory while it runs."""
    out = os.path.realpath(arg)
    repo = os.path.realpath(REPO)
    if out == os.path.sep or os.path.dirname(out) == out:
        raise SystemExit("refusing to use the filesystem root as the output directory")
    if os.path.commonpath([out, repo]) in (out, repo):
        raise SystemExit("refusing to write inside (or above) the repository")
    if os.path.lexists(arg) or os.path.lexists(out):
        raise SystemExit("refusing an existing output path: give a new directory (this runner never reuses or deletes)")
    try:
        os.mkdir(out, 0o700)  # atomic: fails if anything appeared at this path in the meantime
    except OSError as exc:
        raise SystemExit(f"cannot create the output directory ({exc.strerror}); its parent must exist")
    os.chmod(out, 0o700)
    st = os.lstat(out)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or stat.S_IMODE(st.st_mode) != 0o700:
        raise SystemExit("output directory is not a private directory owned by this user")
    return out


def run_tests(name, root, lib, out, logs):
    res = os.path.join(out, name + ".json")
    step = run(name, [sys.executable, "-I", "-B", TESTS, root, res], out, logs, {"ZPQC_VAULT_LIB": lib})
    return step, load(res) or {}


def main():
    args = sys.argv[1:]
    if len(args) != 1:
        print(__doc__)
        return 64
    try:
        out = prepare_out(args[0])
    except SystemExit as exc:
        print(exc)
        return 2
    try:  # O_EXCL: fails if .lock exists in any form (file, link); a second run on this directory stops here
        fd = os.open(os.path.join(out, ".lock"), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("another DEV-1 run is using this output directory")
        return 2
    logs = os.path.join(out, "logs")
    os.makedirs(logs)

    rep = {"item": "DEV-1", "title": "In-session scope narrowing (A1.5 authorization refresh 0x04)",
           "disposition": "Accepted permanently by the Human Gate: control met by termination and a new handshake "
                          "(kit/qualification/DEV-1_DISPOSITION.md)",
           "candidate": "candidates/pqc-r8 (frozen, tag v52.0.0-rc.5)", "python": sys.version.split()[0],
           "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "steps": [],
           "candidate_sha256sums": {"expected": R8_SUMS}}
    checks = []
    try:
        rep["commit"] = git("rev-parse", "HEAD").strip()
        rep["tree"] = git("rev-parse", "HEAD^{tree}").strip()
        rep["test_file_sha256"] = sha(TESTS)
        before = snapshot()
        checks.append(("repository clean before the run", before["status"] == ""))
        observed = sha(os.path.join(REPO, "candidates", R8, "SHA256SUMS.txt"))
        rep["candidate_sha256sums"]["observed_before"] = observed
        checks.append(("pqc-r8 SHA256SUMS is the frozen tag's", observed == R8_SUMS))
        qr = load(os.path.join(REPO, "candidates", R8, "evidence", "QUALIFICATION_REPORT.json")) or {}
        row = [r for r in qr.get("requirements", []) if r.get("req") == "DEV-1"]
        rep["r8_report_dev1"] = row[0].get("result") if len(row) == 1 else None
        checks.append(("R8 report lists DEV-1 as NOT IMPLEMENTED", rep["r8_report_dev1"] == "NOT IMPLEMENTED"))
        gate = open(os.path.join(REPO, "kit", "tools", "ci_gate.py"), encoding="utf-8").read()
        checks.append(("ci_gate admits DEV-1 only as NOT IMPLEMENTED",
                       bool(re.search(r'"NOT IMPLEMENTED":\s*\{"DEV-1"\}', gate)) and gate.count('"DEV-1"') == 1))

        verified = os.path.join(out, "verified", R8)
        shutil.copytree(os.path.join(REPO, "candidates", R8), verified, symlinks=False)
        ok, detail = verify_copy(verified, R8_SUMS)
        rep["candidate_sha256sums"]["verified_copy_before"] = detail
        checks.append((f"verified copy of pqc-r8 before the run ({detail})", ok))
        src = open(os.path.join(verified, "zpqc", "session.py"), encoding="utf-8").read()
        lines = src.splitlines(keepends=True)
        idx = [i for i, l in enumerate(lines) if "C.REC_AUTH_REFRESH" in l]
        rep["code_branch"] = {"file": "candidates/pqc-r8/zpqc/session.py",
                              "lines": [i + 1 for i in idx] + ([idx[0] + 2] if len(idx) == 1 else [])}
        checks.append(("session.py has exactly one 0x04 branch, and it terminates",
                       len(idx) == 1 and idx[0] + 1 < len(lines) and lines[idx[0] + 1] == BRANCH
                       and src.count(BRANCH) == 1))

        tdir = os.path.join(out, "target-test-export")
        b = run("1_vault_build_test_export", ["cargo", "build", "--release", "--locked", "--features", "test-export",
                                              "--target-dir", tdir], os.path.join(verified, "native", "zvault"), logs)
        rep["steps"].append(b)
        lib = os.path.join(tdir, "release", "libzvault.so")
        built = b["exit"] == 0 and os.path.isfile(lib)
        rep["vault_test_export_sha256"] = sha(lib) if built else None
        checks.append(("R8 test-export vault built from the verified copy", built))

        step, res = run_tests("2_dev1_tests", verified, lib, out, logs)
        rep["steps"].append(step)
        rep["tests"] = res.get("tests", [])
        rep["observations"] = res.get("observations")
        checks.append((f"T-DEV1-01..09 on the verified copy: {res.get('passed')}/{res.get('total')} PASS",
                       step["exit"] == 0 and res.get("total") == EXPECTED_TESTS and res.get("passed") == EXPECTED_TESTS))

        rep["mutants"] = {}
        for name, repl in MUTANTS.items():
            mroot = os.path.join(out, "mutants", name)
            shutil.copytree(verified, mroot, symlinks=False)
            mp = os.path.join(mroot, "zpqc", "session.py")
            msrc = open(mp, encoding="utf-8").read()
            applied = msrc.count(BRANCH) == 1
            with open(mp, "w", encoding="utf-8") as f:
                f.write(msrc.replace(BRANCH, repl))
            mstep, mres = run_tests("3_mutant_" + name, mroot, lib, out, logs)
            rep["steps"].append(mstep)
            failed = [t["test"] for t in mres.get("tests", []) if t["result"] == "FAIL"]
            rep["mutants"][name] = {"replacement": repl.strip(), "applied": applied, "failed_tests": failed}
            checks.append((f"mutant '{name}' caught ({len(failed)} test(s) FAIL)",
                           applied and mstep["exit"] == 1 and mres.get("total") == EXPECTED_TESTS and bool(failed)))

        ok, detail = verify_copy(verified, R8_SUMS)
        rep["candidate_sha256sums"]["verified_copy_after"] = detail
        checks.append((f"verified copy of pqc-r8 unchanged after the run ({detail})", ok))
        after = snapshot()
        rep["candidate_sha256sums"]["observed_after"] = sha(os.path.join(REPO, "candidates", R8, "SHA256SUMS.txt"))
        checks.append(("every tracked file byte-identical after the run", after["digest"] == before["digest"]))
        checks.append(("Git status unchanged after the run", after["status"] == before["status"]))
        rep["snapshot"] = {"tracked_files": before["tracked_files"], "digest_before": before["digest"],
                           "digest_after": after["digest"]}
    except Exception as exc:  # any runner error is a recorded FAIL, never a missing report
        checks.append((f"runner error: {type(exc).__name__}: {exc}", False))
        rep["runner_error"] = traceback.format_exc()[-2000:]

    rep["checks"] = [{"check": c, "result": "PASS" if ok else "FAIL"} for c, ok in checks]
    rep["result"] = "PASS" if checks and all(ok for _, ok in checks) else "FAIL"
    rep["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    rep["scope"] = "Virtual/model scope. Frozen candidate not modified. No promotion, no freeze, no cutover."
    with open(os.path.join(out, "DEV1_REPORT.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=1)
    s = rep["candidate_sha256sums"]
    md = [f"# DEV-1 alternative control (A1.5 scope narrowing): {rep['result']}", "",
          f"Commit `{rep.get('commit')}` · tree `{rep.get('tree')}` · Python {rep['python']}", "",
          f"pqc-r8 SHA256SUMS expected `{s.get('expected')}` · observed `{s.get('observed_before')}`", "",
          "| Check | Result |", "|---|---|"] + [f"| {c['check']} | {c['result']} |" for c in rep["checks"]] + \
         ["", "| Test | Result |", "|---|---|"] + [f"| {t['test']} | {t['result']} |" for t in rep.get("tests", [])] + \
         ["", f"Mutants: {rep.get('mutants')}", "", f"Observations (measured, not checks): {rep.get('observations')}",
          "", rep["disposition"], "", rep["scope"]]
    with open(os.path.join(out, "DEV1_REPORT.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    for c in rep["checks"]:
        print(f"{c['result']:4}  {c['check']}")
    print(f"DEV-1 ALTERNATIVE CONTROL: {rep['result']}")
    return 0 if rep["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
