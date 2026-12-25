"""Package FIRE runner (Seat C, 2026-12-25; Human Gate ruling HG-2026-12-25-F1).

Placement is not runtime qualification. For every Central package a change adds (a folder under kit/layer1/packages/
present in the change and absent from the base), this runner, taken from the BASE commit with the base's FIRE record,
package index and gate:
  1. INTEGRITY  checks every package folder of the change complete and exact against the base's index (the gate's own
                package check); nothing runs unless this passes;
  2. STATIC     checks each added package has a well-formed entry in the base's FIRE record (the ratchet's own rule);
  3. EXECUTION  runs each recorded command in a throwaway copy of that package alone and compares the exit code and
                the success line; a not_runnable entry is reported with its ruling and is not run.
Placement and static references are the trusted gate's (migration-gate-trusted); this runner never reports them as
runtime results.

Commands are argv lists from the trusted record. "{python}" stands for this interpreter run as `python3 -E -s -B`
(environment variables, user site-packages and bytecode writing off). Not -I: -I also drops the script's own folder
from the import path, and package code imports its own modules; the throwaway copy holds that one package only.
The environment is reduced to PATH, LANG, a throwaway HOME and TMPDIR. Success line: the last non-empty line of the
stream the run records ("stream": "stdout" or "stderr"; unittest prints its summary on stderr) must start with
expect_line; the exit code must equal expect_exit.
Each run starts in a process group of its own; when it ends, anything still running in that group, or with its working
folder in the run's throwaway folder, is killed and the run FAILS. The whole base tree and the whole change tree
(everything but .git) must be unchanged after every run has ended and been cleaned up.
This is not a sandbox: a run has the job's user, network and read access, shares /tmp outside its TMPDIR, and a
process that leaves both its group and its throwaway folder is not seen. The whole-tree check after cleanup catches
what such a process did before cleanup, not what it does later.

  python3 -I -B fire.py --base BASE_TREE --cand CANDIDATE_TREE [--all]
--all fires every package folder present in the candidate (evidence runs), not only the added ones.
Exit 0 PASS, 1 FAIL, 2 invalid input."""
import argparse, hashlib, importlib.util, json, os, shutil, signal, subprocess, sys, tempfile

PACKAGE_ROOT = "kit/layer1/packages/"
DEFAULT_TIMEOUT = 600


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def folders(root):
    p = os.path.join(root, PACKAGE_ROOT)
    if not os.path.isdir(p) or os.path.islink(p.rstrip("/")):
        return set()
    return {e for e in os.listdir(p) if os.path.isdir(os.path.join(p, e)) and not os.path.islink(os.path.join(p, e))}


def tree_digest(root):
    """Every entry of the tree but a top-level .git: path, mode, and file bytes or link target (qualification E1)."""
    h = hashlib.sha256()
    for d, dirs, fs in os.walk(root):
        dirs[:] = sorted(x for x in dirs if not (d == root and x == ".git"))
        for f in sorted(dirs + fs):
            q = os.path.join(d, f)
            st = os.lstat(q)
            h.update(os.path.relpath(q, root).encode() + b"\0" + oct(st.st_mode).encode() + b"\0")
            if os.path.islink(q):
                h.update(os.readlink(q).encode() + b"\0")
            elif os.path.isfile(q):
                with open(q, "rb") as fh:
                    h.update(hashlib.sha256(fh.read()).digest())
    return h.hexdigest()


def _live(pgid, work):
    """Processes, not zombies, in process group pgid or with their working folder inside work (Linux /proc)."""
    found, w = [], os.path.realpath(work)
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        return found
    for p in pids:
        try:
            st = open(f"/proc/{p}/stat").read()
            fields = st[st.rindex(")") + 2:].split()
            if fields[0] == "Z":
                continue
            cwd = ""
            try:
                cwd = os.readlink(f"/proc/{p}/cwd")
            except OSError:
                pass
            if int(fields[2]) == pgid or cwd == w or cwd.startswith(w + os.sep):
                found.append(int(p))
        except (OSError, ValueError, IndexError):
            continue
    return [p for p in found if p != os.getpid()]


def _kill_left(pgid, work):
    left = _live(pgid, work)
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    for p in left:
        try:
            os.kill(p, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    return left


def last_line(text):
    lines = [l for l in text.splitlines() if l.strip()]
    return lines[-1].strip() if lines else ""


def run_one(pkg_dir, run, timeout):
    work = tempfile.mkdtemp(prefix="fire.")
    try:
        copy = os.path.join(work, "pkg")
        shutil.copytree(pkg_dir, copy, symlinks=True)
        home = os.path.join(work, "home"); tmp = os.path.join(work, "tmp")
        os.makedirs(home); os.makedirs(tmp)
        argv = []
        for x in run["argv"]:
            argv += [sys.executable, "-E", "-s", "-B"] if x == "{python}" else [x]
        env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": home, "TMPDIR": tmp,
               "PYTHONDONTWRITEBYTECODE": "1"}
        cwd = os.path.join(copy, run["cwd"])
        rc_, rp_ = os.path.realpath(copy), os.path.realpath(cwd)
        if not (rp_ == rc_ or rp_.startswith(rc_ + os.sep)) or not os.path.isdir(cwd):
            return False, f"cwd {run['cwd']!r} is not a folder inside the package"
        try:
            p = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True, errors="replace", start_new_session=True)
        except OSError as e:
            return False, f"could not start: {e}"
        try:
            out, err = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_left(p.pid, work); p.communicate()
            return False, f"timed out after {timeout}s"
        left = _kill_left(p.pid, work)                  # qualification E3/E4: nothing may outlive the run
        line = last_line(out if run["stream"] == "stdout" else err)
        ok = p.returncode == run["expect_exit"] and line.startswith(run["expect_line"]) and not left
        return ok, f"exit {p.returncode} (expected {run['expect_exit']}) | last {run['stream']} line: {line[:160]!r}" + \
            ("" if line.startswith(run["expect_line"]) else f" (expected to start with {run['expect_line']!r})") + \
            (f" | {len(left)} process(es) still running after the run ended (killed)" if left else "")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--cand", required=True)
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args(argv)
    mig = os.path.join(a.base, "kit/migration")
    try:
        G = load(os.path.join(mig, "migration_gate.py"), "fire_trusted_gate")
        R = load(os.path.join(mig, "gate_ratchet.py"), "fire_trusted_ratchet")
        required = json.load(open(os.path.join(mig, "REQUIRED_CENTRAL_488bbf9.json")))
        req = required["required"] if isinstance(required, dict) else required
        index = G.validate_packages(json.load(open(os.path.join(mig, "PACKAGES.json"))), req)
        fire = json.load(open(os.path.join(mig, "FIRE.json")))
        rulings = json.load(open(os.path.join(mig, "RULINGS.json")))
    except (OSError, ValueError, KeyError) as e:
        print(f"PACKAGE FIRE: INVALID INPUT on the base: {type(e).__name__}: {e}"); return 2
    if not isinstance(fire, dict) or fire.get("schema") != R.FIRE_SCHEMA or not isinstance(fire.get("packages"), dict):
        print("PACKAGE FIRE: INVALID INPUT: the base's FIRE record has the wrong schema"); return 2
    targets = sorted(folders(a.cand) if a.all else folders(a.cand) - folders(a.base))
    print(f"PACKAGE FIRE: {len(targets)} package(s) to fire ({'all present' if a.all else 'added by this change'})")
    present, pfails = G.package_check(a.cand, index)
    print(f"INTEGRITY: {len(present)} package folder(s) present, {len(pfails)} problem(s)")
    for x in pfails[:50]:
        print(f"INTEGRITY FAIL: {x}")
    if pfails:
        print("PACKAGE FIRE: FAIL — a package folder is not complete and exact; nothing was run"); return 1
    static, runs = [], []
    for name in targets:
        e = fire["packages"].get(name)
        prob = f"{name}: no entry in the base's FIRE record" if e is None else R.fire_entry_problem(name, e, rulings)
        if prob:
            static.append(prob)
        else:
            runs.append((name, e))
    print(f"STATIC: {len(runs)} entr(ies) well formed, {len(static)} problem(s)")
    for x in static:
        print(f"STATIC FAIL: {x}")
    if static:
        print("PACKAGE FIRE: FAIL — a package has no usable FIRE entry; nothing was run"); return 1
    before = (tree_digest(a.base), tree_digest(a.cand)) if targets else None
    bad = 0
    for name, e in runs:
        if "not_runnable" in e:
            print(f"EXECUTION NOT RUNNABLE: {name}: {e['not_runnable']['reason']} (ruling {e['not_runnable']['ruling']})")
            continue
        for i, run in enumerate(e["runs"]):
            ok, detail = run_one(os.path.join(a.cand, PACKAGE_ROOT, name), run, int(run.get("timeout", DEFAULT_TIMEOUT)))
            bad += not ok
            print(f"EXECUTION {'PASS' if ok else 'FAIL'}: {name} run {i + 1}/{len(e['runs'])} "
                  f"[{run['cwd']}] {' '.join(run['argv'])} | {detail}")
    if targets:
        b_now, c_now = tree_digest(a.base), tree_digest(a.cand)
        if b_now != before[0] or c_now != before[1]:
            print("EXECUTION FAIL: the repository changed while firing "
                  f"({'base' if b_now != before[0] else ''}{' and ' if b_now != before[0] and c_now != before[1] else ''}"
                  f"{'change' if c_now != before[1] else ''} tree; every run is in a copy; this must not happen)")
            bad += 1
    print("NOTE: placement and static references are judged by the trusted gate (migration-gate-trusted), "
          "not by this runner.")
    if bad:
        print(f"PACKAGE FIRE: FAIL — {bad} run(s) did not fire as recorded"); return 1
    print(f"PACKAGE FIRE: PASS — {sum(len(e.get('runs') or []) for _, e in runs)} run(s) fired as recorded, "
          f"{sum(1 for _, e in runs if 'not_runnable' in e)} not runnable by ruling")
    return 0


if __name__ == "__main__":
    sys.exit(main())
