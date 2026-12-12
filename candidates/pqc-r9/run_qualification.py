"""ZERVAN PQC R3 — B2 qualification runner, candidate R9 (single command).
Usage: python3 -I -B run_qualification.py <out_dir outside the package> [--model <frozen skyfall/model.py>] [--kat <ACVP vectors dir>] [--wycheproof <Wycheproof vectors dir>] [--trials N]
1. Integrity first: every file must match SHA256SUMS.txt; unlisted files or bytecode -> exit 2.
2. Native vault build (R5): cargo build --release --locked of native/zvault, three times, into out_dir (never into the
   package): production, test-export (unit tests, memory inspection, KATs, mutation check) and the scrub-disabled
   negative control for the memory test. Runtime pre-flight: Python, rustc/cargo, and the reference cryptography/OpenSSL
   used by tests must match the qualified runtime; a failed build or mismatch -> exit 3.
3. Unit/security tests, P-256 audit, production vault audit, memory inspection (3 runs + negative control), Genesis
   check, ACVP known-answer tests, policy mutation check, performance + M1..M4.
4. Writes QUALIFICATION_REPORT.json and .md to out_dir. Exit 0 only if no FAIL is recorded."""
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

# Qualified runtime (R3 pre-flight, R5 adds the Rust toolchain). Evidence is only meaningful for the runtime it was
# produced on. cryptography/OpenSSL are test references only in R5 (independent HKDF cross-check).
REQUIRED_RUNTIME = {"python": "3.13", "cryptography": "50.0.1", "openssl": "OpenSSL 4.0.2", "rustc": "1.97.0",
                    "cargo": "1.97.0"}


def check_runtime(rt):
    """Pure comparison against REQUIRED_RUNTIME. Fail closed: a missing or unreadable value is a mismatch."""
    problems = []
    py, cr, ossl = rt.get("python"), rt.get("cryptography"), rt.get("openssl")
    if not (isinstance(py, str) and (py == REQUIRED_RUNTIME["python"] or py.startswith(REQUIRED_RUNTIME["python"] + "."))):
        problems.append("python %r, required %s.x" % (py, REQUIRED_RUNTIME["python"]))
    if cr != REQUIRED_RUNTIME["cryptography"]:
        problems.append("cryptography %r, required %s" % (cr, REQUIRED_RUNTIME["cryptography"]))
    if not (isinstance(ossl, str) and (ossl == REQUIRED_RUNTIME["openssl"] or
                                       ossl.startswith(REQUIRED_RUNTIME["openssl"] + " "))):
        problems.append("openssl %r, required %s" % (ossl, REQUIRED_RUNTIME["openssl"]))
    for tool_name in ("rustc", "cargo"):
        v = rt.get(tool_name)
        if not (isinstance(v, str) and v.startswith(tool_name + " " + REQUIRED_RUNTIME[tool_name] + " ")):
            problems.append("%s %r, required %s" % (tool_name, v, REQUIRED_RUNTIME[tool_name]))
    return problems


BUILDS = (("production", []), ("test-export", ["--features", "test-export"]),
          ("control-no-scrub", ["--features", "control-no-scrub"]))


def build_vault(out):
    """cargo build --release --locked, run from native/zvault so rust-toolchain.toml applies. Returns (libs, problems,
    toolchain versions). Build output goes to out/target-<name>; the package itself is never written."""
    src = os.path.join(ROOT, "native", "zvault")
    libs, problems, ver = {}, [], {}
    for t in ("rustc", "cargo"):
        try:
            r = subprocess.run([t, "--version"], cwd=src, capture_output=True, text=True)
            ver[t] = r.stdout.strip() or None
        except OSError:
            ver[t] = None
    for name, feat in BUILDS:
        tdir = os.path.join(out, "target-" + name)
        r = subprocess.run(["cargo", "build", "--release", "--locked", "--target-dir", tdir] + feat, cwd=src,
                           capture_output=True, text=True)
        lib = os.path.join(tdir, "release", "libzvault.so")
        if r.returncode != 0 or not os.path.isfile(lib):
            problems.append("vault build %s failed: %s" % (name, (r.stderr.strip().splitlines() or ["?"])[-1]))
            continue
        libs[name] = {"path": lib, "sha256": hashlib.sha256(open(lib, "rb").read()).hexdigest()}
    return libs, problems, ver


def runtime_preflight(ver):
    """Returns (runtime, problems). Versions come from tools/p256_audit.py --runtime in a child process, so this runner
    imports no cryptography module at all (A1.7)."""
    rt, problems = {"python": None, "cryptography": None, "openssl": None}, []
    rt.update(ver)
    r = subprocess.run([sys.executable, "-I", "-B", os.path.join(ROOT, "tools", "p256_audit.py"), "--runtime"],
                       capture_output=True, text=True)
    try:
        rt.update(json.loads(r.stdout.strip().splitlines()[-1]))
    except (ValueError, IndexError):
        problems.append("runtime inventory failed: %s" % (r.stderr.strip().splitlines() or ["no output"])[-1])
        rt["python"] = sys.version.split()[0]
    problems += check_runtime(rt)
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


def tool(script, *args, lib=None, env_extra=None):
    t = time.time()
    env = dict(os.environ)
    if lib:
        env["ZPQC_VAULT_LIB"] = lib
    env.update(env_extra or {})
    r = subprocess.run([sys.executable, "-I", "-B", os.path.join(ROOT, "tools", script), *args],
                       capture_output=True, text=True, env=env)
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
    kat = a[a.index("--kat") + 1] if "--kat" in a else ""
    wyc = a[a.index("--wycheproof") + 1] if "--wycheproof" in a else ""
    trials = int(a[a.index("--trials") + 1]) if "--trials" in a else 1000
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    sys.dont_write_bytecode = True
    probs = integrity()
    if probs:
        print("INTEGRITY FAIL")
        for p in probs:
            print(" ", p)
        sys.exit(2)
    os.makedirs(out, exist_ok=True)
    libs, bprobs, ver = build_vault(out)
    runtime, rprobs = runtime_preflight(ver)
    if rprobs or bprobs:
        print("RUNTIME PRE-FLIGHT FAIL (qualified runtime: %s)" % REQUIRED_RUNTIME)
        for p in bprobs + rprobs:
            print(" ", p)
        print("  Install the pinned runtime (repo requirements.txt, native/zvault/rust-toolchain.toml) or use the repo "
              "Codespace / CI.")
        sys.exit(3)
    prod, test_lib, ctl_lib = (libs[n]["path"] for n in ("production", "test-export", "control-no-scrub"))
    rep = {"package": os.path.basename(ROOT), "integrity": "PASS", "runtime": runtime,
           "runtime_preflight": "PASS", "vault_builds": libs,
           "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    os.environ["ZPQC_VAULT_LIB"] = test_lib  # unit tests run in this process against the test-export build
    ut = run_unittests()
    rep["unit_and_security_tests"] = {"total": len(ut), "passed": sum(1 for x in ut if x["result"] == "PASS"),
                                      "failed": sum(1 for x in ut if x["result"] == "FAIL"), "tests": ut}
    rep["tools"] = {}
    rep["tools"]["p256_audit"] = tool("p256_audit.py", os.path.join(out, "p256_audit.json"), lib=prod)
    rep["tools"]["vault_audit"] = tool("vault_audit.py", prod, os.path.join(out, "vault_audit.json"))
    for k in (1, 2, 3):
        rep["tools"]["memscan_%d" % k] = tool("memscan.py", os.path.join(out, "memscan_run%d.json" % k), lib=test_lib)
    rep["tools"]["memscan_control"] = tool("memscan.py", os.path.join(out, "memscan_control.json"), "--control",
                                           lib=test_lib, env_extra={"ZPQC_VAULT_CONTROL_LIB": ctl_lib})
    rep["tools"]["genesis_check"] = tool("genesis_check.py", model, os.path.join(out, "genesis_check.json"))
    rep["tools"]["acvp_kat"] = tool("acvp_kat.py", kat, os.path.join(out, "acvp_kat.json"), lib=test_lib)
    rep["tools"]["wycheproof_kat"] = tool("wycheproof_kat.py", wyc, os.path.join(out, "wycheproof_kat.json"),
                                          lib=test_lib)
    rep["tools"]["mutation_check"] = tool("mutation_check.py", os.path.join(out, "mutation_check.json"), lib=test_lib)
    rep["tools"]["perf"] = tool("perf.py", os.path.join(out, "perf.json"), str(trials), lib=prod)
    load = lambda f: json.load(open(os.path.join(out, f))) if os.path.exists(os.path.join(out, f)) else None  # noqa
    p256, gen, perf = load("p256_audit.json"), load("genesis_check.json"), load("perf.json")
    katr, mut = load("acvp_kat.json"), load("mutation_check.json")
    mem = [load("memscan_run%d.json" % k) for k in (1, 2, 3)]
    memc, vaud = load("memscan_control.json"), load("vault_audit.json")
    wyr = load("wycheproof_kat.json")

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
    def kat_part(k):
        if not katr or katr.get("result_" + k) is None:
            return "NOT RUN", "ACVP KAT tool produced no result"
        res = katr["result_" + k]
        if katr.get("reason"):
            return res, "ACVP KATs %s: %s" % (res, katr["reason"])
        sm = katr["summary_" + k]
        nr = sorted({r["reason"] for r in katr["rows"] if r["set"].startswith("ML-KEM" if k == "fips203" else "ML-DSA")
                     and r["not_runnable"]})
        xc = (", sigGen cross-check (expected signature verifies) %d/%d" % (sm["crosscheck_passed"], sm["crosscheck_ran"])
              if sm.get("crosscheck_ran") else "")
        return res, ("ACVP KATs through the native vault (%s; vectors %s): %d vectors, %d run, %d passed, %d failed, "
                     "%d not runnable, %d unhandled%s%s"
                     % (katr["source"], katr["vectors_integrity"], sm["vectors"], sm["ran"], sm["passed"], sm["failed"],
                        sm["not_runnable"], sm["unhandled"], xc, (". Not runnable: " + "; ".join(nr)) if nr else ""))

    def combine(unit_status, kat_status):
        if unit_status == "FAIL" or kat_status == "FAIL":
            return "FAIL"
        return "PASS" if unit_status == "PASS" and kat_status == "PASS" else "NOT RUN"
    k4, e4 = kat_part("fips204")
    req("R-02", "ML-DSA-65 conformance (hedged, context strings)", combine(s, k4),
        "Round-trip/size/context/hedged tests %s (%d). %s. acvp_kat.json" % (s, n, e4))
    s, n = ut_status(["T-KEM"])
    k3, e3 = kat_part("fips203")
    req("R-03", "ML-KEM-768 conformance and input validation", combine(s, k3),
        "Round-trip/size, invalid ek, implicit rejection %s (%d). %s. acvp_kat.json" % (s, n, e3))
    s, n = ut_status(["T-KDF", "T-AEAD"])
    req("R-04", "HKDF-SHA-384 and AES-256-GCM conformance", s,
        "Run in the native vault. AES-256-GCM published vectors (McGrew-Viega cases 13/14) and tag/AAD/sequence "
        "rejection; the whole key schedule (PRK_hs, PRK_rk, PRK_app, session id, finished MACs, all epoch outputs) "
        "cross-checked against an independent reference (hashlib HMAC extract + cryptography HKDFExpand; RFC 5869 "
        "publishes no SHA-384 vectors). %d tests" % n)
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
    ctl_ok = bool(memc) and memc["result"] == "DETECTS RESIDUE"
    va_ok = bool(vaud) and vaud["result"] == "PASS"
    s, n = ut_status(["T-VLT"])
    r13 = "PASS" if e2 and ctl_ok and va_ok and s == "PASS" else "FAIL"
    req("R-13", "Secrets zeroized, never persisted (Z2/Z3, E1-E3)", r13,
        "Native vault (Rust, RustCrypto crates pinned in Cargo.lock): secrets only in an mlock'd, MADV_DONTDUMP, "
        "MADV_WIPEONFORK arena and on an mlock'd, MADV_DONTDUMP vault-thread stack that is overwritten after every "
        "operation (fork only while the vault is idle: pthread_atfork); "
        "slots zeroized on release; Python holds opaque typed handles only. E2 memory inspection: %d/3 runs PASS "
        "(12 targets incl. KEM seeds, shared secrets, PRKs, epoch 0 and 1 keys and rekey secrets; 0 copies; positive "
        "control found only in the vault arena); negative control with the stack scrub disabled: %s. Production audit "
        "(vault_audit.json): %s (no test/KAT entry points, arena and stack Locked == Size, VmFlags arena lo/dd/wf and "
        "stack lo/dd, zero "
        "vault-thread heap allocations over a full session, no secret left after teardown). Vault unit tests T-VLT "
        "%s (%d). E3: core dumps disabled in the test process and the vault memory is excluded from dumps."
        % (sum(1 for m in mem if m and m["result"] == "PASS"), memc and memc["result"],
           vaud and vaud["result"], s, n))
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
    req("R-19", "Genesis transport behaviour (O-1)", "NOT RUN", "Not re-run by this package. Qualified separately in "
        "candidates/genesis-transport-r1 (6/6 PASS; Human Gate accepted the evidence; independent GitHub reproduction "
        "deferred, not waived).")
    s, n = ut_status(["T-LOSS", "T-POL"])
    m4 = perf and perf["M4_completion_5pct_loss"]
    rates = {k: perf[k]["handshake_success_rate"] for k in perf if k.startswith("M4_completion_") and k.endswith("loss")} \
        if perf else {}
    rk5 = m4 and m4["rekey_first_attempt_success_rate"]
    meets = bool(m4) and m4["handshake_success_rate"] >= 0.999 and rk5 is not None and rk5 >= 0.999
    req("R-20", "Loss recovery (F8; R3.3 carousel + R3.4 hs_id binding and monotonic deadlines)",
        "PASS" if s == "PASS" and meets and mut and mut["result"] == "PASS" else "FAIL",
        "%d tests (T-LOSS-01..10, T-POL-01..03 incl. 01b); mutation_check.json %s; perf.json M4 at 5%% loss: handshake %.1f%%, first-attempt rekey %.1f%% over %s trials "
        "(proposed acceptance >= 99.9%% each; Human Gate sets the final value). Handshake success by loss: %s"
        % (n, mut["result"] if mut else "NOT RUN", 100 * m4["handshake_success_rate"] if m4 else -1, 100 * (rk5 or 0), trials,
           ", ".join("%s=%.3f" % (k.replace("M4_completion_", ""), v) for k, v in sorted(rates.items()))))
    if not wyr or wyr.get("result") is None:
        r21, e21 = "NOT RUN", "Wycheproof tool produced no result"
    elif wyr.get("reason"):
        r21, e21 = wyr["result"], "Wycheproof %s: %s" % (wyr["result"], wyr["reason"])
    else:
        sm = wyr["summary"]
        r21 = wyr["result"]
        e21 = ("Wycheproof edge cases through the native vault (%s; vectors %s): %d tests, %d run, %d passed, %d failed, "
               "%d not applicable (%s). Observed: valid %d accepted / %d mismatch / %d rejected / %d error; invalid %d rejected / "
               "%d accepted / %d mismatch / %d error (an invalid vector passes only if rejected with an input-rejection "
               "code; oracle self-check %s). wycheproof_kat.json"
               % (wyr["source"], wyr["vectors_integrity"], sm["tests"], sm["ran"], sm["passed"], sm["failed"],
                  sm["not_applicable"], "; ".join(wyr["na_allowed"].values()),
                  sm["outcomes"]["valid"]["accepted"], sm["outcomes"]["valid"]["mismatch"],
                  sm["outcomes"]["valid"]["rejected"], sm["outcomes"]["valid"]["error"],
                  sm["outcomes"]["invalid"]["rejected"], sm["outcomes"]["invalid"]["accepted"],
                  sm["outcomes"]["invalid"]["mismatch"], sm["outcomes"]["invalid"]["error"],
                  wyr.get("oracle_selfcheck", {}).get("result", "missing")))
    req("R-21", "Wycheproof ML-KEM-768 / ML-DSA-65 edge-case vectors (supports the pre-cutover crate audit item)",
        r21, e21)
    s, n = ut_status(["T-O6"])
    o6mut = [r for r in (mut or {}).get("rows", []) if r.get("test_file") == "test_custody.py"
             or r.get("mutant", "").endswith("test_custody.py")]
    o6mut_ok = len(o6mut) == 14 and all(r["result"] == "PASS" for r in o6mut)
    zgk = bool(vaud) and vaud.get("checks", {}).get("zgk1_seal_and_unseal_on_production_build") is True
    req("R-22", "O-6 key custody (REV 3; H-1 sealed gate key, H-2 lifetime link id, H-3 re-provision, H-4/H-4a "
        "operational signer limits, H-5 root block lift; O6-B-04..06, B-05.1..4, B-LC.5)",
        "PASS" if s == "PASS" and o6mut_ok and zgk else ("NOT RUN" if s == "NOT RUN" else "FAIL"),
        "%d tests (T-O6-01..30): handshake link binding signed by both ends, ZGK1 two-copy seal/unseal and refusals, "
        "K3-only ISSUE/DELEGATE/BASE_LIST, RENEW bound to its K3 ISSUE, delegation validation, addition chain, "
        "7-day freshness, deny-only revocation, epoch rules and re-provision on the same link id, environment and "
        "pin isolation, untrusted time, MAC'd trust state, monotonic revocation across base lists; R8: K3 block lift with decision reference (H-5), atomic base lists, record v2 only, store-bound Admission, re-admission at every rekey; mutation_check.json O-6 rows %d/%d PASS (baseline + 13 mutants, each caught by its own tests); vault_audit "
        "ZGK1 on the production build %s" % (n, sum(r["result"] == "PASS" for r in o6mut), len(o6mut),
                                             "PASS" if zgk else "FAIL"))
    s, n = ut_status(["T-TIM"])
    req("R-23", "TIMING record: Chronos inter-node sync carried inside the PQC session (W1; no new channel, no new "
        "envelope bytes)", s, "%d tests (T-TIM-01..04): built at seal time, delivered once inside AEAD, sent before "
        "data, size bounded (one record), outside op scope, needs an admitted session" % n)
    req("DEV-1", "In-session scope narrowing (A1.5 authorization refresh 0x04)", "ACCEPTED DEVIATION",
        "Human Gate ruling (2026-12-11): accepted deviation. A 0x04 record terminates the session; a new handshake "
        "gives new session keys under the same certificate and link id. Fail-safe.")
    rep["requirements"] = M
    rep["summary"] = {k: sum(1 for r in M if r["result"] == k)
                      for k in ("PASS", "FAIL", "NOT RUN", "NOT IMPLEMENTED", "ACCEPTED DEVIATION")}
    rep["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    json.dump(rep, open(os.path.join(out, "QUALIFICATION_REPORT.json"), "w"), indent=2)
    md = ["# ZERVAN PQC R3 — B2 Qualification Report (candidate R9)", "",
          "Integrity: PASS · Runtime pre-flight: PASS (Python %s, %s, test reference cryptography %s / %s) · "
          "Unit/security tests: %d/%d PASS"
          % (runtime["python"], runtime["rustc"], runtime["cryptography"], runtime["openssl"],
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
