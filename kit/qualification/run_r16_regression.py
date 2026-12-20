#!/usr/bin/env python3
"""R-16 "Existing regression still passes" for PQC candidate R8, run in one workspace.

PQC R8 (frozen, tag v52.0.0-rc.5) reports R-16 as NOT RUN: "No frozen file is modified or imported for
execution by this package. Frozen component verifiers were not re-run in this workspace." This runner
closes that gap without touching the frozen candidate. From the repository root:

    python3 -I -B kit/qualification/run_r16_regression.py <out_dir> [--trials N]

<out_dir> must not exist yet; its parent must. The runner creates it as a private directory (this user, mode 0700),
outside the repository and never the filesystem root. It never reuses, clears or deletes anything.
Steps, in one workspace, one process tree:
  1. Snapshot every tracked file (SHA-256) and the Git status of the repository.
  2. BEFORE: Zero core verifier (core/.../verify_zero.py) and slim verifier (kit/verify_slim.py).
  3. The frozen Skyfall model is read from the core zip into <out_dir> (hash-pinned).
  4. The full PQC R8 qualification (candidates/pqc-r8/run_qualification.py): native vault build, unit and
     security tests, ACVP and Wycheproof vectors, audits; then kit/tools/ci_gate.py on its report.
  5. AFTER: the same two frozen verifiers again, with the vault built and the qualification complete.
  6. Snapshot again: every tracked file byte-identical, Git status unchanged, PQC R8 SHA256SUMS intact.
R-16 is PASS only if every step passes. The result is written to <out_dir>/R16_REPORT.json and .md;
nothing is written inside the repository.
"""
import hashlib
import json
import os
import stat
import subprocess
import sys
import time
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CORE = os.path.join(REPO, "core", "ZERVAN_ZERO_RevB_Instantiation_Candidate_2026-12-01")
PQC = os.path.join(REPO, "candidates", "pqc-r8")
SKYFALL_ZIP = os.path.join(CORE, "components", "03_Skyfall_RevB_R2.zip")
SKYFALL_MODEL_SHA256 = "228afd848aee399779b867c7174208fd77a25124da81964bcf610e878533b282"
PQC_SUMS_SHA256 = "f9ed1f77127a5094003c782f897bc801b929dc9bcd0935accd94f159d2d753a2"  # tag v52.0.0-rc.5


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def git(*a):
    return subprocess.run(["git", "-C", REPO, *a], capture_output=True, text=True, check=True).stdout


def snapshot():
    files = [f for f in git("ls-files", "-z").split("\0") if f]
    return {
        "tracked_files": len(files),
        "digest": hashlib.sha256("\n".join(f"{sha(os.path.join(REPO, f))}  {f}" for f in files).encode()).hexdigest(),
        "status": git("status", "--porcelain", "--untracked-files=all"),
        "pqc_sums": sha(os.path.join(PQC, "SHA256SUMS.txt")),
    }


def env():
    e = os.environ.copy()
    e["PYTHONDONTWRITEBYTECODE"] = "1"
    e.pop("PYTHONPATH", None)
    return e


def run(name, cmd, cwd, log_dir, timeout=3600):
    """Run a fixed argument list (no shell). A timeout is recorded as a failed step, never an escape."""
    t = time.time()
    try:
        p = subprocess.run(cmd, cwd=cwd, env=env(), capture_output=True, text=True, timeout=timeout)
        stdout, stderr, code = p.stdout, p.stderr, p.returncode
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = f"TIMEOUT after {timeout} s"
        code = -1
    with open(os.path.join(log_dir, name + ".log"), "w", encoding="utf-8") as f:
        f.write(stdout + ("\n--- stderr ---\n" + stderr if stderr else ""))
    lines = [l.strip() for l in stdout.splitlines() if l.strip()]
    return {"step": name, "exit": code, "seconds": round(time.time() - t, 1),
            "last_line": lines[-1][:200] if lines else ""}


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


def verifiers(tag, log_dir):
    core = run(f"{tag}_core_verifier", [sys.executable, "-I", "-B", "verify_zero.py"], CORE, log_dir)
    core["pass"] = core["exit"] == 0 and core["last_line"].startswith("Canon promotion: False") and \
        "ZERO CORE: PASS" in open(os.path.join(log_dir, f"{tag}_core_verifier.log"), encoding="utf-8").read()
    slim = run(f"{tag}_slim_verifier", [sys.executable, "-I", "-B", "kit/verify_slim.py"], REPO, log_dir)
    slim["pass"] = slim["exit"] == 0 and slim["last_line"] == "SLIM ZERO: PASS"
    return [core, slim]


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return 64
    trials = args[args.index("--trials") + 1] if "--trials" in args else "200"
    if not trials.isdigit() or int(trials) < 1:
        print("--trials must be a positive integer")
        return 2
    try:  # a new private directory every run: a report left by an earlier run can never be read as this run's
        out = prepare_out(args[0])
    except SystemExit as exc:
        print(exc)
        return 2
    logs = os.path.join(out, "logs")
    os.makedirs(logs)
    rep = {"requirement": "R-16", "title": "Existing regression still passes",
           "candidate": "candidates/pqc-r8 (frozen, tag v52.0.0-rc.5)",
           "commit": git("rev-parse", "HEAD").strip(), "tree": git("rev-parse", "HEAD^{tree}").strip(),
           "python": sys.version.split()[0], "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "steps": []}
    checks = []

    before = snapshot()
    checks.append(("PQC R8 SHA256SUMS is the frozen tag's", before["pqc_sums"] == PQC_SUMS_SHA256))
    checks.append(("repository clean before the run", before["status"] == ""))

    pre = verifiers("1_before", logs)
    rep["steps"] += pre
    checks += [(f"BEFORE {s['step']}", s["pass"]) for s in pre]

    model = os.path.join(out, "model.py")
    z = zipfile.ZipFile(SKYFALL_ZIP)
    names = [n for n in z.namelist() if n.endswith("skyfall/model.py")]
    b = z.read(names[0]) if len(names) == 1 else b""
    with open(model, "wb") as f:
        f.write(b)
    checks.append(("frozen Skyfall model hash", hashlib.sha256(b).hexdigest() == SKYFALL_MODEL_SHA256))

    q = run("2_pqc_r8_qualification",
            [sys.executable, "-I", "-B", os.path.join(PQC, "run_qualification.py"), os.path.join(out, "pqc"),
             "--model", model, "--kat", os.path.join(REPO, "kit", "vectors", "acvp"),
             "--wycheproof", os.path.join(REPO, "kit", "vectors", "wycheproof"), "--trials", trials], REPO, logs)
    rep["steps"].append(q)
    checks.append(("PQC R8 qualification completed (exit 0)", q["exit"] == 0))
    report = os.path.join(out, "pqc", "QUALIFICATION_REPORT.json")
    gate = run("3_ci_gate", [sys.executable, "-I", "-B", os.path.join(REPO, "kit", "tools", "ci_gate.py"), report],
               REPO, logs)
    gate["pass"] = gate["exit"] == 0
    rep["steps"].append(gate)
    checks.append(("PQC R8 qualification produced its report", os.path.isfile(report)))
    checks.append(("CI gate on the PQC R8 report", gate["pass"]))
    if os.path.isfile(report):
        r = json.load(open(report, encoding="utf-8"))
        rep["pqc_r8_summary"] = r.get("summary")
        ut = r.get("unit_and_security_tests", {})
        rep["pqc_r8_tests"] = {k: ut.get(k) for k in ("total", "passed", "failed")}

    post = verifiers("4_after", logs)
    rep["steps"] += post
    checks += [(f"AFTER {s['step']}", s["pass"]) for s in post]

    after = snapshot()
    checks.append(("every tracked file byte-identical after the run", after["digest"] == before["digest"]))
    checks.append(("Git status unchanged after the run", after["status"] == before["status"]))
    checks.append(("PQC R8 SHA256SUMS unchanged", after["pqc_sums"] == before["pqc_sums"]))
    rep["snapshot"] = {"tracked_files": before["tracked_files"], "digest_before": before["digest"],
                       "digest_after": after["digest"]}

    rep["checks"] = [{"check": c, "result": "PASS" if ok else "FAIL"} for c, ok in checks]
    rep["result"] = "PASS" if all(ok for _, ok in checks) else "FAIL"
    rep["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    rep["scope"] = "Virtual/model scope. Frozen candidate not modified. No promotion, no freeze, no cutover."
    with open(os.path.join(out, "R16_REPORT.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=1)
    md = [f"# R-16 Existing regression still passes: {rep['result']}", "",
          f"Commit `{rep['commit']}` · tree `{rep['tree']}` · Python {rep['python']}", "",
          "| Check | Result |", "|---|---|"] + [f"| {c['check']} | {c['result']} |" for c in rep["checks"]] + \
         ["", f"PQC R8 summary: {rep.get('pqc_r8_summary')}; tests {rep.get('pqc_r8_tests')}", "", rep["scope"]]
    with open(os.path.join(out, "R16_REPORT.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    for c in rep["checks"]:
        print(f"{c['result']:4}  {c['check']}")
    print(f"R-16 EXISTING REGRESSION: {rep['result']}")
    return 0 if rep["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
