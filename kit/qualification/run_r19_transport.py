#!/usr/bin/env python3
"""R-19 "Genesis transport behaviour (O-1)" for PQC candidate R8, recorded in one run.

PQC R8 (frozen, tag v52.0.0-rc.5) reports R-19 as NOT RUN: "Not re-run by this package. Qualified
separately". Genesis Transport R3 (frozen, tag gtx-revB-r3) runs R-19 with PQC R8 over its transport.
This runner records that result against PQC R8 by hash, without touching either frozen candidate.
From the repository root:

    python3 -I -B kit/qualification/run_r19_transport.py <out_dir> [--trials N]

<out_dir> must not exist yet; its parent must. The runner creates it as a private directory (this user, mode 0700),
outside the repository and never the filesystem root. It never reuses, clears or deletes anything.
Steps:
  1. Snapshot every tracked file (SHA-256) and the Git status; both candidates' SHA256SUMS must equal their
     frozen tag values, and Genesis Transport R3 must pin exactly PQC R8's SHA256SUMS.
  2. Both candidates are copied into <out_dir>/verified/ and every copied file is checked against its
     candidate's SHA256SUMS (nothing missing, nothing extra). The qualification runs from these verified
     copies only, so nothing in the live checkout can affect it.
  3. The frozen Skyfall model is read from the core zip into <out_dir> (hash-pinned).
  4. The full Genesis Transport R3 qualification (verified copy) with --pqc on the verified PQC R8 copy: it
     verifies all 62 PQC R8 files against the pin, builds the PQC R8 native vault, and runs G-01..G-05 and
     R-19. It runs in its own process group; on timeout the whole group is stopped.
  5. From its reports: every item PASS (6/6), r19_integration R-19 PASS with all scenarios PASS, PQC package
     files verified 62/62 and unmodified, PQC SHA256SUMS pin = PQC R8.
  6. The verified copies are re-checked after the run, and the repository snapshot is taken again: every
     tracked file byte-identical, Git status unchanged.
R-19 is PASS only if every check passes. Any runner error is recorded as FAIL and the report is still
written: <out_dir>/R19_REPORT.json and .md. Nothing is written inside the repository.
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
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CORE = os.path.join(REPO, "core", "ZERVAN_ZERO_RevB_Instantiation_Candidate_2026-12-01")
SKYFALL_ZIP = os.path.join(CORE, "components", "03_Skyfall_RevB_R2.zip")
SKYFALL_MODEL_SHA256 = "228afd848aee399779b867c7174208fd77a25124da81964bcf610e878533b282"
CANDIDATES = {
    "pqc-r8": "f9ed1f77127a5094003c782f897bc801b929dc9bcd0935accd94f159d2d753a2",                # tag v52.0.0-rc.5
    "genesis-transport-r3": "ebe1051c71af4dff36c2240b0b372d902ba1305b69b0cdab9a5cfb5f4b3a798d",  # tag gtx-revB-r3
}
EXPECTED_ITEMS = ("G-01", "G-02", "G-03", "G-04", "G-05", "R-19")
QUAL_TIMEOUT = 7200  # covers the transport qualification's own 7,200 s allowance for R-19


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


def env():
    e = os.environ.copy()
    e["PYTHONDONTWRITEBYTECODE"] = "1"
    e.pop("PYTHONPATH", None)
    return e


def run(name, cmd, cwd, log_dir, timeout):
    """Run a fixed argument list (no shell) in its own process group; on timeout stop the whole group."""
    t = time.time()
    p = subprocess.Popen(cmd, cwd=cwd, env=env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         start_new_session=True)
    try:
        stdout, stderr = p.communicate(timeout=timeout)
        code = p.returncode
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        stdout, stderr = p.communicate()
        stderr = (stderr or "") + f"\nTIMEOUT after {timeout} s: process group stopped"
        code = -1
    with open(os.path.join(log_dir, name + ".log"), "w", encoding="utf-8") as f:
        f.write((stdout or "") + ("\n--- stderr ---\n" + stderr if stderr else ""))
    lines = [l.strip() for l in (stdout or "").splitlines() if l.strip()]
    return {"step": name, "exit": code, "seconds": round(time.time() - t, 1),
            "last_line": lines[-1][:200] if lines else ""}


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


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return 64
    trials = args[args.index("--trials") + 1] if "--trials" in args else "200"
    if not trials.isdigit() or int(trials) < 1:
        print("--trials must be a positive integer")
        return 2
    try:
        out = prepare_out(args[0])
    except SystemExit as exc:
        print(exc)
        return 2
    try:  # O_EXCL: fails if .lock exists in any form (file, link); a second run on this directory stops here
        fd = os.open(os.path.join(out, ".lock"), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("another R-19 run is using this output directory")
        return 2
    logs = os.path.join(out, "logs")
    os.makedirs(logs)

    rep = {"requirement": "R-19", "title": "Genesis transport behaviour (O-1)",
           "candidate": "candidates/pqc-r8 (frozen, tag v52.0.0-rc.5)",
           "transport": "candidates/genesis-transport-r3 (frozen, tag gtx-revB-r3)",
           "python": sys.version.split()[0], "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "steps": [], "candidate_sha256sums": {}}
    checks = []
    try:
        rep["commit"] = git("rev-parse", "HEAD").strip()
        rep["tree"] = git("rev-parse", "HEAD^{tree}").strip()
        before = snapshot()
        checks.append(("repository clean before the run", before["status"] == ""))
        for c, pinned in CANDIDATES.items():
            observed = sha(os.path.join(REPO, "candidates", c, "SHA256SUMS.txt"))
            rep["candidate_sha256sums"][c] = {"expected": pinned, "observed_before": observed}
            checks.append((f"{c} SHA256SUMS is the frozen tag's", observed == pinned))
        pin_src = open(os.path.join(REPO, "candidates", "genesis-transport-r3", "tools", "r19_integration.py"),
                       encoding="utf-8").read()
        m = re.search(r'PQC_SUMS_PIN\s*=\s*"([0-9a-f]{64})"', pin_src)
        checks.append(("Genesis Transport R3 pins exactly PQC R8's SHA256SUMS",
                       bool(m) and m.group(1) == CANDIDATES["pqc-r8"]))

        verified = os.path.join(out, "verified", "candidates")
        os.makedirs(verified)
        for c, pinned in CANDIDATES.items():
            shutil.copytree(os.path.join(REPO, "candidates", c), os.path.join(verified, c), symlinks=False)
            ok, detail = verify_copy(os.path.join(verified, c), pinned)
            rep["candidate_sha256sums"][c]["verified_copy_before"] = detail
            checks.append((f"verified copy of {c} before the run ({detail})", ok))

        model = os.path.join(out, "model.py")
        z = zipfile.ZipFile(SKYFALL_ZIP)
        names = [n for n in z.namelist() if n.endswith("skyfall/model.py")]
        b = z.read(names[0]) if len(names) == 1 else b""
        with open(model, "wb") as f:
            f.write(b)
        checks.append(("frozen Skyfall model hash", hashlib.sha256(b).hexdigest() == SKYFALL_MODEL_SHA256))

        gout = os.path.join(out, "gtx")
        gtx = os.path.join(verified, "genesis-transport-r3")
        pqc = os.path.join(verified, "pqc-r8")
        q = run("1_genesis_transport_r3_qualification",
                [sys.executable, "-I", "-B", os.path.join(gtx, "run_qualification.py"), gout,
                 "--model", model, "--pqc", pqc, "--trials", trials], out, logs, QUAL_TIMEOUT)
        rep["steps"].append(q)
        checks.append(("Genesis Transport R3 qualification completed (exit 0)", q["exit"] == 0))

        qr = load(os.path.join(gout, "QUALIFICATION_REPORT.json")) or {}
        items = qr.get("items") if isinstance(qr.get("items"), dict) else {}
        rep["transport_items"] = {k: (items.get(k) or {}).get("result") for k in EXPECTED_ITEMS}
        checks.append(("transport report: integrity PASS", qr.get("integrity") == "PASS"))
        checks.append(("transport report: G-01..G-05 and R-19 all PASS (6/6)",
                       all(rep["transport_items"][k] == "PASS" for k in EXPECTED_ITEMS)))

        r19 = load(os.path.join(gout, "r19_integration.json")) or {}
        pkg = r19.get("pqc_package") if isinstance(r19.get("pqc_package"), dict) else {}
        results = r19.get("results") if isinstance(r19.get("results"), dict) else {}
        rep["r19_scenarios"] = {k: (v.get("result") if isinstance(v, dict) else v) for k, v in results.items()}
        rep["pqc_package"] = {k: pkg.get(k) for k in ("candidate", "sha256sums_pin", "files_verified", "modified",
                                                      "vault_library_sha256")}
        checks.append(("r19_integration: R-19 PASS", r19.get("R-19") == "PASS"))
        checks.append(("r19_integration: every scenario PASS",
                       bool(rep["r19_scenarios"]) and all(v == "PASS" for v in rep["r19_scenarios"].values())))
        checks.append(("r19_integration: PQC pin = PQC R8 SHA256SUMS",
                       pkg.get("sha256sums_pin") == CANDIDATES["pqc-r8"]))
        checks.append(("r19_integration: 62 PQC R8 files verified, not modified",
                       pkg.get("files_verified") == 62 and pkg.get("modified") is False))

        for c, pinned in CANDIDATES.items():
            ok, detail = verify_copy(os.path.join(verified, c), pinned)
            rep["candidate_sha256sums"][c]["verified_copy_after"] = detail
            checks.append((f"verified copy of {c} unchanged after the run ({detail})", ok))
        after = snapshot()
        for c in CANDIDATES:
            rep["candidate_sha256sums"][c]["observed_after"] = sha(os.path.join(REPO, "candidates", c, "SHA256SUMS.txt"))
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
    rep["scope"] = "Virtual/model scope. Frozen candidates not modified. No promotion, no freeze, no cutover."
    with open(os.path.join(out, "R19_REPORT.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=1)
    sums = rep["candidate_sha256sums"]
    md = [f"# R-19 Genesis transport behaviour (O-1): {rep['result']}", "",
          f"Commit `{rep.get('commit')}` · tree `{rep.get('tree')}` · Python {rep['python']}", "",
          "| Candidate | SHA256SUMS expected | observed |", "|---|---|---|"] + \
         [f"| {c} | `{v.get('expected')}` | `{v.get('observed_before')}` |" for c, v in sums.items()] + \
         ["", "| Check | Result |", "|---|---|"] + [f"| {c['check']} | {c['result']} |" for c in rep["checks"]] + \
         ["", f"Transport items: {rep.get('transport_items')}", f"R-19 scenarios: {rep.get('r19_scenarios')}", "",
          rep["scope"]]
    with open(os.path.join(out, "R19_REPORT.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    for c in rep["checks"]:
        print(f"{c['result']:4}  {c['check']}")
    print(f"R-19 GENESIS TRANSPORT BEHAVIOUR: {rep['result']}")
    return 0 if rep["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
