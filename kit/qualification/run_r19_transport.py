#!/usr/bin/env python3
"""R-19 "Genesis transport behaviour (O-1)" for PQC candidate R8, recorded in one run.

PQC R8 (frozen, tag v52.0.0-rc.5) reports R-19 as NOT RUN: "Not re-run by this package. Qualified
separately". Genesis Transport R3 (frozen, tag gtx-revB-r3) runs R-19 with PQC R8 over its transport.
This runner records that result against PQC R8 by hash, without touching either frozen candidate.
From the repository root:

    python3 -I -B kit/qualification/run_r19_transport.py <out_dir> [--trials N]

<out_dir> must be outside the repository. Steps:
  1. Snapshot every tracked file (SHA-256) and the Git status; both candidates' SHA256SUMS must equal
     their frozen tag values, and Genesis Transport R3 must pin exactly PQC R8's SHA256SUMS.
  2. The frozen Skyfall model is read from the core zip into <out_dir> (hash-pinned).
  3. The full Genesis Transport R3 qualification with --pqc candidates/pqc-r8: it verifies all 62 PQC R8
     files against the pin, builds the PQC R8 native vault, and runs G-01..G-05 and R-19.
  4. From its reports: every item PASS (6/6), r19_integration R-19 PASS with all scenarios PASS, PQC
     package files verified 62/62 and unmodified, PQC SHA256SUMS pin = PQC R8.
  5. Snapshot again: every tracked file byte-identical, Git status unchanged.
R-19 is PASS only if every check passes. Written to <out_dir>/R19_REPORT.json and .md; nothing is
written inside the repository.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CORE = os.path.join(REPO, "core", "ZERVAN_ZERO_RevB_Instantiation_Candidate_2026-12-01")
PQC = os.path.join(REPO, "candidates", "pqc-r8")
GTX = os.path.join(REPO, "candidates", "genesis-transport-r3")
SKYFALL_ZIP = os.path.join(CORE, "components", "03_Skyfall_RevB_R2.zip")
SKYFALL_MODEL_SHA256 = "228afd848aee399779b867c7174208fd77a25124da81964bcf610e878533b282"
PQC_SUMS_SHA256 = "f9ed1f77127a5094003c782f897bc801b929dc9bcd0935accd94f159d2d753a2"  # tag v52.0.0-rc.5
GTX_SUMS_SHA256 = "ebe1051c71af4dff36c2240b0b372d902ba1305b69b0cdab9a5cfb5f4b3a798d"  # tag gtx-revB-r3
EXPECTED_ITEMS = ("G-01", "G-02", "G-03", "G-04", "G-05", "R-19")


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
        "gtx_sums": sha(os.path.join(GTX, "SHA256SUMS.txt")),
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


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return 64
    out = os.path.realpath(args[0])
    repo = os.path.realpath(REPO)
    if out == repo or out.startswith(repo + os.sep) or repo.startswith(out + os.sep):
        print("refusing to write inside (or above) the repository")
        return 2
    trials = args[args.index("--trials") + 1] if "--trials" in args else "200"
    if not trials.isdigit() or int(trials) < 1:
        print("--trials must be a positive integer")
        return 2
    # Fresh output every run: a report left by an earlier run can never be read as this run's.
    for stale in ("logs", "gtx", "model.py", "R19_REPORT.json", "R19_REPORT.md"):
        sp = os.path.join(out, stale)
        if os.path.islink(sp) or os.path.isfile(sp):
            os.remove(sp)
        elif os.path.isdir(sp):
            shutil.rmtree(sp)
    logs = os.path.join(out, "logs")
    os.makedirs(logs, exist_ok=True)
    rep = {"requirement": "R-19", "title": "Genesis transport behaviour (O-1)",
           "candidate": "candidates/pqc-r8 (frozen, tag v52.0.0-rc.5)",
           "transport": "candidates/genesis-transport-r3 (frozen, tag gtx-revB-r3)",
           "commit": git("rev-parse", "HEAD").strip(), "tree": git("rev-parse", "HEAD^{tree}").strip(),
           "python": sys.version.split()[0], "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "steps": []}
    checks = []

    before = snapshot()
    checks.append(("repository clean before the run", before["status"] == ""))
    checks.append(("PQC R8 SHA256SUMS is the frozen tag's", before["pqc_sums"] == PQC_SUMS_SHA256))
    checks.append(("Genesis Transport R3 SHA256SUMS is the frozen tag's", before["gtx_sums"] == GTX_SUMS_SHA256))
    pin_src = open(os.path.join(GTX, "tools", "r19_integration.py"), encoding="utf-8").read()
    m = re.search(r'PQC_SUMS_PIN\s*=\s*"([0-9a-f]{64})"', pin_src)
    checks.append(("Genesis Transport R3 pins exactly PQC R8's SHA256SUMS", bool(m) and m.group(1) == PQC_SUMS_SHA256))

    model = os.path.join(out, "model.py")
    z = zipfile.ZipFile(SKYFALL_ZIP)
    names = [n for n in z.namelist() if n.endswith("skyfall/model.py")]
    b = z.read(names[0]) if len(names) == 1 else b""
    with open(model, "wb") as f:
        f.write(b)
    checks.append(("frozen Skyfall model hash", hashlib.sha256(b).hexdigest() == SKYFALL_MODEL_SHA256))

    gout = os.path.join(out, "gtx")
    q = run("1_genesis_transport_r3_qualification",
            [sys.executable, "-I", "-B", os.path.join(GTX, "run_qualification.py"), gout,
             "--model", model, "--pqc", PQC, "--trials", trials], REPO, logs)
    rep["steps"].append(q)
    checks.append(("Genesis Transport R3 qualification completed (exit 0)", q["exit"] == 0))

    qr = load(os.path.join(gout, "QUALIFICATION_REPORT.json")) or {}
    items = qr.get("items", {}) if isinstance(qr.get("items"), dict) else {}
    rep["transport_items"] = {k: items.get(k, {}).get("result") for k in EXPECTED_ITEMS}
    checks.append(("transport report: integrity PASS", qr.get("integrity") == "PASS"))
    checks.append(("transport report: G-01..G-05 and R-19 all PASS (6/6)",
                   all(rep["transport_items"][k] == "PASS" for k in EXPECTED_ITEMS)))

    r19 = load(os.path.join(gout, "r19_integration.json")) or {}
    pkg = r19.get("pqc_package", {}) if isinstance(r19.get("pqc_package"), dict) else {}
    results = r19.get("results", {}) if isinstance(r19.get("results"), dict) else {}
    rep["r19_scenarios"] = {k: (v.get("result") if isinstance(v, dict) else v) for k, v in results.items()}
    rep["pqc_package"] = {k: pkg.get(k) for k in ("candidate", "sha256sums_pin", "files_verified", "modified",
                                                  "vault_library_sha256")}
    checks.append(("r19_integration: R-19 PASS", r19.get("R-19") == "PASS"))
    checks.append(("r19_integration: every scenario PASS",
                   bool(rep["r19_scenarios"]) and all(v == "PASS" for v in rep["r19_scenarios"].values())))
    checks.append(("r19_integration: PQC pin = PQC R8 SHA256SUMS", pkg.get("sha256sums_pin") == PQC_SUMS_SHA256))
    checks.append(("r19_integration: 62 PQC R8 files verified, not modified",
                   pkg.get("files_verified") == 62 and pkg.get("modified") is False))

    after = snapshot()
    checks.append(("every tracked file byte-identical after the run", after["digest"] == before["digest"]))
    checks.append(("Git status unchanged after the run", after["status"] == before["status"]))
    checks.append(("both candidates' SHA256SUMS unchanged",
                   after["pqc_sums"] == before["pqc_sums"] and after["gtx_sums"] == before["gtx_sums"]))
    rep["snapshot"] = {"tracked_files": before["tracked_files"], "digest_before": before["digest"],
                       "digest_after": after["digest"]}

    rep["checks"] = [{"check": c, "result": "PASS" if ok else "FAIL"} for c, ok in checks]
    rep["result"] = "PASS" if all(ok for _, ok in checks) else "FAIL"
    rep["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    rep["scope"] = "Virtual/model scope. Frozen candidates not modified. No promotion, no freeze, no cutover."
    with open(os.path.join(out, "R19_REPORT.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=1)
    md = [f"# R-19 Genesis transport behaviour (O-1): {rep['result']}", "",
          f"Commit `{rep['commit']}` · tree `{rep['tree']}` · Python {rep['python']}", "",
          "| Check | Result |", "|---|---|"] + [f"| {c['check']} | {c['result']} |" for c in rep["checks"]] + \
         ["", f"Transport items: {rep['transport_items']}", f"R-19 scenarios: {rep['r19_scenarios']}", "",
          rep["scope"]]
    with open(os.path.join(out, "R19_REPORT.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    for c in rep["checks"]:
        print(f"{c['result']:4}  {c['check']}")
    print(f"R-19 GENESIS TRANSPORT BEHAVIOUR: {rep['result']}")
    return 0 if rep["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
