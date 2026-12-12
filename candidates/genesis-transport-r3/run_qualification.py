"""ZERVAN Genesis transport Rev-B candidate R3 — qualification runner (single command).
Usage: python3 -I -B run_qualification.py <out dir outside this package> --model <frozen skyfall/model.py> --pqc <candidates/pqc-r8> [--trials N]
R3: --pqc is required. Every Link needs O-6 admissions from the pinned PQC candidate R8 (gtx/o6.py), so suites 2-4
run against that package (ZPQC_PACKAGE) and its production vault build (ZPQC_VAULT_LIB).
1. Integrity: every file must match SHA256SUMS.txt; unlisted files or bytecode -> exit 2.
2. Runtime pre-flight: Python 3.13.x -> else exit 3. With --pqc: the PQC package is verified against its pin (every
   listed file, nothing unlisted) BEFORE anything in it is built or run -> else exit 2; then rustc/cargo 1.97.0 and
   the production build of its vault into the output directory -> else exit 3. (R2 correction 2: R-19 no longer uses
   the cryptography package, so it is no longer required.)
3. Suites 1-4, mutation check, R-19 integration (PQC candidate R8 over this transport).
Writes QUALIFICATION_REPORT.json and .md. Exit 0 only if every item PASSes; a NOT RUN item gives exit 1."""
import argparse, hashlib, json, os, platform, subprocess, sys, time

ROOT = os.path.dirname(os.path.abspath(__file__))
EXCLUDE_TOP = {"evidence"}


def integrity():
    sums = {}
    for line in open(os.path.join(ROOT, "SHA256SUMS.txt"), encoding="utf-8"):
        h, p = line.rstrip("\n").split("  ", 1)
        sums[p] = h
    problems, seen = [], set()
    for dp, dn, fn in os.walk(ROOT):
        rel_dir = os.path.relpath(dp, ROOT)
        if rel_dir.split(os.sep)[0] in EXCLUDE_TOP:
            continue
        for d in dn:
            if d == "__pycache__":
                problems.append("bytecode directory: " + os.path.relpath(os.path.join(dp, d), ROOT))
        for f in fn:
            rel = os.path.relpath(os.path.join(dp, f), ROOT).replace(os.sep, "/")
            if rel == "SHA256SUMS.txt":
                continue
            if f.endswith((".pyc", ".pyo")):
                problems.append("bytecode: " + rel); continue
            if rel not in sums:
                problems.append("unlisted file: " + rel); continue
            seen.add(rel)
            if hashlib.sha256(open(os.path.join(dp, f), "rb").read()).hexdigest() != sums[rel]:
                problems.append("changed: " + rel)
    for p in sums:
        if p.split("/")[0] not in EXCLUDE_TOP and p not in seen:
            problems.append("missing: " + p)
    return problems


def preflight():
    v = sys.version_info
    rt = {"python": platform.python_version()}
    bad = []
    if (v.major, v.minor) != (3, 13):
        bad.append("python %s (qualified: 3.13.x)" % rt["python"])
    return rt, bad


def verify_pqc(pqc):
    """The same pinned check R-19 applies, run before cargo touches the tree. Returns (files, problem)."""
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import r19_integration as R19
    try:
        return R19.verify_pqc(os.path.abspath(pqc)), None
    except (SystemExit, OSError, ValueError) as e:
        return 0, str(e)


def build_vault(pqc, out, rt):
    """Production build of the frozen PQC package's vault, run from its native/zvault (rust-toolchain.toml applies).
    The PQC package itself is never written."""
    src = os.path.join(os.path.abspath(pqc), "native", "zvault")
    bad = []
    for t in ("rustc", "cargo"):
        try:
            r = subprocess.run([t, "--version"], cwd=src, capture_output=True, text=True)
            rt[t] = r.stdout.strip() or None
        except OSError:
            rt[t] = None
        if not (rt[t] or "").startswith(t + " 1.97.0 "):
            bad.append("%s %r (qualified: 1.97.0)" % (t, rt[t]))
    if bad:
        return None, bad
    tdir = os.path.join(out, "target-vault")
    r = subprocess.run(["cargo", "build", "--release", "--locked", "--target-dir", tdir], cwd=src,
                       capture_output=True, text=True)
    lib = os.path.join(tdir, "release", "libzvault.so")
    if r.returncode != 0 or not os.path.isfile(lib):
        return None, ["PQC vault build failed: %s" % (r.stderr.strip().splitlines() or ["?"])[-1]]
    rt["pqc_vault_sha256"] = hashlib.sha256(open(lib, "rb").read()).hexdigest()
    return lib, []


def run(args, timeout=3600):
    t = time.time()
    r = subprocess.run([sys.executable, "-I", "-B"] + args, capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout, r.stderr, round(time.time() - t, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--model")
    ap.add_argument("--pqc", required=True)
    ap.add_argument("--trials", type=int, default=1000)
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    if out == ROOT or out.startswith(ROOT + os.sep):
        print("output directory must be outside the package"); return 2
    probs = integrity()
    if probs:
        print("INTEGRITY FAIL"); print("\n".join(probs)); return 2
    rt, bad = preflight()
    if bad:
        print("RUNTIME MISMATCH: " + "; ".join(bad)); return 3
    os.makedirs(out, exist_ok=True)
    if a.pqc:
        files, problem = verify_pqc(a.pqc)
        if problem:
            print("PQC INTEGRITY FAIL (nothing built or run): " + problem); return 2
        rt["pqc_files_verified_before_build"] = files
        vlib, bad = build_vault(a.pqc, out, rt)
        if bad:
            print("RUNTIME MISMATCH: " + "; ".join(bad)); return 3
        os.environ["ZPQC_VAULT_LIB"] = vlib
        os.environ["ZPQC_PACKAGE"] = os.path.abspath(a.pqc)
    rep = {"package": "ZERVAN Genesis Transport Rev-B candidate R3", "status": "NONCANONICAL CANDIDATE — NOT FROZEN — NO CANON PROMOTION",
           "human_gate": "AJ (sole authority)", "integrity": "PASS", "runtime": rt, "items": {}}
    T = os.path.join(ROOT, "tests")
    suites = [("G-01", "Reference figures, timing, closure, frozen-model cross-check, retired figures absent", "test_reference.py"),
              ("G-02", "Transport: movement machine, transactions, clock, per-direction streams, delivery contract", "test_transport.py"),
              ("G-03", "Authenticated interaction (rebased Nov 21 suite)", "test_authenticated_interaction.py"),
              ("G-04", "Authentication-first adversarial regressions (rebased) + live-link denial", "test_auth_first_regressions.py")]
    for rid, title, f in suites:
        args = [os.path.join(T, f)] + ([a.model] if f == "test_reference.py" and a.model else [])
        rc, so, se, secs = run(args)
        res = json.loads(so) if rc == 0 else None
        item = {"title": title, "result": "PASS" if rc == 0 else "FAIL", "seconds": secs}
        if res:
            item.update({k: res[k] for k in ("checks", "assertions", "families", "frozen_model") if k in res})
            if f == "test_reference.py" and res.get("frozen_model", {}).get("result") != "PASS":
                item["result"] = "NOT RUN"; item["reason"] = "frozen model not supplied (--model)"
        else:
            item["stderr_tail"] = se[-1500:]
        rep["items"][rid] = item
        open(os.path.join(out, f.replace(".py", ".json")), "w").write(so)
    rc, so, se, secs = run([os.path.join(ROOT, "tools", "mutation_check.py"), os.path.join(out, "mutation_check.json")] + ([a.model] if a.model else []))
    rep["items"]["G-05"] = {"title": "Mutation check: each injected defect caught by its suite", "result": "PASS" if rc == 0 else "FAIL",
                            "seconds": secs, "summary": so.strip()}
    if a.pqc:
        rc, so, se, secs = run([os.path.join(ROOT, "tools", "r19_integration.py"), os.path.abspath(a.pqc),
                                os.path.join(out, "r19_integration.json"), str(a.trials)], timeout=7200)
        rep["items"]["R-19"] = {"title": "Genesis transport behaviour (O-1): PQC candidate R8 over this transport (O-6 admission, unified link id, H-5 block/lift)",
                                "result": "PASS" if rc == 0 else "FAIL", "seconds": secs, "summary": so.strip(),
                                "stderr_tail": se[-1500:] if rc else ""}
    else:
        rep["items"]["R-19"] = {"title": "Genesis transport behaviour (O-1)", "result": "NOT RUN", "reason": "--pqc not supplied"}
    counts = {}
    for v in rep["items"].values():
        counts[v["result"]] = counts.get(v["result"], 0) + 1
    rep["summary"] = counts
    json.dump(rep, open(os.path.join(out, "QUALIFICATION_REPORT.json"), "w"), indent=2)
    md = ["# ZERVAN Genesis Transport Rev-B — Candidate R3 Qualification", "",
          "Human Gate: AJ (sole authority) · " + rep["status"], "",
          "Integrity: PASS · Runtime: " + ", ".join("%s %s" % kv for kv in rt.items()), "",
          "| Item | Title | Result | Evidence |", "|---|---|---|---|"]
    for k, v in rep["items"].items():
        ev = ", ".join("%s %s" % (x, v[x]) for x in ("checks", "assertions", "families") if x in v) or v.get("summary", v.get("reason", ""))
        md.append("| %s | %s | %s | %s |" % (k, v["title"], v["result"], ev))
    md += ["", "Summary: " + ", ".join("%s %d" % kv for kv in counts.items())]
    open(os.path.join(out, "QUALIFICATION_REPORT.md"), "w").write("\n".join(md) + "\n")
    print("\n".join(md))
    return 0 if set(counts) == {"PASS"} else 1


if __name__ == "__main__":
    sys.exit(main())
