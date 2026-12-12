"""ZERVAN wire test W1 — qualification runner (single command). Two node processes over real UDP sockets in one machine.
Usage: python3 -I -B run_qualification.py <out dir outside this package> --pqc <candidates/pqc-r9>
       --gtx <candidates/genesis-transport-r3> --vectors <repo vectors dir> [--trials N]
1. Integrity: every file of this package matches SHA256SUMS.txt; unlisted files or bytecode -> exit 2.
2. Pins, before anything is built: the PQC candidate R9 and the frozen Genesis Transport R3 must match their pinned
   SHA256SUMS hashes with every listed file present and nothing unlisted -> else exit 2.
3. Builds (cargo --locked, rustc 1.97.0) of the R9 vault, each node separately: production A, production B (the nodes),
   test-export A, test-export B (each node build's own ACVP/Wycheproof run; the TEST gate signer) -> else exit 3.
4. W-01 Chronos sync simulation, W-02 Chronos mutation check, W-03 the W1 wire scenarios + loss trials + per-node KATs.
Writes QUALIFICATION_REPORT.json and .md. Exit 0 only if every item PASSes."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
EXCLUDE_TOP = {"evidence"}
PINS = {  # SHA-256 of the pinned packages' SHA256SUMS.txt
    "pqc": ("PQC candidate R9 (candidates/pqc-r9)", "54ca7a74f52e92b6222404c8550167997a3ac3c8e3ad963927b84249b230b6a7"),
    "gtx": ("Genesis Transport R3 (candidates/genesis-transport-r3, frozen gtx-revB-r3)",
            "ebe1051c71af4dff36c2240b0b372d902ba1305b69b0cdab9a5cfb5f4b3a798d"),
}


def integrity():
    sums, problems, seen = {}, [], set()
    for line in open(os.path.join(ROOT, "SHA256SUMS.txt"), encoding="utf-8"):
        h, p = line.rstrip("\n").split("  ", 1)
        sums[p] = h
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
            if rel not in sums:
                problems.append("unlisted file: " + rel)
                continue
            seen.add(rel)
            if hashlib.sha256(open(os.path.join(dp, f), "rb").read()).hexdigest() != sums[rel]:
                problems.append("changed: " + rel)
    for p in sums:
        if p.split("/")[0] not in EXCLUDE_TOP and p not in seen:
            problems.append("missing: " + p)
    return problems


def verify_pinned(d, pin):
    sums_path = os.path.join(d, "SHA256SUMS.txt")
    if hashlib.sha256(open(sums_path, "rb").read()).hexdigest() != pin:
        raise ValueError("%s: SHA256SUMS.txt does not match its pin" % d)
    listed = set()
    for line in open(sums_path, encoding="utf-8"):
        h, p = line.rstrip("\n").split("  ", 1)
        if hashlib.sha256(open(os.path.join(d, p), "rb").read()).hexdigest() != h:
            raise ValueError("%s: file changed: %s" % (d, p))
        listed.add(p)
    for dp, dn, fn in os.walk(d):
        for f in fn:
            rel = os.path.relpath(os.path.join(dp, f), d).replace(os.sep, "/")
            if rel != "SHA256SUMS.txt" and rel not in listed:
                raise ValueError("%s: unlisted file: %s" % (d, rel))
    return len(listed)


def build(src, out, name, features, rt):
    tdir = os.path.join(out, "target-" + name)
    args = ["cargo", "build", "--release", "--locked", "--target-dir", tdir] + (["--features", features] if features else [])
    r = subprocess.run(args, cwd=src, capture_output=True, text=True)
    lib = os.path.join(tdir, "release", "libzvault.so")
    if r.returncode != 0 or not os.path.isfile(lib):
        return None, "build %s failed: %s" % (name, (r.stderr.strip().splitlines() or ["?"])[-1])
    rt["vault_" + name + "_sha256"] = hashlib.sha256(open(lib, "rb").read()).hexdigest()
    return lib, None


def run(args, timeout=10800, env=None):
    t = time.time()
    r = subprocess.run([sys.executable, "-I", "-B"] + args, capture_output=True, text=True, timeout=timeout, env=env)
    return r.returncode, r.stdout, r.stderr, round(time.time() - t, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--pqc", required=True)
    ap.add_argument("--gtx", required=True)
    ap.add_argument("--vectors", required=True)
    ap.add_argument("--trials", type=int, default=200)
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    if out == ROOT or out.startswith(ROOT + os.sep):
        print("output directory must be outside the package")
        return 2
    probs = integrity()
    if probs:
        print("INTEGRITY FAIL")
        print("\n".join(probs))
        return 2
    rt = {"python": sys.version.split()[0]}
    try:
        rt["pqc_files_verified"] = verify_pinned(os.path.abspath(a.pqc), PINS["pqc"][1])
        rt["gtx_files_verified"] = verify_pinned(os.path.abspath(a.gtx), PINS["gtx"][1])
    except (ValueError, OSError) as e:
        print("PIN FAIL (nothing built or run): %s" % e)
        return 2
    src = os.path.join(os.path.abspath(a.pqc), "native", "zvault")
    for t in ("rustc", "cargo"):
        r = subprocess.run([t, "--version"], cwd=src, capture_output=True, text=True)
        rt[t] = r.stdout.strip()
        if not rt[t].startswith(t + " 1.97.0 "):
            print("RUNTIME MISMATCH: %s %r (qualified: 1.97.0)" % (t, rt[t]))
            return 3
    os.makedirs(out, exist_ok=True)
    libs = {}
    for name, feat in (("prod-A", None), ("prod-B", None), ("te-A", "test-export"), ("te-B", "test-export")):
        libs[name], err = build(src, out, name, feat, rt)
        if err:
            print("BUILD FAIL: " + err)
            return 3
    rt["node_production_builds_identical"] = rt["vault_prod-A_sha256"] == rt["vault_prod-B_sha256"]
    rep = {"package": "ZERVAN wire test W1", "status": "NONCANONICAL CANDIDATE — NOT FROZEN — NO CANON PROMOTION",
           "human_gate": "AJ (sole authority)", "integrity": "PASS", "runtime": rt, "items": {}}
    rc, so, se, secs = run([os.path.join(ROOT, "tests", "test_chronos.py")], 900)
    res = json.loads(so) if rc == 0 else {}
    open(os.path.join(out, "test_chronos.json"), "w").write(so)
    rep["items"]["W-01"] = {"title": "Chronos inter-node sync, deterministic simulation (90° I/Q, ±1/±2 movements)",
                            "result": "PASS" if rc == 0 else "FAIL", "checks": res.get("checks"),
                            "families": res.get("families"), "stderr_tail": se[-1500:] if rc else ""}
    rc, so, se, secs = run([os.path.join(ROOT, "tools", "mutation_check.py"), os.path.join(out, "mutation_check.json")],
                           1800)
    rep["items"]["W-02"] = {"title": "Chronos sync mutation check: each injected defect caught",
                            "result": "PASS" if rc == 0 else "FAIL", "summary": so.strip()}
    rc, so, se, secs = run([os.path.join(ROOT, "tools", "run_w1.py"), "--pqc", os.path.abspath(a.pqc),
                            "--gtx", os.path.abspath(a.gtx), "--vectors", os.path.abspath(a.vectors), "--out", out,
                            "--lib-a", libs["prod-A"], "--lib-b", libs["prod-B"], "--te-a", libs["te-A"],
                            "--te-b", libs["te-B"], "--trials", str(a.trials)])
    rep["items"]["W-03"] = {"title": "W1 on real sockets: two node processes, impairment relay, Chronos sync, O-6, "
                                     "loss trials, per-node KATs",
                            "result": "PASS" if rc == 0 else "FAIL", "seconds": secs, "summary": so.strip()[-2000:],
                            "stderr_tail": se[-2000:] if rc else ""}
    counts = {}
    for v in rep["items"].values():
        counts[v["result"]] = counts.get(v["result"], 0) + 1
    rep["summary"] = counts
    json.dump(rep, open(os.path.join(out, "QUALIFICATION_REPORT.json"), "w"), indent=2)
    md = ["# ZERVAN Wire Test W1 — Qualification", "", "Human Gate: AJ (sole authority) · " + rep["status"], "",
          "Integrity: PASS · Pins: PQC R9 %d files, GTX R3 %d files · Node production builds identical: %s"
          % (rt["pqc_files_verified"], rt["gtx_files_verified"], rt["node_production_builds_identical"]), "",
          "| Item | Title | Result | Evidence |", "|---|---|---|---|"]
    for k, v in rep["items"].items():
        ev = ", ".join("%s %s" % (x, v[x]) for x in ("checks", "families") if v.get(x) is not None) or v.get("summary", "")
        md.append("| %s | %s | %s | %s |" % (k, v["title"], v["result"], ev.replace("|", "/")))
    md += ["", "Summary: " + ", ".join("%s %d" % kv for kv in counts.items())]
    open(os.path.join(out, "QUALIFICATION_REPORT.md"), "w").write("\n".join(md) + "\n")
    print("\n".join(md))
    return 0 if set(counts) == {"PASS"} else 1


if __name__ == "__main__":
    sys.exit(main())
