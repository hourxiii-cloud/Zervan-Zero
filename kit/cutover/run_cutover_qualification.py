#!/usr/bin/env python3
"""Qualify the PQC cutover candidate: the cutover build plus the envelope policy and module. Changes nothing.

    python3 -I -B kit/cutover/run_cutover_qualification.py <out_dir> [--fingerprint <96 hex>]

<out_dir> must not exist yet; its parent must. The runner creates it as a private directory (this user, mode 0700),
outside the repository and never the filesystem root. It never reuses, clears or deletes anything. Checks:
  1. Repository clean; kit/cutover/check_cutover_build.py PASS (frozen R8 + only the approved changes; pin not a test
     key; equals --fingerprint if given).
  2. The cutover build is copied to <out_dir>/verified/ and every file checked against its SHA256SUMS; everything below
     runs from that copy. Its full qualification is re-run (same command as R-16) and kit/tools/ci_gate.py must pass;
     the requirement results must equal those in the build's committed evidence.
  3. The envelope tests (T-ENV-01..20) run on copies of the policy module, wired tools and anchor checker, starting
     from a P-256 baseline fixture, with the vault the qualification built: all must PASS.
  4. Mutation check: twenty-three mutants of layer1/envelope/envelope_policy.py and kit/cutover/verify_envelope_state.py,
     each of which the tests must catch.
  5. The committed policy verifies offline in whatever state it is in (baseline before the ceremony, activated after;
     Seat B F-03: the runner no longer requires the baseline); the verified copy is unchanged; every tracked file is
     byte-identical; Git status unchanged. The anchor itself (GitHub immutable releases) is checked by
     kit/cutover/verify_envelope_state.py in the envelope-state workflow.
What carries over from frozen R8 without a rerun, because check 1 proves the files are byte-identical: R-19 (transport
behaviour), DEV-1 (0x04 tests) and the crate audit (same Cargo.lock). Report: <out_dir>/CUTOVER_QUALIFICATION_REPORT.*
"""
import fcntl
import hashlib
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import time
import traceback
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import make_cutover_build as M  # noqa: E402

REPO, DST = M.REPO, M.DST
SRC_FILES = ("ENVELOPE_POLICY.json", "layer1/envelope/envelope_policy.py", "layer1/compiler/zervan_compiler.py",
             "kit/layer1/tools/validate_envelope.py", "kit/cutover/verify_envelope_state.py")
MOD = "layer1/envelope/envelope_policy.py"
ANC = "kit/cutover/verify_envelope_state.py"
MUTANTS = {  # name: (file, exact text, replacement); each text occurs exactly once
    "baseline_any_p256": (MOD, "    if raw == BASELINE:\n", '    if b\'"P-256"\' in raw:\n'),
    "skip_signature_check": (MOD, "        MLDSA65PublicKey.from_public_bytes(pk).verify(sig, msg, ctx)\n", "        pass\n"),
    "classical_always_allowed": (MOD, '    if pol["active"] != "P-256":\n        raise PolicyError(f"{alg} refused',
                                 '    if False:\n        raise PolicyError(f"{alg} refused'),
    "fallback_to_p256": (MOD, '    raise PolicyError(f"{POLICY_NAME} is not the baseline, a verified activation or a '
                              'verified rollback")\n', '    return {"active": "P-256", "state": "baseline", "disabled": []}\n'),
    "skip_rt5": (MOD, '    if _sha256(ar) != c["offline_ar_sha256"]:\n', "    if False:\n"),
    "skip_package_check": (MOD, "    _package_ok(root)\n", "    pass\n"),
    "skip_v0_anchor_compare": (MOD, '    if _sha256(_read(repo, PACKAGE + "/SHA256SUMS.txt")) != a.get("pqc_package_sha256") or \\\n',
                               "    if False and \\\n"),
    "skip_window": (MOD, '            and r["not_before"] <= at <= r["not_after"]):\n', "            and True):\n"),
    "skip_evidence": (MOD, '        _evidence(repo, c, pk, a)\n        return {"active": "PQC-R8"',
                      '        return {"active": "PQC-R8"'),
    "baseline_ignores_cutover": (MOD, "        seen = _cutover_seen(repo)\n", "        seen = None\n"),
    "rollback_without_signature": (MOD, '        _verify(repo, dict(c, **rb), "rollback_record", "rollback_signature", '
                                        'rb["rolled_back_utc"], "rollback")\n', "        pass\n"),
    "skip_module_provenance": (MOD, '                raise PolicyError(f"loaded module {name} is not from the '
                                    'authenticated cutover build")\n', "                pass\n"),
    "anchor_ignores_immutable": (ANC, 'rel.get("draft") is False and rel.get("immutable") is True))',
                                 'rel.get("draft") is False))'),
    "anchor_ignores_publish_time": (ANC, "                pub == recorded))\n", "                True))\n"),
    "full_history_unchecked": (MOD, '    top = _git(repo, "rev-parse", "--show-toplevel")\n',
                          '    return None\n    top = _git(repo, "rev-parse", "--show-toplevel")\n'),
    "shallow_accepted": (MOD, '"--is-shallow-repository") != "false":', '"--is-shallow-repository") == "never":'),
    "nested_copy_accepted": (MOD, "    if os.path.realpath(top) != os.path.realpath(repo):\n", "    if False:\n"),
    "abort_without_signature": (MOD, '        _verify(repo, ab, "abort_record", "abort_signature", ab["aborted_utc"], '
                                     '"abort", v0=False)\n', "        pass\n"),
    "abort_any_order": (MOD, '            and ab["aborted_utc"] > ab["anchor_published_utc"]:\n', "            and True:\n"),
    "anchor_abort_not_latest": (ANC, 'latest == ab["abort_release"]))\n', "True))\n"),
    "abort_after_activation": (MOD, "        done = _activation_committed(repo)\n        if done:\n            raise",
                               "        done = None\n        if done:\n            raise"),
    "unreadable_policy_as_absent": (MOD, "        if r.returncode != 0:\n            raise PolicyError(f\"indeterminate: {POLICY_NAME}",
                                    "        if False:\n            raise PolicyError(f\"indeterminate: {POLICY_NAME}"),
    "anchor_baseline_ignores_log": (ANC, "for r in log]})\", not log))\n", "for r in log]})\", True))\n"),
}
EXPECTED_TESTS = 20
TIMEOUT = 7200


def git(*a):
    return subprocess.run(["git", "-C", REPO, *a], capture_output=True, text=True, check=True).stdout


def snapshot():
    files = [f for f in git("ls-files", "-z").split("\0") if f]
    lines = [f"{M.sha(os.path.join(REPO, f)) if os.path.isfile(os.path.join(REPO, f)) else 'MISSING'}  {f}" for f in files]
    return {"tracked_files": len(files), "digest": hashlib.sha256("\n".join(lines).encode()).hexdigest(),
            "status": git("status", "--porcelain", "--untracked-files=all")}


def verify_copy(root):
    want = {}
    for line in open(os.path.join(root, "SHA256SUMS.txt"), encoding="utf-8").read().splitlines():
        if line.strip():
            h, rel = line.split("  ", 1)
            want[rel] = h
    have = {os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/") for d, _, fs in os.walk(root) for f in fs}
    have.discard("SHA256SUMS.txt")
    if have != set(want):
        return False, f"file set differs (extra {sorted(have - set(want))[:2]}, missing {sorted(set(want) - have)[:2]})"
    bad = [r for r, h in want.items() if M.sha(os.path.join(root, r)) != h]
    return (not bad), (f"{len(bad)} differ, e.g. {bad[0]}" if bad else f"{len(want)} files verified")


def run(name, cmd, cwd, logs, extra=None):
    t = time.time()
    e = os.environ.copy()
    e.pop("PYTHONPATH", None)
    e["PYTHONDONTWRITEBYTECODE"] = "1"
    e.update(extra or {})
    p = subprocess.Popen(cmd, cwd=cwd, env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         start_new_session=True)
    try:
        out, _ = p.communicate(timeout=TIMEOUT)
        code = p.returncode
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        out, _ = p.communicate()
        code = -1
    with open(os.path.join(logs, name + ".log"), "w", encoding="utf-8") as f:
        f.write(out or "")
    return {"step": name, "exit": code, "seconds": round(time.time() - t, 1)}, out or ""


def load(p):
    try:
        return json.load(open(p, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def main():
    a = sys.argv[1:]
    fp = None
    if len(a) == 3 and a[1] == "--fingerprint":
        fp = a[2]
    elif len(a) != 1:
        print(__doc__)
        return 64
    try:
        out = M.prepare_out(a[0])
    except SystemExit as exc:
        print(exc)
        return 2
    fd = os.open(os.path.join(out, ".lock"), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    logs = os.path.join(out, "logs")
    os.makedirs(logs)
    rep = {"item": "PQC cutover candidate qualification", "python": sys.version.split()[0],
           "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "steps": []}
    checks = []
    try:
        rep["commit"] = git("rev-parse", "HEAD").strip()
        rep["tree"] = git("rev-parse", "HEAD^{tree}").strip()
        before = snapshot()
        checks.append(("repository clean before the run", before["status"] == ""))
        s, txt = run("1_check_cutover_build", [sys.executable, "-I", "-B", os.path.join(HERE, "check_cutover_build.py")]
                     + ([fp] if fp else []), REPO, logs)
        rep["steps"].append(s)
        rep["check_cutover_build"] = [l for l in txt.splitlines() if l.startswith(("PASS", "FAIL", "CUTOVER"))]
        checks.append(("check_cutover_build: frozen R8 + only the approved changes", s["exit"] == 0))
        rep["cutover_sha256sums"] = M.sha(os.path.join(DST, "SHA256SUMS.txt"))

        ver = os.path.join(out, "verified", "pqc-r8-cutover")
        shutil.copytree(DST, ver, symlinks=False)
        ok, d = verify_copy(ver)
        checks.append((f"verified copy of the cutover build before the run ({d})", ok))
        src = os.path.join(out, "src")
        for rel in SRC_FILES:
            os.makedirs(os.path.dirname(os.path.join(src, rel)) or src, exist_ok=True)
            shutil.copy2(os.path.join(REPO, rel), os.path.join(src, rel))
        src_sums = {rel: M.sha(os.path.join(src, rel)) for rel in SRC_FILES}
        s, txt = run("1a_committed_state", [sys.executable, "-I", "-B", "-c",
                                            "import importlib.util,sys;s=importlib.util.spec_from_file_location('e',"
                                            "sys.argv[1]);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);"
                                            "p=m.load(sys.argv[2]);print(p['state'],p['active'])",
                                            os.path.join(REPO, MOD), REPO], REPO, logs)
        rep["steps"].append(s)
        rep["committed_state"] = txt.strip().splitlines()[-1] if txt.strip() else ""
        checks.append((f"committed ENVELOPE_POLICY.json verifies offline ({rep['committed_state']})", s["exit"] == 0))

        model = os.path.join(out, "model.py")
        z = zipfile.ZipFile(M.SKYFALL_ZIP)
        names = [n for n in z.namelist() if n.endswith("skyfall/model.py")]
        mb = z.read(names[0]) if len(names) == 1 else b""
        open(model, "wb").write(mb)
        checks.append(("frozen Skyfall model hash", hashlib.sha256(mb).hexdigest() == M.SKYFALL_MODEL_SHA256))
        q, _ = run("2_qualification", [sys.executable, "-I", "-B", os.path.join(ver, "run_qualification.py"),
                                       os.path.join(out, "pqc"), "--model", model,
                                       "--kat", os.path.join(REPO, "kit", "vectors", "acvp"),
                                       "--wycheproof", os.path.join(REPO, "kit", "vectors", "wycheproof"),
                                       "--trials", "200"], out, logs)
        rep["steps"].append(q)
        report = os.path.join(out, "pqc", "QUALIFICATION_REPORT.json")
        g, gtxt = run("2a_ci_gate", [sys.executable, "-I", "-B", os.path.join(REPO, "kit", "tools", "ci_gate.py"),
                                     report], out, logs)
        rep["steps"].append(g)
        new, old = load(report), load(os.path.join(ver, "evidence", "QUALIFICATION_REPORT.json"))
        res = lambda r: {x["req"]: x["result"] for x in r.get("requirements", [])}  # noqa: E731
        rep["qualification"] = {"summary": new.get("summary"), "tests": new.get("unit_and_security_tests"),
                                "integrity": new.get("integrity"), "package": new.get("package")}
        checks.append((f"cutover build qualification re-run (exit {q['exit']}; {new.get('summary')})", q["exit"] == 0))
        checks.append((f"ci_gate on the re-run ({gtxt.strip().splitlines()[-1] if gtxt.strip() else 'no output'})",
                       g["exit"] == 0))
        checks.append(("re-run requirement results equal the build's committed evidence",
                       bool(res(new)) and res(new) == res(old)))
        lib = os.path.join(out, "pqc", "target-production", "release", "libzvault.so")
        checks.append(("production vault built by the re-run", os.path.isfile(lib)))
        rep["vault_production_sha256"] = M.sha(lib) if os.path.isfile(lib) else None

        tests = os.path.join(HERE, "test_envelope_policy.py")
        env = {"ZPQC_VAULT_LIB": lib, "ZERVAN_CUTOVER_PKG": ver}

        def suite(name, root):
            rp = os.path.join(out, name + ".json")
            s, _ = run(name, [sys.executable, "-I", "-B", tests, REPO, rp], out, logs, dict(env, ZERVAN_SRC_ROOT=root))
            rep["steps"].append(s)
            return s, load(rp)

        s, r = suite("3_envelope_tests", src)
        rep["envelope_tests"] = r.get("tests", [])
        checks.append((f"envelope tests T-ENV-01..20: {r.get('passed')}/{r.get('total')} PASS",
                       s["exit"] == 0 and r.get("total") == EXPECTED_TESTS and r.get("passed") == EXPECTED_TESTS))
        rep["mutants"] = {}
        for name, (target, old_t, new_t) in MUTANTS.items():
            mroot = os.path.join(out, "mutants", name)
            for rel in SRC_FILES:
                os.makedirs(os.path.dirname(os.path.join(mroot, rel)) or mroot, exist_ok=True)
                shutil.copy2(os.path.join(src, rel), os.path.join(mroot, rel))
            mp = os.path.join(mroot, target)
            body = open(mp, encoding="utf-8").read()
            applied = body.count(old_t) == 1
            open(mp, "w", encoding="utf-8").write(body.replace(old_t, new_t))
            ms, mr = suite("4_mutant_" + name, mroot)
            failed = [t["test"] for t in mr.get("tests", []) if t["result"] == "FAIL"]
            rep["mutants"][name] = {"applied": applied, "failed_tests": failed}
            checks.append((f"mutant '{name}' caught ({len(failed)} test(s) FAIL)",
                           applied and ms["exit"] == 1 and mr.get("total") == EXPECTED_TESTS and bool(failed)))

        ok, d = verify_copy(ver)
        checks.append((f"verified copy unchanged after the run ({d})", ok))
        checks.append(("policy, module and tool copies unchanged after the run",
                       all(M.sha(os.path.join(src, rel)) == h for rel, h in src_sums.items())))
        after = snapshot()
        checks.append(("every tracked file byte-identical after the run", after["digest"] == before["digest"]))
        checks.append(("Git status unchanged after the run", after["status"] == before["status"]))
        rep["snapshot"] = {"tracked_files": before["tracked_files"], "digest_before": before["digest"],
                           "digest_after": after["digest"]}
    except Exception as exc:
        checks.append((f"runner error: {type(exc).__name__}: {exc}", False))
        rep["runner_error"] = traceback.format_exc()[-2000:]
    rep["checks"] = [{"check": c, "result": "PASS" if ok else "FAIL"} for c, ok in checks]
    rep["result"] = "PASS" if checks and all(ok for _, ok in checks) else "FAIL"
    rep["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    rep["carried_over_from_frozen_R8"] = ("R-19, DEV-1 and the crate audit: their inputs are byte-identical in the "
                                          "cutover build (check_cutover_build), so their results on R8 hold")
    rep["scope"] = ("Virtual/model scope. The runner activates, freezes and promotes nothing; it reports the committed "
                    "state as it finds it.")
    json.dump(rep, open(os.path.join(out, "CUTOVER_QUALIFICATION_REPORT.json"), "w", encoding="utf-8"), indent=1)
    md = [f"# PQC cutover candidate qualification: {rep['result']}", "",
          f"Commit `{rep.get('commit')}` · cutover build SHA256SUMS `{rep.get('cutover_sha256sums')}`", "",
          "| Check | Result |", "|---|---|"] + [f"| {c['check']} | {c['result']} |" for c in rep["checks"]] + \
         ["", f"Mutants: {rep.get('mutants')}", "", rep["carried_over_from_frozen_R8"], "", rep["scope"]]
    open(os.path.join(out, "CUTOVER_QUALIFICATION_REPORT.md"), "w", encoding="utf-8").write("\n".join(md) + "\n")
    for c in rep["checks"]:
        print(f"{c['result']:4}  {c['check']}")
    print(f"PQC CUTOVER CANDIDATE: {rep['result']}")
    return 0 if rep["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
