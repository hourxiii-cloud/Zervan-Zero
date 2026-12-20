#!/usr/bin/env python3
"""Rust crate audit for frozen PQC candidate R8's native vault (candidates/pqc-r8/native/zvault).

Records, against R8's pinned Cargo.lock, what the vault depends on and whether any of it is known-bad. Nothing in
the frozen candidate is touched. From the repository root:

    python3 -I -B kit/qualification/run_r8_crate_audit.py <out_dir> --cargo-audit <path> --advisory-db <path>

<out_dir> must not exist yet; its parent must. The runner creates it as a private directory (this user, mode 0700),
outside the repository and never the filesystem root. It never reuses, clears or deletes anything.
--cargo-audit is the cargo-audit binary; --advisory-db a local clone of https://github.com/rustsec/advisory-db (its
commit is recorded: the advisory result is as of that commit). Network: crates.io (cargo fetch, sparse index).
Checks (all must PASS):
  1. Repository clean; R8 SHA256SUMS = frozen tag value; R8 copied to <out_dir>/verified/ and every file verified.
  2. Inventory from the verified Cargo.lock: 47 packages = 46 from crates.io (each with a checksum) + zvault itself.
  3. cargo fetch --locked into a private CARGO_HOME; every downloaded .crate's SHA-256 equals its Cargo.lock checksum.
  4. The toolchain is the candidate's pin (rust-toolchain.toml); each vault build (production, test-export,
     control-no-scrub) compiles, and every package in its dependency graph (cargo tree) is in the lock.
  5. The supplied advisory database is a clean checkout; it is cloned into the private output directory and the
     audit reads only that snapshot (commit and tree recorded, unchanged during the run); cargo-audit: 0 vulnerabilities; and, as a negative control, the same tool and
     database must flag a synthetic lock holding sha2 0.9.7 (RUSTSEC-2021-0100).
  6. crates.io index: no locked version is yanked; the index checksum equals the Cargo.lock checksum.
  7. Every license expression offers MIT or Apache-2.0.
  8. The verified copy is unchanged afterwards; every tracked file byte-identical; Git status unchanged.
Recorded, not pass/fail: cargo-audit warnings, advisories that exist for these crate names (all versions), lexical
counts of `unsafe` per crate, packages in the lock that no build compiles, and newer versions on crates.io.
Report: <out_dir>/CRATE_AUDIT_REPORT.json and .md.
"""
import fcntl
import glob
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
import tomllib
import traceback
import urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
R8 = "pqc-r8"
R8_SUMS = "f9ed1f77127a5094003c782f897bc801b929dc9bcd0935accd94f159d2d753a2"  # tag v52.0.0-rc.5
CRATES_IO = "registry+https://github.com/rust-lang/crates.io-index"
EXPECTED_PACKAGES, EXPECTED_REGISTRY = 47, 46
BUILDS = (("production", []), ("test-export", ["--features", "test-export"]),
          ("control-no-scrub", ["--features", "control-no-scrub"]))
TIMEOUT = 1800


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def git(*a):
    return subprocess.run(["git", "-C", REPO, *a], capture_output=True, text=True, check=True).stdout


def snapshot():
    files = [f for f in git("ls-files", "-z").split("\0") if f]
    lines = [f"{sha(os.path.join(REPO, f)) if os.path.isfile(os.path.join(REPO, f)) else 'MISSING'}  {f}" for f in files]
    return {"tracked_files": len(files), "digest": hashlib.sha256("\n".join(lines).encode()).hexdigest(),
            "status": git("status", "--porcelain", "--untracked-files=all")}


def verify_copy(root, pinned):
    sums = os.path.join(root, "SHA256SUMS.txt")
    if not os.path.isfile(sums) or sha(sums) != pinned:
        return False, "SHA256SUMS.txt missing or not the frozen tag's"
    want = dict(reversed(l.split("  ", 1)) for l in open(sums, encoding="utf-8").read().splitlines() if l.strip())
    have = {os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/") for d, _, fs in os.walk(root) for f in fs}
    have.discard("SHA256SUMS.txt")
    if have != set(want):
        return False, f"file set differs (extra {sorted(have - set(want))[:2]}, missing {sorted(set(want) - have)[:2]})"
    bad = [rel for rel, h in want.items() if sha(os.path.join(root, rel)) != h]
    return (not bad), (f"{len(bad)} file(s) differ, e.g. {bad[0]}" if bad else f"{len(want)} files verified")


def run(name, cmd, cwd, log_dir, extra_env=None):
    """Run a fixed argument list (no shell) in its own process group; on timeout stop the whole group."""
    t = time.time()
    e = os.environ.copy()
    e.pop("PYTHONPATH", None)
    e.update(extra_env or {})
    p = subprocess.Popen(cmd, cwd=cwd, env=e, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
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
    return {"step": name, "exit": code, "seconds": round(time.time() - t, 1)}, stdout or ""


def prepare_out(arg):
    """Create a new private output directory: owned by this user, mode 0700, outside the repository, not the root."""
    out = os.path.realpath(arg)
    repo = os.path.realpath(REPO)
    if out == os.path.sep or os.path.dirname(out) == out:
        raise SystemExit("refusing to use the filesystem root as the output directory")
    if os.path.commonpath([out, repo]) in (out, repo):
        raise SystemExit("refusing to write inside (or above) the repository")
    if os.path.lexists(arg) or os.path.lexists(out):
        raise SystemExit("refusing an existing output path: give a new directory (this runner never reuses or deletes)")
    try:
        os.mkdir(out, 0o700)
    except OSError as exc:
        raise SystemExit(f"cannot create the output directory ({exc.strerror}); its parent must exist")
    os.chmod(out, 0o700)
    st = os.lstat(out)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or stat.S_IMODE(st.st_mode) != 0o700:
        raise SystemExit("output directory is not a private directory owned by this user")
    return out


# ---- lexical unsafe count (comments and string/char literals stripped) ----
def strip_rust(src):
    out, i, n = [], 0, len(src)
    while i < n:
        c = src[i]
        if src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
        elif src.startswith("/*", i):
            depth, i = 1, i + 2
            while i < n and depth:
                if src.startswith("/*", i):
                    depth, i = depth + 1, i + 2
                elif src.startswith("*/", i):
                    depth, i = depth - 1, i + 2
                else:
                    i += 1
            out.append(" ")
        elif c in "rbc" and re.match(r'[bc]?r#*"', src[i:i + 12]) and (i == 0 or not (src[i - 1].isalnum() or src[i - 1] == "_")):
            m = re.match(r'[bc]?r(#*)"', src[i:])  # raw, raw byte (br) and raw C (cr) strings
            j = src.find('"' + m.group(1), i + len(m.group(0)))
            i = n if j < 0 else j + 1 + len(m.group(1))
            out.append('""')
        elif c == '"':
            j = i + 1
            while j < n and src[j] != '"':
                j += 2 if src[j] == "\\" else 1
            i = j + 1
            out.append('""')
        elif c == "'" and re.match(r"'(\\x[0-9a-fA-F]{2}|\\u\{[0-9a-fA-F]+\}|\\.|[^\\'])'", src[i:i + 12]):
            m = re.match(r"'(\\x[0-9a-fA-F]{2}|\\u\{[0-9a-fA-F]+\}|\\.|[^\\'])'", src[i:])
            i += len(m.group(0))
            out.append("' '")
        else:
            out.append(c)
            i += 1
    return "".join(out)


UNSAFE_RE = re.compile(r'\bunsafe\b\s*(\{|impl\b|trait\b|fn\b|extern\b(\s*""\s*)?(fn\b|\{)?)')


def _tally(path, k):
    s = strip_rust(open(path, encoding="utf-8", errors="replace").read())
    k["rs_files"] += 1
    for m in UNSAFE_RE.finditer(s):
        t = m.group(1)
        k["blocks" if t == "{" else "impls" if t.startswith("impl") else "traits" if t.startswith("trait")
          else "fns" if t.startswith("fn") or (t.startswith("extern") and m.group(3) == "fn") else "other"] += 1


def count_unsafe(paths):
    """Lexical count of `unsafe` uses in the given .rs files and in every .rs file under the given directories."""
    k = {"blocks": 0, "fns": 0, "impls": 0, "traits": 0, "other": 0, "rs_files": 0}
    for root in ([paths] if isinstance(paths, str) else paths):
        if os.path.isfile(root):
            _tally(root, k)
            continue
        for d, ds, fs in os.walk(root):
            ds[:] = [x for x in ds if x not in ("target", ".git")]
            for f in fs:
                if f.endswith(".rs"):
                    _tally(os.path.join(d, f), k)
    k["total"] = sum(k[x] for x in ("blocks", "fns", "impls", "traits", "other"))
    return k


# ---- crates.io sparse index ----
def index_url(name):
    n = name.lower()
    pre = ("1/" + n if len(n) == 1 else "2/" + n if len(n) == 2 else f"3/{n[0]}/{n}" if len(n) == 3
           else f"{n[:2]}/{n[2:4]}/{n}")
    return "https://index.crates.io/" + pre


def semver_key(v):
    core, _, pre = v.split("+")[0].partition("-")
    return tuple(int(x) for x in core.split(".")) + ((1,) if not pre else (0, pre))


def advisories_for(db, names):
    out = []
    for n in sorted(names):
        for f in sorted(glob.glob(os.path.join(db, "crates", n, "*.md"))):
            t = open(f, encoding="utf-8").read()
            m = re.search(r"```toml\n(.*?)```", t, re.S)
            if not m:
                continue
            d = tomllib.loads(m.group(1))
            a, v = d.get("advisory", {}), d.get("versions", {})
            title = re.search(r"^# (.+)$", t, re.M)
            out.append({"id": a.get("id"), "package": a.get("package"), "date": str(a.get("date")),
                        "informational": a.get("informational"), "withdrawn": a.get("withdrawn") is not None,
                        "patched": v.get("patched"), "unaffected": v.get("unaffected"),
                        "title": title.group(1) if title else ""})
    return out


def main():
    args = sys.argv[1:]
    if len(args) != 5 or args[1] != "--cargo-audit" or args[3] != "--advisory-db":
        print(__doc__)
        return 64
    tool, db = os.path.realpath(args[2]), os.path.realpath(args[4])
    try:
        out = prepare_out(args[0])
    except SystemExit as exc:
        print(exc)
        return 2
    fd = os.open(os.path.join(out, ".lock"), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    logs = os.path.join(out, "logs")
    os.makedirs(logs)
    rep = {"item": "PQC R8 Rust crate audit", "candidate": "candidates/pqc-r8 (frozen, tag v52.0.0-rc.5)",
           "python": sys.version.split()[0], "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "steps": []}
    checks = []
    try:
        rep["commit"] = git("rev-parse", "HEAD").strip()
        rep["tree"] = git("rev-parse", "HEAD^{tree}").strip()
        before = snapshot()
        checks.append(("repository clean before the run", before["status"] == ""))
        checks.append(("pqc-r8 SHA256SUMS is the frozen tag's",
                       sha(os.path.join(REPO, "candidates", R8, "SHA256SUMS.txt")) == R8_SUMS))
        verified = os.path.join(out, "verified", R8)
        shutil.copytree(os.path.join(REPO, "candidates", R8), verified, symlinks=False)
        ok, detail = verify_copy(verified, R8_SUMS)
        checks.append((f"verified copy of pqc-r8 before the run ({detail})", ok))
        zv = os.path.join(verified, "native", "zvault")
        lockfile = os.path.join(zv, "Cargo.lock")
        rep["cargo_lock_sha256"] = sha(lockfile)

        pk = tomllib.load(open(lockfile, "rb"))["package"]
        reg = [p for p in pk if p.get("source") == CRATES_IO]
        local = [p for p in pk if "source" not in p]
        rep["inventory"] = {"packages": len(pk), "crates_io": len(reg), "local": [p["name"] for p in local]}
        checks.append((f"inventory: {len(pk)} packages = {len(reg)} from crates.io with checksums + {len(local)} local "
                       f"({', '.join(p['name'] for p in local)})",
                       len(pk) == EXPECTED_PACKAGES and len(reg) == EXPECTED_REGISTRY and all("checksum" in p for p in reg)
                       and [p["name"] for p in local] == ["zvault"] and len(reg) + len(local) == len(pk)))

        home = os.path.join(out, "cargo-home")
        os.makedirs(home)
        cenv = {"CARGO_HOME": home, "CARGO_TARGET_DIR": os.path.join(out, "target")}
        if "RUSTUP_HOME" not in os.environ:
            cenv["RUSTUP_HOME"] = os.path.join(os.path.expanduser("~"), ".rustup")
        tc = {t: run(f"0_{t}_version", [t, "--version"], zv, logs, cenv)[1].strip() for t in ("cargo", "rustc")}
        rep["toolchain"] = tc
        pin = re.search(r'channel\s*=\s*"([^"]+)"', open(os.path.join(zv, "rust-toolchain.toml"), encoding="utf-8").read())
        rep["toolchain_pinned"] = pin.group(1) if pin else None
        checks.append((f"toolchain is the candidate's pin {rep['toolchain_pinned']} ({tc['rustc']}; {tc['cargo']})",
                       bool(pin) and all(v.split()[1:2] == [pin.group(1)] for v in tc.values())))
        s, _ = run("1_cargo_fetch", ["cargo", "fetch", "--locked"], zv, logs, cenv)
        rep["steps"].append(s)
        checks.append(("cargo fetch --locked into a private CARGO_HOME", s["exit"] == 0))
        cache = glob.glob(os.path.join(home, "registry", "cache", "*"))
        srcroot = glob.glob(os.path.join(home, "registry", "src", "*"))
        crates, bad = {}, []
        for p in reg:
            fn = f"{p['name']}-{p['version']}.crate"
            hit = [os.path.join(c, fn) for c in cache if os.path.isfile(os.path.join(c, fn))]
            h = sha(hit[0]) if hit else None
            crates[p["name"]] = {"version": p["version"], "checksum": p["checksum"], "crate_sha256": h}
            if h != p["checksum"]:
                bad.append(fn)
        checks.append((f"every downloaded .crate matches its Cargo.lock checksum ({len(reg) - len(bad)}/{len(reg)})",
                       not bad and len(cache) == 1))

        lock_ids = {f"{p['name']} v{p['version']}" for p in pk}
        compiled = {}
        for name, feat in BUILDS:
            b, _ = run(f"2_cargo_build_{name}", ["cargo", "build", "--release", "--locked", "--offline"] + feat, zv, logs,
                       cenv)
            rep["steps"].append(b)
            checks.append((f"vault build {name} compiles (cargo build --release --locked --offline)", b["exit"] == 0))
            s, txt = run(f"2_cargo_tree_{name}", ["cargo", "tree", "--locked", "--offline", "-e", "normal,build",
                                                  "--prefix", "none", "--format", "{p}"] + feat, zv, logs, cenv)
            rep["steps"].append(s)
            compiled[name] = sorted({l.split(" (")[0].strip() for l in txt.splitlines() if l.strip()})
            checks.append((f"cargo tree {name}: {len(compiled[name])} packages in the built graph, all in Cargo.lock",
                           s["exit"] == 0 and bool(compiled[name]) and set(compiled[name]) <= lock_ids))
        rep["compiled"] = {k: len(v) for k, v in compiled.items()}
        rep["compiled_packages"] = compiled
        anyb = set().union(*compiled.values())
        rep["in_lock_not_compiled"] = sorted(lock_ids - anyb)

        def dbstate():
            r = subprocess.run(["git", "-C", db, "status", "--porcelain", "--untracked-files=all"], capture_output=True,
                               text=True)
            h = subprocess.run(["git", "-C", db, "rev-parse", "HEAD"], capture_output=True, text=True)
            return (r.returncode == 0 and h.returncode == 0, r.stdout, h.stdout.strip())
        src_state = dbstate()
        checks.append(("supplied advisory database is a clean Git checkout (no modified or untracked files)",
                       src_state[0] and src_state[1] == "" and len(src_state[2]) == 40))
        snap = os.path.join(out, "advisory-db")  # private snapshot: the audit never reads the supplied checkout
        s, _ = run("3_advisory_db_snapshot", ["git", "clone", "--quiet", "--no-hardlinks", db, snap], out, logs)
        rep["steps"].append(s)
        db = snap
        db_before = dbstate()
        rep["advisory_db_tree"] = subprocess.run(["git", "-C", db, "rev-parse", "HEAD^{tree}"], capture_output=True,
                                                 text=True).stdout.strip()
        checks.append((f"advisory database snapshot in the private output directory at the same commit ({src_state[2][:12]})",
                       s["exit"] == 0 and db_before[0] and db_before[1] == "" and db_before[2] == src_state[2]))
        s, txt = run("3_cargo_audit", [tool, "audit", "--db", db, "--no-fetch", "--file", lockfile, "--json"],
                     zv, logs, cenv)
        rep["steps"].append(s)
        ca = json.loads(txt) if txt.strip().startswith("{") else {}
        vul = ca.get("vulnerabilities", {})
        rep["cargo_audit"] = {"version": run("3a_cargo_audit_version", [tool, "audit", "--version"], zv, logs)[1].strip(),
                              "advisory_count": ca.get("database", {}).get("advisory-count"),
                              "dependency_count": ca.get("lockfile", {}).get("dependency-count"),
                              "vulnerabilities": vul.get("count"), "warnings": ca.get("warnings")}
        rep["advisory_db_commit"] = subprocess.run(["git", "-C", db, "log", "-1", "--format=%H %cI"], capture_output=True,
                                                   text=True).stdout.strip()
        checks.append((f"cargo-audit: {vul.get('count')} vulnerabilities in {rep['cargo_audit']['dependency_count']} "
                       f"packages ({rep['cargo_audit']['advisory_count']} advisories, db {rep['advisory_db_commit'][:12]})",
                       ca != {} and vul.get("found") is False and vul.get("count") == 0
                       and rep["cargo_audit"]["dependency_count"] == EXPECTED_PACKAGES))
        rep["advisories_for_these_names"] = advisories_for(db, {p["name"] for p in reg})
        db_after = dbstate()
        checks.append(("advisory database snapshot unchanged during the audit (same commit, still clean)",
                       db_after == db_before and db_after[1] == ""))
        neg = os.path.join(out, "negative-control")
        os.makedirs(neg)
        with open(os.path.join(neg, "Cargo.lock"), "w", encoding="utf-8") as f:
            f.write('version = 4\n\n[[package]]\nname = "sha2"\nversion = "0.9.7"\nsource = "%s"\nchecksum = "%s"\n'
                    % (CRATES_IO, "0" * 64))
        s, txt = run("3b_cargo_audit_negative_control", [tool, "audit", "--db", db, "--no-fetch", "--file",
                                                         os.path.join(neg, "Cargo.lock"), "--json"], neg, logs, cenv)
        rep["steps"].append(s)
        nc = json.loads(txt) if txt.strip().startswith("{") else {}
        ids = [v["advisory"]["id"] for v in nc.get("vulnerabilities", {}).get("list", [])]
        checks.append((f"negative control: the same tool and database flag a known-vulnerable lock (sha2 0.9.7 -> {ids})",
                       "RUSTSEC-2021-0100" in ids))

        yanked, idx_bad, newer = [], [], {}
        for p in reg:
            ent = [json.loads(l) for l in urllib.request.urlopen(index_url(p["name"]), timeout=60).read().decode()
                   .splitlines() if l.strip()]
            mine = [e for e in ent if e["vers"] == p["version"]]
            if not mine or mine[0]["yanked"]:
                yanked.append(f"{p['name']} {p['version']}")
            if not mine or mine[0]["cksum"] != p["checksum"]:
                idx_bad.append(p["name"])
            stable = [e["vers"] for e in ent if not e["yanked"] and "-" not in e["vers"].split("+")[0]]
            top = max(stable, key=semver_key) if stable else None
            if top and semver_key(top) > semver_key(p["version"]):
                newer[p["name"]] = {"locked": p["version"], "newest_stable": top}
        rep["newer_on_crates_io"] = newer
        checks.append((f"crates.io index: no locked version yanked ({len(reg) - len(yanked)}/{len(reg)})", not yanked))
        checks.append((f"crates.io index checksum equals Cargo.lock ({len(reg) - len(idx_bad)}/{len(reg)})", not idx_bad))

        lic_bad, unsafe = [], {}
        src = srcroot[0] if len(srcroot) == 1 else ""
        for p in reg:
            d = os.path.join(src, f"{p['name']}-{p['version']}")
            meta = tomllib.load(open(os.path.join(d, "Cargo.toml"), "rb"))["package"]
            lic = meta.get("license") or ""
            crates[p["name"]]["license"] = lic or ("license-file: " + meta.get("license-file", "?"))
            if not any(re.fullmatch(r"\(?\s*(MIT|Apache-2\.0)\s*\)?", t.strip()) for t in re.split(r"\bOR\b", lic)):
                lic_bad.append(p["name"])
            unsafe[p["name"]] = dict(count_unsafe(d), compiled=f"{p['name']} v{p['version']}" in anyb)
        for f in ("lib.rs", "zgk1.rs", "testexport.rs"):
            unsafe[f"zvault/{f}"] = dict(count_unsafe(os.path.join(zv, "src", f)), compiled=True,
                                         note="test builds only" if f == "testexport.rs" else "all builds")
        rep["crates"] = crates
        rep["unsafe_lexical"] = unsafe
        checks.append((f"every license offers MIT or Apache-2.0 ({len(reg) - len(lic_bad)}/{len(reg)})", not lic_bad))

        ok, detail = verify_copy(verified, R8_SUMS)
        checks.append((f"verified copy of pqc-r8 unchanged after the run ({detail})", ok))
        after = snapshot()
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
    rep["scope"] = ("Virtual/model scope. Frozen candidate not modified. The advisory result holds as of the recorded "
                    "advisory-db commit. Unsafe counts are lexical (all .rs files in each crate, compiled or not), not "
                    "a soundness review. No promotion, no freeze, no cutover.")
    with open(os.path.join(out, "CRATE_AUDIT_REPORT.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=1)
    md = [f"# PQC R8 Rust crate audit: {rep['result']}", "",
          f"Commit `{rep.get('commit')}` · Cargo.lock `{rep.get('cargo_lock_sha256')}` · advisory-db "
          f"`{rep.get('advisory_db_commit')}`", "", "| Check | Result |", "|---|---|"] + \
         [f"| {c['check']} | {c['result']} |" for c in rep["checks"]] + \
         ["", "| Crate | Version | License | Compiled | unsafe (lexical) |", "|---|---|---|---|---|"] + \
         [f"| {n} | {c['version']} | {c.get('license')} | {rep['unsafe_lexical'].get(n, {}).get('compiled')} | "
          f"{rep['unsafe_lexical'].get(n, {}).get('total')} |" for n, c in sorted(rep.get("crates", {}).items())] + \
         ["", f"zvault's own code: {[(k, v['total'], v['note']) for k, v in rep.get('unsafe_lexical', {}).items() if k.startswith('zvault/')]}",
          f"In Cargo.lock but compiled by no build: {rep.get('in_lock_not_compiled')}",
          f"Newer stable on crates.io: {rep.get('newer_on_crates_io')}",
          f"Advisories that exist for these crate names (any version): "
          f"{[(a['id'], a['package'], a['patched']) for a in rep.get('advisories_for_these_names', [])]}",
          "", rep["scope"]]
    with open(os.path.join(out, "CRATE_AUDIT_REPORT.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    for c in rep["checks"]:
        print(f"{c['result']:4}  {c['check']}")
    print(f"PQC R8 CRATE AUDIT: {rep['result']}")
    return 0 if rep["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
