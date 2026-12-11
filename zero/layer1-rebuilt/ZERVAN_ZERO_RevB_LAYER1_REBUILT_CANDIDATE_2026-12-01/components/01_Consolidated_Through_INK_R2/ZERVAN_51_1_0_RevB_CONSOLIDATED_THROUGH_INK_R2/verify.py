#!/usr/bin/env python3
"""ZERVAN vTemporal.51.1.0 Rev-B - consolidated through INK, R2 candidate.

One command, complete available software qualification.
  A1  integrity: every package file and every source archive against manifest.json
  B2  execution: every module in its own extracted directory, dependencies wired,
      corrected isolator enforced by SHA-256 on every pressure path.
Fail-closed: any A1 failure exits 2, any B2 failure exits 1, PASS exits 0.
No source archive is modified. Nothing is frozen or promoted by this script.

Usage:  python3 verify.py [--report PATH] [--keep]
"""
import argparse, hashlib, json, os, pathlib, re, shutil, subprocess, sys, tempfile, time, zipfile

ROOT = pathlib.Path(__file__).resolve().parent
STEP_TIMEOUT = 900


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def extract(zip_path, dest):
    """Extract preserving the archived POSIX modes (exec bits)."""
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        bad = z.testzip()
        if bad:
            raise RuntimeError(f"CRC failure in {zip_path.name}: {bad}")
        for info in z.infolist():
            target = (dest / info.filename).resolve()
            if not str(target).startswith(str(dest.resolve())):
                raise RuntimeError(f"unsafe path in {zip_path.name}: {info.filename}")
            z.extract(info, dest)
            mode = (info.external_attr >> 16) & 0o777
            if mode and not info.is_dir():
                os.chmod(target, mode)
    return dest


def one_dir(base):
    """If an archive wraps everything in one top folder, return that folder."""
    kids = [k for k in base.iterdir() if not k.name.startswith("__MACOSX")]
    return kids[0] if len(kids) == 1 and kids[0].is_dir() else base


def run(name, cmd, cwd, env_extra=None, expect=None):
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": str(cwd),
           "PYTHONDONTWRITEBYTECODE": "1"}
    if env_extra:
        env.update(env_extra)
    t0 = time.monotonic()
    try:
        p = subprocess.run(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, timeout=STEP_TIMEOUT)
        out, code = p.stdout, p.returncode
    except subprocess.TimeoutExpired as e:
        out, code = (e.stdout or "") if isinstance(e.stdout, str) else "", "TIMEOUT"
    secs = round(time.monotonic() - t0, 1)
    ran = [int(n) for n in re.findall(r"^Ran (\d+) tests?", out, re.M)]
    passed = code == 0
    if passed and expect:
        for needle in expect:
            if needle not in out:
                passed = False
                out += f"\n[verify] expected output missing: {needle}"
    r = {"step": name, "exit": code, "seconds": secs, "tests_ran": sum(ran) if ran else None,
         "result": "PASS" if passed else "FAIL", "tail": out.strip().splitlines()[-6:]}
    print(f"  {'PASS' if passed else 'FAIL'}  {name}  (exit={code}, {secs}s"
          + (f", {sum(ran)} tests" if ran else "") + ")")
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", help="write machine-readable results JSON here")
    ap.add_argument("--keep", action="store_true", help="keep the temporary work directory")
    args = ap.parse_args()
    m = json.loads((ROOT / "manifest.json").read_text())
    py = sys.executable
    report = {"package": m["package"], "a1": {}, "b2": [], "overall": None}

    # ---------------- A1 integrity ----------------
    print("A1  integrity")
    bad = [p for p, h in m["files"].items() if not (ROOT / p).is_file() or sha256(ROOT / p) != h]
    report["a1"]["package_files"] = f"{len(m['files']) - len(bad)}/{len(m['files'])}"
    for key, s in m["sources"].items():
        p = ROOT / s["path"]
        if not p.is_file() or sha256(p) != s["sha256"]:
            bad.append(s["path"])
    report["a1"]["sources"] = f"{len(m['sources']) - sum(1 for s in m['sources'].values() if s['path'] in bad)}/{len(m['sources'])}"
    if bad:
        print("  FAIL  hash mismatch or missing:", *bad, sep="\n    ")
        report["overall"] = "BLOCKED_A1"
        if args.report:
            pathlib.Path(args.report).write_text(json.dumps(report, indent=1))
        return 2
    print(f"  PASS  {report['a1']['package_files']} package files, {report['a1']['sources']} source archives")

    # ---------------- B2 execution ----------------
    work = pathlib.Path(tempfile.mkdtemp(prefix="zervan_r2_"))
    try:
        src = {k: ROOT / s["path"] for k, s in m["sources"].items()}
        d = {}
        for k in src:
            d[k] = one_dir(extract(src[k], work / k))
        report["a1"]["crc"] = "PASS"
        pin = m["pins"]["corrected_isolator_sha256"]
        print("B2  execution")

        # 1  Genesis + Animal Kingdom (frozen unified package, its own verifier)
        report["b2"].append(run("genesis_animal_kingdom", [py, "-I", "verify.py", "--runtime"], d["genesis_animal_kingdom"],
                                expect=["PASS manifest"]))

        # 2  Corrected isolator: pinned, then proven to block a FACT promotion
        iso = d["genesis_animal_kingdom"] / "animal_kingdom/engine/observers/pressure/controlled_pressure_isolator.py"
        ok = iso.is_file() and sha256(iso) == pin
        report["b2"].append({"step": "corrected_isolator_pin", "result": "PASS" if ok else "FAIL",
                             "sha256": sha256(iso) if iso.is_file() else None, "expected": pin})
        print(f"  {'PASS' if ok else 'FAIL'}  corrected_isolator_pin  ({pin[:16]}...)")
        probe = ("import importlib.util as u,sys;s=u.spec_from_file_location('i',sys.argv[1]);m=u.module_from_spec(s);"
                 "s.loader.exec_module(m);r=m.sample('animal_kingdom');r['observations'][0]['confidence_status']='FACT';"
                 "o=m.isolate(r);print(o['disposition'],o.get('reason'));sys.exit(0 if o['disposition']=='BLOCKED' else 1)")
        report["b2"].append(run("corrected_isolator_blocks_FACT", [py, "-I", "-W", "ignore", "-c", probe, str(iso)],
                                iso.parent, expect=["CONFIDENCE_CEILING_VIOLATION"]))

        # 3  Repository: historical integrity on the untouched copy
        repo = d["repository"]
        report["b2"].append(run("repository_restoration_historical",
                                [py, "-I", "tools/observers/completeness/validate_observer_restoration.py"], repo))

        # 4  Repository observer chain on a gated copy: superseded isolator replaced, hash enforced
        gated = work / "repository_gated"
        shutil.copytree(repo, gated, symlinks=True)
        target = gated / "observers/pressure/controlled_pressure_isolator.py"
        shutil.copy2(iso, target)
        gate_ok = sha256(target) == pin
        report["b2"].append({"step": "repository_isolator_gate", "result": "PASS" if gate_ok else "FAIL",
                             "superseded_sha256": sha256(repo / "observers/pressure/controlled_pressure_isolator.py"),
                             "loaded_sha256": sha256(target)})
        print(f"  {'PASS' if gate_ok else 'FAIL'}  repository_isolator_gate  (repo chain loads {pin[:16]}...)")
        if gate_ok:
            report["b2"].append(run("repository_observer_functional",
                                    [py, "-I", "-W", "ignore", "tests/observers/functional/run_observer_functional_tests.py"],
                                    gated, expect=["120/120 PASS"]))
            for name, f in [("repository_pressure_selftest", "observers/pressure/controlled_pressure_isolator.py"),
                            ("repository_composer_selftest", "observers/composition/observer_composer.py"),
                            ("repository_router_selftest", "routes/observers/observer_router.py")]:
                report["b2"].append(run(name, [py, "-I", "-W", "ignore", f, "--self-test"], gated, expect=["PASS"]))

        # 5  BAT Rev 5 (frozen 2026-11-22)
        report["b2"].append(run("bat_rev5", [py, "-W", "ignore", "-m", "unittest", "discover", "-p", "test_*.py"], d["bat"]))

        # 6  INK engineering freeze
        ink = d["ink_freeze"]
        report["b2"].append(run("ink_freeze_tests", [py, "-m", "unittest", "discover", "-p", "test_*.py"], ink))
        report["b2"].append(run("ink_freeze_historical_audit", [py, "-m", "unittest", "full_stack_audit"], ink))

        # 7  INK rollback candidate, wired to the INK freeze modules it imports
        report["b2"].append(run("ink_rollback_candidate", [py, "-m", "unittest", "test_rollback_v3"], d["ink_rollback"],
                                env_extra={"PYTHONPATH": str(ink)}))

        # 8  INK wrapper end to end, fed the freeze archive and its nested Q2 archive
        q2 = ink / "PRIOR_Q2_FREEZE_UNCHANGED.zip"
        report["b2"].append(run("ink_wrapper_end_to_end",
                                [py, "-B", "bootstrap.py", "--full", str(src["ink_freeze"]), "--q2", str(q2),
                                 "--report", str(work / "ink_wrapper_report.json")], d["ink_wrapper"]))
    finally:
        if args.keep:
            print("work dir kept:", work)
        else:
            shutil.rmtree(work, ignore_errors=True)

    fails = [r["step"] for r in report["b2"] if r["result"] != "PASS"]
    report["overall"] = "PASS" if not fails else "FAIL"
    report["failed_steps"] = fails
    print(f"OVERALL {report['overall']}  ({len(report['b2']) - len(fails)}/{len(report['b2'])} steps)")
    if args.report:
        pathlib.Path(args.report).write_text(json.dumps(report, indent=1))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
