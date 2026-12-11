"""ZERVAN PQC R3 — B2 qualification runner (single command).
Usage: python3 -I -B run_qualification.py <out_dir outside the package> [--model <frozen skyfall/model.py>] [--trials N]
1. Integrity first: every file must match SHA256SUMS.txt; unlisted files or bytecode -> exit 2.
   Runtime pre-flight next: Python, cryptography and OpenSSL must match the qualified runtime -> otherwise exit 3.
2. Unit/security tests (unittest), P-256 audit, memory inspection (3 runs), Genesis check, performance + M1..M4.
3. Writes QUALIFICATION_REPORT.json and .md to out_dir. Exit 0 only if no FAIL is recorded."""
import hashlib
import json
import os
import subprocess
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.abspath(__file__))
EXCLUDE_TOP = {"evidence"}  # evidence from the delivered run is listed in SHA256SUMS but is output, not input


def integrity():
    sums = {}
    for line in open(os.path.join(ROOT, "SHA256SUMS.txt"), encoding="utf-8"):
        h, p = line.rstrip("\n").split("  ", 1)
        sums[p] = h
    problems = []
    seen = set()
    for dp, dn, fn in os.walk(ROOT):
        for d in dn:
            if d == "__pycache__":
                problems.append("bytecode directory: " + os.path.relpath(os.path.join(dp, d), ROOT))
        for f in fn:
            rel = os.path.relpath(os.path.join(dp, f), ROOT).replace(os.sep, "/")
            if rel == "SHA256SUMS.txt":
                continue
            if f.endswith((".pyc", ".pyo")):
                problems.append("bytecode: " + rel)
                continue
            if rel not in sums:
                problems.append("unlisted file: " + rel)
                continue
            seen.add(rel)
            if hashlib.sha256(open(os.path.join(ROOT, rel), "rb").read()).hexdigest() != sums[rel]:
                problems.append("hash mismatch: " + rel)
    for p in sums:
        if p not in seen:
            problems.append("missing file: " + p)
    return problems


ID_MAP = {}

# Qualified runtime (R3 pre-flight). Evidence is only meaningful for the runtime it was produced on.
REQUIRED_RUNTIME = {"python": "3.13", "cryptography": "50.0.1", "openssl": "OpenSSL 4.0.2"}


def runtime_preflight():
    """Returns (runtime, problems). Versions come from tools/p256_audit.py --runtime in a child process, so this runner
    never imports anything outside the A1.7 import allowlist."""
    rt, problems = {"python": None, "cryptography": None, "openssl": None}, []
    r = subprocess.run([sys.executable, "-I", "-B", os.path.join(ROOT, "tools", "p256_audit.py"), "--runtime"],
                       capture_output=True, text=True)
    try:
        rt.update(json.loads(r.stdout.strip().splitlines()[-1]))
    except (ValueError, IndexError):
        problems.append("runtime inventory failed: %s" % (r.stderr.strip().splitlines() or ["no output"])[-1])
        rt["python"] = sys.version.split()[0]
    try:
        from cryptography.hazmat.primitives.asymmetric import mldsa, mlkem
        mlkem.MLKEM768PrivateKey.generate()
        mldsa.MLDSA65PrivateKey.generate()
        rt["mlkem768_mldsa65"] = "available"
    except Exception as e:  # noqa: BLE001
        rt["mlkem768_mldsa65"] = "unavailable"
        problems.append("ML-KEM-768 / ML-DSA-65 unavailable: %s" % type(e).__name__)
    if not (rt["python"] == REQUIRED_RUNTIME["python"] or rt["python"].startswith(REQUIRED_RUNTIME["python"] + ".")):
        problems.append("python %s, required %s.x" % (rt["python"], REQUIRED_RUNTIME["python"]))
    if rt["cryptography"] is not None and rt["cryptography"] != REQUIRED_RUNTIME["cryptography"]:
        problems.append("cryptography %s, required %s" % (rt["cryptography"], REQUIRED_RUNTIME["cryptography"]))
    o = rt["openssl"]
    if o is not None and not (o == REQUIRED_RUNTIME["openssl"] or o.startswith(REQUIRED_RUNTIME["openssl"] + " ")):
        problems.append("%s, required %s" % (o, REQUIRED_RUNTIME["openssl"]))
    return rt, problems


def run_unittests():
    sys.path.insert(0, os.path.join(ROOT, "tests"))
    sys.path.insert(0, ROOT)
    loader = unittest.defaultTestLoader
    suite = loader.discover(os.path.join(ROOT, "tests"), pattern="test_*.py", top_level_dir=os.path.join(ROOT, "tests"))
    results = []

    class R(unittest.TextTestResult):
        def addSuccess(self, t):
            super().addSuccess(t)
            results.append((t.id(), "PASS", ""))

        def addFailure(self, t, err):
            super().addFailure(t, err)
            results.append((t.id(), "FAIL", self._exc_info_to_string(err, t)[-600:]))

        def addError(self, t, err):
            super().addError(t, err)
            results.append((t.id(), "FAIL", self._exc_info_to_string(err, t)[-600:]))

    runner = unittest.TextTestRunner(resultclass=R, verbosity=0, stream=open(os.devnull, "w"))
    runner.run(suite)
    out = []
    for tid, res, msg in results:
        name = tid.split(".")[-1]
        ids = []
        parts = name.split("_")
        i = 0
        while i < len(parts):
            if parts[i] == "T" and i + 2 < len(parts):
                ids.append("T-%s-%s" % (parts[i + 1], parts[i + 2]))
                i += 3
            else:
                i += 1
        out.append({"test": tid, "ids": ids, "result": res, "detail": msg})
    return out


def tool(script, *args):
    t = time.time()
    r = subprocess.run([sys.executable, "-I", "-B", os.path.join(ROOT, "tools", script), *args],
                       capture_output=True, text=True)
    return {"rc": r.returncode, "stdout": r.stdout.strip()[-400:], "stderr": r.stderr.strip()[-800:],
            "seconds": round(time.time() - t, 1)}


def main():
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        sys.exit(64)
    out = os.path.abspath(a[0])
    if out == ROOT or out.startswith(ROOT + os.sep):
        print("refusing to write reports inside the package")
        sys.exit(2)
    model = a[a.index("--model") + 1] if "--model" in a else ""
    trials = int(a[a.index("--trials") + 1]) if "--trials" in a else 1000
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    sys.dont_write_bytecode = True
    probs = integrity()
    if probs:
        print("INTEGRITY FAIL")
        for p in probs:
            print(" ", p)
        sys.exit(2)
    runtime, rprobs = runtime_preflight()
    if rprobs:
        print("RUNTIME PRE-FLIGHT FAIL (qualified runtime: %s)" % REQUIRED_RUNTIME)
        for p in rprobs:
            print(" ", p)
        print("  Install the pinned runtime (repo requirements.txt) or use the repo Codespace / CI.")
        sys.exit(3)
    os.makedirs(out, exist_ok=True)
    rep = {"package": os.path.basename(ROOT), "integrity": "PASS", "runtime": runtime,
           "runtime_preflight": "PASS", "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    ut = run_unittests()
    rep["unit_and_security_tests"] = {"total": len(ut), "passed": sum(1 for x in ut if x["result"] == "PASS"),
                                      "failed": sum(1 for x in ut if x["result"] == "FAIL"), "tests": ut}
    rep["tools"] = {}
    rep["tools"]["p256_audit"] = tool("p256_audit.py", os.path.join(out, "p256_audit.json"))
    for k in (1, 2, 3):
        rep["tools"]["memscan_%d" % k] = tool("memscan.py", os.path.join(out, "memscan_run%d.json" % k))
    rep["tools"]["genesis_check"] = tool("genesis_check.py", model, os.path.join(out, "genesis_check.json"))
    rep["tools"]["perf"] = tool("perf.py", os.path.join(out, "perf.json"), str(trials))
    load = lambda f: json.load(open(os.path.join(out, f))) if os.path.exists(os.path.join(out, f)) else None  # noqa
    p256, gen, perf = load("p256_audit.json"), load("genesis_check.json"), load("perf.json")
    mem = [load("memscan_run%d.json" % k) for k in (1, 2, 3)]

    def ut_status(prefixes):
        sel = [x for x in ut if any(i.startswith(p) for i in x["ids"] for p in prefixes)]
        if not sel:
            return "NOT RUN", 0
        return ("PASS" if all(x["result"] == "PASS" for x in sel) else "FAIL"), len(sel)

    M = []

    def req(rid, text, status, evidence):
        M.append({"req": rid, "requirement": text, "result": status, "evidence": evidence})

    s, n = ut_status(["T-P256", "T-HS-07"])
    req("R-01", "Single suite, no P-256 enabled anywhere",
        "PASS" if p256 and p256["result"] == "PASS" and s == "PASS" else "FAIL",
        "p256_audit.json (enabled paths: %s); T-HS-07" % (p256 and p256["enabled_p256_paths"]))
    s, n = ut_status(["T-DSA"])
    req("R-02", "ML-DSA-65 conformance (hedged, context strings)", "NOT RUN",
        "Round-trip/size/context/hedged tests %s (%d). Official FIPS 204 / ACVP known-answer vectors were not "
        "available offline: KAT NOT RUN." % (s, n))
    s, n = ut_status(["T-KEM"])
    req("R-03", "ML-KEM-768 conformance and input validation", "NOT RUN",
        "Round-trip/size, invalid ek, implicit rejection %s (%d). FIPS 203 / ACVP KATs NOT RUN (vectors unavailable "
        "offline)." % (s, n))
    s, n = ut_status(["T-KDF", "T-AEAD"])
    req("R-04", "HKDF-SHA-384 and AES-256-GCM conformance", s,
        "AES-256-GCM published vectors (McGrew-Viega cases 13/14); HKDF-SHA-384 cross-checked against an independent "
        "implementation (RFC 5869 publishes no SHA-384 vectors). %d tests" % n)
    s, n = ut_status(["T-HS", "T-AUTH-01", "T-AUTH-03", "T-LOSS-10"])
    req("R-05", "Mutual authentication, MITM/substitution/replay rejection", s, "%d tests" % n)
    s, n = ut_status(["T-ENV-01", "T-ENV-03", "T-GEN-01", "T-GEN-02"])
    req("R-06", "Exact byte layout 381/127/4 and Genesis serialization", s, "%d tests" % n)
    s, n = ut_status(["T-ENV-06"])
    req("R-07", "Identity and turnover authenticated (AAD)", s, "%d tests" % n)
    s, n = ut_status(["T-NONCE"])
    req("R-08", "Nonce uniqueness, no resume, limits", s, "%d tests" % n)
    s, n = ut_status(["T-ENV-04", "T-ENV-05"])
    req("R-09", "Replay/reorder/duplicate window; reflection", s, "%d tests" % n)
    s, n = ut_status(["T-REV"])
    m1ok = perf and perf["M1_revocation_T_polling_s"]["meets_proposal"] and perf["M2_enforcement_E_s"]["meets_proposal"]
    req("R-10", "Revocation T = D + E within proposed targets", "PASS" if s == "PASS" and m1ok else "FAIL",
        "%d tests; perf.json M1/M2 over %s trials (protocol time on simulator)" % (n, trials))
    s, n = ut_status(["T-FAIL"])
    m3ok = perf and perf["M3_failclosed_unreachable"]["meets_requirement"]
    req("R-11", "Fail-closed on every failure path", "PASS" if s == "PASS" and m3ok else "FAIL",
        "%d tests; perf.json M3 %s/%s trials" % (n, perf and perf["M3_failclosed_unreachable"]["trials_meeting_all_conditions"], trials))
    s, n = ut_status(["T-RK"])
    req("R-12", "Rekey, interrupted rekey, drain, epoch boundary", s,
        "%d tests (no loss, reorder/duplication cases); loss cases under R-20" % n)
    e2 = all(m and m["result"] == "PASS" for m in mem)
    req("R-13", "Secrets zeroized, never persisted (Z2/Z3, E1-E3)", "FAIL",
        "E2 memory inspection %s in %d/3 runs (positive control found live keys each run); E3 core dumps disabled in "
        "the test process; Z2 guaranteed cleansing NOT MET in Python by design; Z3 page locking NOT IMPLEMENTED. "
        "Forward secrecy remains INTENDED, not QUALIFIED." % ("found no surviving copies" if e2 else "found copies",
                                                             sum(1 for m in mem if m and m["result"] == "PASS")))
    g3 = gen and gen["T-GEN-03"]["result"]
    req("R-14", "Genesis integration unchanged (1,542 / 48.1875 / 4 x 128 / 381-127-4)",
        "PASS" if g3 == "PASS" else ("NOT RUN" if g3 == "NOT RUN" else "FAIL"),
        "genesis_check.json T-GEN-03 against the frozen Skyfall R2 model (parsed, not executed)")
    req("R-15", "Performance measured, not claimed", "PASS" if perf else "NOT RUN",
        "perf.json: host wall-clock primitives/envelope/handshake; M1-M4 protocol time")
    req("R-16", "Existing regression still passes", "NOT RUN",
        "No frozen file is modified or imported for execution by this package. Frozen component verifiers were not "
        "re-run in this workspace.")
    s, n = ut_status(["T-RDY"])
    req("R-17", "Session start and readiness recovery", s, "%d tests" % n)
    s, n = ut_status(["T-G5", "T-COMP", "T-PROV"])
    req("R-18", "G5 trust bootstrap, cutover/rollback verification, signed provenance", s, "%d tests" % n)
    req("R-19", "Genesis transport behaviour (O-1)", "NOT RUN", "genesis_check.json T-GEN-04: no running Genesis "
        "transport in the frozen packages")
    s, n = ut_status(["T-LOSS", "T-POL"])
    m4 = perf and perf["M4_completion_5pct_loss"]
    rates = {k: perf[k]["handshake_success_rate"] for k in perf if k.startswith("M4_completion_") and k.endswith("loss")} \
        if perf else {}
    rk5 = m4 and m4["rekey_first_attempt_success_rate"]
    meets = bool(m4) and m4["handshake_success_rate"] >= 0.999 and rk5 is not None and rk5 >= 0.999
    req("R-20", "Loss recovery (F8; R3.3 carousel + R3.4 hs_id binding and monotonic deadlines)",
        "PASS" if s == "PASS" and meets else "FAIL",
        "%d tests (T-LOSS-01..10, T-POL-01..03 incl. 01b); perf.json M4 at 5%% loss: handshake %.1f%%, first-attempt rekey %.1f%% over %s trials "
        "(proposed acceptance >= 99.9%% each; Human Gate sets the final value). Handshake success by loss: %s"
        % (n, 100 * m4["handshake_success_rate"] if m4 else -1, 100 * (rk5 or 0), trials,
           ", ".join("%s=%.3f" % (k.replace("M4_completion_", ""), v) for k, v in sorted(rates.items()))))
    req("DEV-1", "In-session scope narrowing (A1.5 authorization refresh 0x04)", "NOT IMPLEMENTED",
        "A 0x04 record terminates the session; narrowing requires a new handshake. Fail-safe deviation.")
    rep["requirements"] = M
    rep["summary"] = {k: sum(1 for r in M if r["result"] == k) for k in ("PASS", "FAIL", "NOT RUN", "NOT IMPLEMENTED")}
    rep["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    json.dump(rep, open(os.path.join(out, "QUALIFICATION_REPORT.json"), "w"), indent=2)
    md = ["# ZERVAN PQC R3 — B2 Qualification Report", "",
          "Integrity: PASS · Runtime pre-flight: PASS (Python %s, cryptography %s, %s) · Unit/security tests: %d/%d PASS"
          % (runtime["python"], runtime["cryptography"], runtime["openssl"],
             rep["unit_and_security_tests"]["passed"], rep["unit_and_security_tests"]["total"]), "",
          "| Req | Requirement | Result | Evidence |", "|---|---|---|---|"]
    for r in M:
        md.append("| %s | %s | %s | %s |" % (r["req"], r["requirement"], r["result"], r["evidence"].replace("|", "/")))
    md += ["", "Summary: " + ", ".join("%s %d" % kv for kv in rep["summary"].items())]
    open(os.path.join(out, "QUALIFICATION_REPORT.md"), "w").write("\n".join(md) + "\n")
    print("\n".join(md))
    sys.exit(0 if rep["summary"]["FAIL"] == 0 and rep["unit_and_security_tests"]["failed"] == 0 else 1)


if __name__ == "__main__":
    main()
