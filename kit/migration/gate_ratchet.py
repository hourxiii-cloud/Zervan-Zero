"""Migration gate ratchet (PR-01 rev 3; Seat B B-R2-04/07/08/15 built in).

The governing inputs are taken ONLY from the directory this script runs from (the TRUSTED revision; in CI the base
branch checkout, see .github/workflows/migration-gate-trusted.yml): the gate code, REQUIRED_CENTRAL_488bbf9.json,
EXCLUSIONS.json, RULINGS.json and GATE_BASELINE.json. The candidate tree (--repo) is only read and parsed, never
executed, and its own copies of those files are never used to judge it.

Modes
  SELF     --repo is the trusted repository itself (push to main, local run): run and compare.
  NORMAL   candidate changes no governing file: trusted gate on the candidate, compared with CURRENT main (the trusted
           tree evaluated now, rev 8); while main has defects, FAIL unless the count goes down (every migration PR must
           lower it) — except MAINTENANCE (ruling D1): no file where a required unit is placed changed and the gate
           result is identical to main; its approval is the Human Gate's merge. At 0 defects the rule is
           "no regression" (ruling D2).
  RULING   candidate changes governing files ONLY (plus the kit/SLIM_SHA256SUMS.txt lines for those files): every change is
           listed (rulings, exclusions, required set, baseline, gate code), and its effect is evaluated: the trusted gate runs
           on the candidate with the candidate's rulings, exclusions and package index. FAIL if a requirement newly fails,
           moves to a worse tier or changes its evidence, or if a new baseline forgives more than the old one (see
           judge_ruling()). New gate code and a new required set are listed, NOT evaluated. A PASS is not an approval:
           authority is the Human Gate's merge of that PR, not this job.
  MIXED    candidate changes governing files AND anything else: FAIL. Rulings and code never travel together,
           except as a TRANSITION.
  TRANSITION  a MIXED candidate that is exactly one change approved beforehand, file by file, by a ruling ON MAIN:
           one version ruling and the corrected unit it names, so that main goes from the old authorized version to the
           new one in one step and the failing set stays identical (see transition()). Nothing in the candidate can
           approve it. Everything else about MIXED is unchanged: FAIL.
  The changed set is derived by comparing the candidate tree with the trusted tree (B-R3-05); --changed is only
  cross-checked and reported when it omits files.
Governing files (PR-10, Human Gate rulings HG-2026-12-24-G1 and -G2): besides the kit/migration inputs and gate code,
every file under .github/workflows/ (so no PR can add or alter a workflow, or fake a required check's name, except
alone in a RULING PR) and the inversion harness and its self-test (kit/deploy/inversions/run_inversions.py,
test_harness.py); per HG-2026-12-24-G3 also requirements.txt (the CI jobs install it before running anything) and every
file under .github/actions/ (local actions a workflow could call).
Break list (HG-2026-12-24-G2): in NORMAL mode the candidate's kit/deploy/inversions/mutations.py is read as data (ast,
never executed) and compared with the trusted tree's: no break may be dropped; a break whose text still matches its
target exactly once may not change; a break whose text no longer matches (stale) may be re-pointed only when a
trusted ruling lists it under "break_repoints" with the new entry's hash (entry_sha256). Otherwise FAIL.
Ratchet (per requirement, B-R2-15): FAIL if a requirement satisfied at baseline now fails; if a failing requirement
moves to a worse tier (absent < module placed without the unit < only elsewhere < wrong version < unreferenced <
satisfied); if it stays in its tier but its
class or evidence changes; if the total rises; or if the required set's hash differs from the baseline's.
Exit 0 pass, 1 regression / MIXED, 2 could not run.
Usage: python3 -I -B gate_ratchet.py [--repo DIR [--changed CHANGED_FILES.txt]] [--write-baseline]"""
import argparse, ast, hashlib, importlib.util, json, os, stat, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TRUSTED_ROOT = os.path.dirname(os.path.dirname(HERE))
PACKAGES = "PACKAGES.json"                      # HG-2026-12-25-P1: the Central package index (governing input)
INPUTS = ("REQUIRED_CENTRAL_488bbf9.json", "EXCLUSIONS.json", "RULINGS.json", PACKAGES)
_spec = importlib.util.spec_from_file_location("migration_gate", os.path.join(HERE, "migration_gate.py"))   # always the trusted copy
G = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(G)
GOVERNING = tuple("kit/migration/" + n for n in INPUTS + ("GATE_BASELINE.json", "REGISTER_REPORT_488bbf9.json", "migration_gate.py", "gate_ratchet.py",
                                                         "register.py", "test_migration_gate.py", "packages.py",
                                                         "FIRE.json", "fire.py")) + \
            (".github/workflows/migration-gate.yml", ".github/workflows/migration-gate-trusted.yml") + \
            ("kit/deploy/inversions/run_inversions.py", "kit/deploy/inversions/test_harness.py") + \
            ("requirements.txt",)                                                                 # HG-2026-12-24-G2, -G3
GOVERNING_PREFIXES = (".github/workflows/", ".github/actions/")                                  # HG-2026-12-24-G1, -G3
BREAKS = "kit/deploy/inversions/mutations.py"
BREAK_TARGETS = {"V": "kit/deploy/validate_deployment.py", "S": "kit/deploy/check_repository_settings.py"}


def is_governing(p):
    """A governing file, anything under a governing prefix, or the prefix's directory entry itself (a symlink standing
    in for the whole directory: PR-10 qualification S6)."""
    return p in GOVERNING or p.startswith(GOVERNING_PREFIXES) or p in {x.rstrip("/") for x in GOVERNING_PREFIXES}
TIER = {"F2": 0, "F4": 0, "F5": 0, "F8": 0, "F9": 0, "F12": 0,   # absent entirely / ruling defect
        "F1": 1,                                                # module placed, unit absent
        "F6": 2,                                                # body only elsewhere
        "F3": 3, "F10": 3, "F11": 3,                            # placed, wrong version
        "F7": 4}                                                # placed, right version, unreferenced


def code(cls):
    return cls.split(" ", 1)[0]


def fsha(path):
    """SHA-256 of a regular file that is not a symlink; None for anything else (never follows links, never reads
    devices or FIFOs)."""
    try:
        st = os.lstat(path)
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode):
        return None
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def tree_files(root):
    """Every entry of the tree except .git. A symbolic link to a directory is an entry of its own (os.walk lists it
    among directories and never follows it), so adding or changing one is a change (PR-10 qualification F4)."""
    out = {}
    for d, dirs, fs in os.walk(root):
        dirs[:] = [x for x in dirs if x != ".git"]
        fs = list(fs) + [x for x in dirs if os.path.islink(os.path.join(d, x))]
        for f in fs:
            p = os.path.join(d, f)
            out[os.path.relpath(p, root).replace(os.sep, "/")] = p
    return out


def changed_files(repo):
    """B-R3-05: the changed set is DERIVED by comparing every file of the candidate with the trusted tree, never taken
    from a supplied list. A PR must be up to date with main: files changed on main since it branched show as changed,
    which can only make the verdict stricter (MIXED), never looser."""
    t, c = tree_files(TRUSTED_ROOT), tree_files(repo)
    both = set(t) & set(c)
    return sorted({p for p in both if ident(t[p]) != ident(c[p])} | (set(t) ^ set(c)))


def ident(q):
    """Object identity: a symlink is its target string (B-R5-01, never followed); a regular file is its bytes and
    executable bit (B-R4-01); anything else (device, FIFO, socket) is its type and is never read (rev 8: a symlink or
    device could otherwise make the trusted job read forever)."""
    st = os.lstat(q)
    if stat.S_ISLNK(st.st_mode):
        return ("link", os.readlink(q))
    if not stat.S_ISREG(st.st_mode):
        return ("special", stat.S_IFMT(st.st_mode))
    return ("file", fsha(q), bool(st.st_mode & 0o111))


SUMS = "kit/SLIM_SHA256SUMS.txt"


def sums_only_for_governing(repo):
    """True when every line that differs in kit/SLIM_SHA256SUMS.txt names a governing file (the checksum update every
    governing change requires); such a sums change travels with a RULING PR instead of making it MIXED (rev 8)."""
    def lines(root):
        p = os.path.join(root, SUMS)
        if fsha(p) is None:
            return None
        return set(open(p, encoding="utf-8", errors="replace").read().splitlines())
    a, b = lines(TRUSTED_ROOT), lines(repo)
    if a is None or b is None:
        return False
    paths = {l.split("  ", 1)[1] if "  " in l else l for l in a ^ b}
    return bool(paths) and all(is_governing(p) for p in paths)


def mode_of(repo, changed=None):
    """Pure: decide the mode from the candidate tree. `changed` (the PR's own list) is only cross-checked."""
    if os.path.realpath(repo) == os.path.realpath(TRUSTED_ROOT):
        return "SELF", [], []
    derived = changed_files(repo)
    gov = [p for p in derived if is_governing(p)]
    other = [p for p in derived if not is_governing(p)]
    if SUMS in other and sums_only_for_governing(repo):
        other = [p for p in other if p != SUMS]
        gov = gov + [SUMS]
    missing = sorted(set(derived) - set(changed)) if changed is not None else []
    if gov and other:
        return "MIXED", gov, missing
    return ("RULING" if gov else "NORMAL"), gov, missing


PACKAGE_ROOT = "kit/layer1/packages/"           # HG-2026-12-25-P1; must equal migration_gate.PACKAGE_ROOT


def placement_paths(required, roots):
    """Every path where a required unit is (or would be) placed: each required path under each placement root.
    Excluded identities are included — a ruling takes a unit out of the count, not its path out of migration content."""
    req = required.get("required") if isinstance(required, dict) else required
    return {root + r["path"] for r in req for root in roots}


def maintenance(changed, required, before, now, roots):
    """Human Gate ruling D1 (2026-12-22): a NORMAL PR that does not lower the count passes only as MAINTENANCE —
    (1) it changes at least one file, (2) none of them is where a required unit is placed, and (3) the full gate
    result (every failing identity, its class and its evidence) is identical to current main. Pure; returns (ok, why)."""
    if not changed:
        return False, "the PR changes no file"
    hit = sorted((set(changed) & placement_paths(required, roots)) |
                 {p for p in changed if p.startswith(PACKAGE_ROOT) or p == PACKAGE_ROOT.rstrip("/")})
    if hit:
        return False, f"{len(hit)} changed file(s) are where required units are placed, e.g. {hit[:3]}"
    if now != before:
        diff = sorted(set(now) ^ set(before) | {i for i in set(now) & set(before) if now[i] != before[i]})
        return False, f"the gate result differs from current main for {len(diff)} identity(ies), e.g. {diff[:3]}"
    return True, f"{len(changed)} file(s) changed, none where a required unit is placed; gate result identical to current main"


FIRE = "FIRE.json"                              # HG-2026-12-25-F1: the package FIRE record (governing)
FIRE_SCHEMA = "ZERVAN-PACKAGE-FIRE-v1"


def fire_entry_problem(name, entry, rulings):
    """HG-2026-12-25-F1. An entry either lists runs (each: cwd, argv, expect_exit, stream, expect_line) or is not_runnable
    with a reason and the id of a ruling that exists on the trusted tree. None when the entry is well formed."""
    if not isinstance(entry, dict):
        return f"{name}: FIRE entry is not an object"
    runs, nr = entry.get("runs"), entry.get("not_runnable")
    if (runs is None) == (nr is None):
        return f"{name}: FIRE entry must have exactly one of runs / not_runnable"
    if nr is not None:
        if not isinstance(nr, dict) or not isinstance(nr.get("reason"), str) or not nr["reason"].strip():
            return f"{name}: not_runnable needs a reason"
        if not isinstance(nr.get("ruling"), str) or nr["ruling"] not in (rulings or {}):
            return f"{name}: not_runnable names no ruling on main ({nr.get('ruling')!r})"
        return None
    if not isinstance(runs, list) or not runs:
        return f"{name}: runs must be a non-empty list"
    for i, r in enumerate(runs):
        if not isinstance(r, dict) or not isinstance(r.get("cwd"), str) or r["cwd"].startswith("/") or \
                ".." in r["cwd"].split("/") or not isinstance(r.get("argv"), list) or not r["argv"] or \
                not all(isinstance(x, str) for x in r["argv"]) or not isinstance(r.get("expect_exit"), int) or \
                isinstance(r.get("expect_exit"), bool) or not isinstance(r.get("expect_line"), str) or \
                not r["expect_line"].strip() or r.get("stream") not in ("stdout", "stderr"):
            return (f"{name}: run {i} is malformed (cwd inside the package, argv list of strings, expect_exit int, "
                    f"stream stdout or stderr, expect_line)")
    return None


def package_folders(root):
    top = os.path.join(root, PACKAGE_ROOT)
    if not os.path.isdir(top) or os.path.islink(top.rstrip("/")):
        return set()
    return {e for e in os.listdir(top) if os.path.isdir(os.path.join(top, e)) and not os.path.islink(os.path.join(top, e))}


def fire_gaps(here, trusted_root, repo):
    """HG-2026-12-25-F1: every package folder a NORMAL PR adds needs a well-formed entry in the TRUSTED FIRE record
    (main's), so the package-fire check has something to run, or a ruling that it cannot run. Static only: the
    running is done by the package-fire job. Returns a list of problems."""
    added = sorted(package_folders(repo) - package_folders(trusted_root))
    if not added:
        return []
    p = os.path.join(here, FIRE)
    if not os.path.lexists(p):
        return [f"{len(added)} package folder(s) added, but main has no FIRE record ({FIRE}), e.g. {added[:3]}"]
    try:
        fire = json.loads(_read_small(p))
    except (ValueError, OSError) as e:
        return [f"main's FIRE record is unreadable: {e}"]
    try:
        rulings = G.strict_json(os.path.join(here, INPUTS[2]))
    except (ValueError, OSError):
        rulings = {}
    if not isinstance(fire, dict) or fire.get("schema") != FIRE_SCHEMA or not isinstance(fire.get("packages"), dict):
        return [f"main's FIRE record has the wrong schema"]
    out = []
    for name in added:
        if name not in fire["packages"]:
            out.append(f"{name}: no entry in main's FIRE record")
            continue
        prob = fire_entry_problem(name, fire["packages"][name], rulings)
        if prob:
            out.append(prob)
    return out


RULING_FIELDS = {"approved_by", "covers", "date", "sha256", "text", "versions"}
APPROVAL_FIELDS = {"approved_by", "covers", "date", "sha256", "text", "transition"}
TRANSITION_FIELDS = {"ruling_id", "ruling_sha256", "units", "files"}


def canonical_sha256(value):
    """SHA-256 of a JSON value in one fixed form: sorted keys, no spaces, UTF-8."""
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def approval_problem(aid, a):
    """a is a ruling with a transition field. None when an approval says completely what it approves; otherwise what is missing."""
    hexa = lambda x: isinstance(x, str) and G.HEX64.fullmatch(x) is not None
    if set(a) != APPROVAL_FIELDS or a["covers"] != []:
        return f"{aid}: an approval has exactly the fields {sorted(APPROVAL_FIELDS)}, with an empty covers"
    if not all(isinstance(a[k], str) and a[k].strip() for k in ("approved_by", "date", "text")) or \
            hashlib.sha256(a["text"].encode("utf-8")).hexdigest() != a["sha256"]:
        return f"{aid}: approved_by, date and text must be text, and sha256 the hash of the text"
    a = a["transition"]
    if not isinstance(a, dict) or set(a) != TRANSITION_FIELDS:
        return f"{aid}: transition has exactly the fields {sorted(TRANSITION_FIELDS)}"
    if not isinstance(a["ruling_id"], str) or not a["ruling_id"].strip() or not hexa(a["ruling_sha256"]):
        return f"{aid}: ruling_id must be text, ruling_sha256 a SHA-256 value"
    if not isinstance(a["units"], dict) or not a["units"] or not all(
            isinstance(u, dict) and set(u) == {"from", "to"} and hexa(u["from"]) and hexa(u["to"]) and u["from"] != u["to"]
            for u in a["units"].values()):
        return f"{aid}: units must map each identity to two different SHA-256 values, from and to"
    if not isinstance(a["files"], dict) or not a["files"] or not all(
            isinstance(f, dict) and set(f) == {"from", "to", "executable"} and hexa(f["to"]) and (f["from"] is None or hexa(f["from"]))
            and f["from"] != f["to"] and isinstance(f["executable"], bool) for f in a["files"].values()):
        return f"{aid}: files must map each path to from (null for a new file), to and executable"
    return None


def transition(repo):
    """Is this MIXED candidate exactly one approved transition? Returns (approval id or None, problems, notes).

    The approval is a ruling with a transition field in the trusted tree's RULINGS.json, so the Human Gate merged it before
    and apart from the candidate; one that the candidate brings along approves nothing. All of these must hold:
    T1  of the governing files only RULINGS.json changes (the checksum lines are judged under T5);
    T2  RULINGS.json is main's plus exactly one ruling, and that ruling equals the approved one (SHA-256 of
        its canonical JSON); it carries versions and nothing else that acts;
    T3  every named unit is satisfied on main now, by the approved from-version: an existing defect cannot be excused;
    T4  in the candidate every placed copy of it is the approved to-version;
    T5  the changed files are exactly the approved ones, each from and to the approved bytes and mode, with exactly their
        checksum lines; and by main's own rulings the candidate differs from main by exactly the named units;
    T6  with the new ruling the failing identities, classes and evidence are the same as on main;
    T7  every other protection of a NORMAL PR holds (packages, flat copies, FIRE record, break list).
    T8  Anything else is MIXED and fails. No baseline is read or written."""
    here = lambda n: os.path.join(HERE, n)
    there = lambda n: os.path.join(repo, "kit/migration", n)
    old = G.strict_json(here(INPUTS[2]))
    approvals = {k: v for k, v in old.items() if "transition" in v}
    if not approvals:
        return None, ["main holds no approved transition"], []
    bad = [q for q in (approval_problem(k, v) for k, v in sorted(approvals.items())) if q]
    if bad:
        return None, [f"an approval on main is malformed: {q}" for q in bad], []
    changed = changed_files(repo)
    rulings_path = "kit/migration/" + INPUTS[2]
    gov = [q for q in changed if is_governing(q)]
    if gov != [rulings_path]:
        return None, [f"T1 governing files other than {INPUTS[2]} change, or it does not: {gov[:5]}"], []
    kinds = lambda root, q: ident(os.path.join(root, q)) if os.path.lexists(os.path.join(root, q)) else None
    for q in (rulings_path, SUMS):                              # a plain file with main's mode, read within the size bound
        was, now = (i[0:1] + i[2:] if i else None for i in (kinds(TRUSTED_ROOT, q), kinds(repo, q)))
        if now != was or now not in (("file", False), ("file", True)):
            return None, [f"T1 {q} is missing, not a regular file, or has another mode"], []
        _read_small(os.path.join(repo, q))
    new = G.strict_json(there(INPUTS[2]))
    if not isinstance(new, dict) or any(k not in new or new[k] != v for k, v in old.items()) or len(new) != len(old) + 1:
        return None, ["T2 RULINGS.json is not main's plus exactly one new ruling"], []
    rid = next(k for k in new if k not in old)
    ruling = new[rid]
    named = [k for k, v in approvals.items() if v["transition"]["ruling_id"] == rid]
    if len(named) != 1:
        return None, [f"T2 ruling {rid} is named by {len(named)} approvals on main, not by one"], []
    aid, by, a = named[0], approvals[named[0]], approvals[named[0]]["transition"]
    problems = []
    if canonical_sha256(ruling) != a["ruling_sha256"]:
        problems.append(f"T2 ruling {rid} is not the approved text and content")
    if not isinstance(ruling, dict) or set(ruling) != RULING_FIELDS or ruling["covers"] != [] or \
            ruling["versions"] != {i: u["to"] for i, u in a["units"].items()} or \
            not isinstance(ruling["text"], str) or hashlib.sha256(ruling["text"].encode("utf-8")).hexdigest() != ruling["sha256"]:
        problems.append(f"T2 ruling {rid} must carry the approved versions, an empty covers, the hash of its text and nothing else")
    decided = {i for v in old.values() for i in (v.get("versions") or {})}
    problems += [f"T3 {i} already has a version ruling on main" for i in sorted(set(a["units"]) & decided)]
    if problems:
        return aid, problems, []
    load = lambda n: G.strict_json(here(n))
    required, exclusions, packages = load(INPUTS[0]), load(INPUTS[1]), load_packages(HERE)
    main_rep = G.gate(required, exclusions, old, TRUSTED_ROOT, packages)
    under_old = G.gate(required, exclusions, old, repo, packages)
    under_new = G.gate(required, exclusions, new, repo, packages)
    rows = {r["identity"]: r for r in G.validate_required(required)}
    before = {f["identity"] for f in main_rep["failures"]}
    out = {e["identity"] for e in exclusions}
    for i, u in sorted(a["units"].items()):
        if i not in rows or i in out:
            problems.append(f"T3 {i} is not a requirement that main judges")
        elif i in before:
            problems.append(f"T3 {i} is a defect on main; a transition cannot excuse it")
        elif rows[i]["body_sha256"] != u["from"]:
            problems.append(f"T3 {i}: main's authorized version is not the approved from-version")
    after = {f["identity"] for f in under_new["failures"]}
    for i in sorted(set(a["units"]) & after):
        problems.append(f"T4 {i}: not every placed copy is the approved to-version, or it is not connected")
    real = [q for q in changed if q not in (rulings_path, SUMS)]
    if set(real) != set(a["files"]):
        problems.append(f"T5 the changed files are not the approved ones: not approved {sorted(set(real) - set(a['files']))[:3]}, "
                        f"not changed {sorted(set(a['files']) - set(real))[:3]}")
    for q in sorted(set(real) & set(a["files"])):
        f, was, now = a["files"][q], kinds(TRUSTED_ROOT, q), kinds(repo, q)
        if (was is not None if f["from"] is None else was is None or was[:2] != ("file", f["from"])):
            problems.append(f"T5 {q}: main does not hold the approved from-version")
        if now != ("file", f["to"], f["executable"]):
            problems.append(f"T5 {q}: not the approved to-version or mode")
    lines = lambda root: set(_read_small(os.path.join(root, SUMS)).decode("utf-8").splitlines())
    covered = [q for q in real + [rulings_path] if q.startswith(("kit/", "layer1/"))]
    gone = {f"{fsha(os.path.join(TRUSTED_ROOT, q))}  {q}" for q in covered if kinds(TRUSTED_ROOT, q) is not None}
    come = {f"{fsha(os.path.join(repo, q))}  {q}" for q in covered if kinds(repo, q) is not None}
    if lines(TRUSTED_ROOT) - lines(repo) != gone or lines(repo) - lines(TRUSTED_ROOT) != come:
        problems.append(f"T5 {SUMS} changes other lines than those of the approved files")
    moved = {f["identity"] for f in under_old["failures"]}
    if moved - before != set(a["units"]) or \
            [f for f in under_old["failures"] if f["identity"] not in a["units"]] != main_rep["failures"]:
        problems.append(f"T5 by main's rulings more or less than the named units differs: {sorted((moved ^ before) ^ set(a['units']))[:3]}")
    if under_new["failures"] != main_rep["failures"] or under_new["packages"] != main_rep["packages"]:
        problems.append(f"T6 the failing set is not identical to main: {len(main_rep['failures'])} -> {len(under_new['failures'])}, "
                        f"e.g. {sorted(before ^ after)[:3]}")
    if under_new["packages"]["failures"]:
        problems.append("T7 a package folder is not complete and exact")
    problems += [f"T7 FIRE record: {q}" for q in fire_gaps(HERE, TRUSTED_ROOT, repo)]
    problems += [f"T7 a flat placement on main is removed: {q}" for q in removed_flat_copies(required, G.ROOTS, repo=repo)[:3]]
    guard, notes = break_guard(repo, old)
    problems += [f"T7 break list: {q}" for q in guard]
    n = len(main_rep["failures"])
    notes += [f"approval {aid} on main: {by['approved_by']}, {by['date']}", f"ruling {rid}: added → {json.dumps(ruling)[:400]}"]
    notes += [f"unit {i}: {u['from'][:12]} → {u['to'][:12]}" for i, u in sorted(a["units"].items())]
    notes += [f"file {q}: {(f['from'] or 'absent')[:12]} → {f['to'][:12]}" for q, f in sorted(a["files"].items())]
    notes += [f"defects {n} → {len(under_new['failures'])}, the same identities, classes and evidence"] if not problems else []
    return aid, problems, notes


def judge_ruling(repo, gov):
    """The effect of a RULING PR on the failing set. Returns (problems, notes). Only the candidate's data is used, never its
    code. The required set is always main's: a ruling cannot be judged against a set that the same PR rewrites."""
    problems, notes = [], []
    here = lambda n: G.strict_json(os.path.join(HERE, n))
    def there(n):
        """The candidate's governing data: a regular file read within the size bound, no key written twice."""
        q = os.path.join(repo, "kit/migration", n)
        if fsha(q) is None:
            raise ValueError(f"{n} is missing or not a regular file")
        _read_small(q)
        return G.strict_json(q)
    required = here(INPUTS[0])
    index = there(PACKAGES) if os.path.lexists(os.path.join(repo, "kit/migration", PACKAGES)) else None
    if index is None and load_packages(HERE) is not None:
        problems.append(f"{PACKAGES} is removed")
    before = G.gate(required, here(INPUTS[1]), here(INPUTS[2]), TRUSTED_ROOT, load_packages(HERE))
    after = G.gate(required, there(INPUTS[1]), there(INPUTS[2]), repo, index)
    total = lambda rep: sum(rep["by_class"].values())
    reg, forward = compare({"total": total(before), "sha256": {INPUTS[0]: ""}, "failing": state_map(before)}, after, "")
    problems += reg
    notes += forward + [f"defects {total(before)} → {total(after)}, judged by main's gate code and required set"] + register_gaps(after)
    problems += [f"package folder: {q}" for q in after["packages"]["failures"] if q not in before["packages"]["failures"]]
    if "kit/migration/GATE_BASELINE.json" in gov:
        old, new = here("GATE_BASELINE.json"), there("GATE_BASELINE.json")
        rep = {"failures": [{"identity": i, "class": f["class"], "evidence": f["evidence"]} for i, f in new["failing"].items()],
               "by_class": {"all": new["total"]}}
        worse, _ = compare({**old, "sha256": {INPUTS[0]: ""}}, rep, "")
        problems += [f"the new baseline forgives more than the old one: {q}" for q in worse]
        if new["total"] != len(new["failing"]):
            problems.append(f"the new baseline states {new['total']} defects and lists {len(new['failing'])}")
        notes.append(f"baseline {old['total']} → {new['total']}")
    code_files = [q for q in gov if q.endswith(".py")]
    if code_files:
        notes.append(f"NOT EVALUATED: {len(code_files)} changed code file(s), e.g. {code_files[:3]}")
    if "kit/migration/" + INPUTS[0] in gov:
        notes.append("NOT EVALUATED: the required set changes. No rule judges that yet; it rests on the Human Gate alone")
    return problems, notes


def regular_paths(root):
    """Every regular file of the tree (no links, folders or special files), by relative path."""
    return {p for p, q in tree_files(root).items() if ident(q)[0] == "file"}


def removed_flat_copies(required, roots, trusted=None, repo=None, trusted_regular=None, cand_regular=None):
    """Human Gate ruling HG-2026-12-25-P2 (PR-12 qualification X1): a flat placement (a required path under a
    placement root) that is a regular file on current main must still be a regular file in the candidate — not
    gone, and not a link (to a file or a folder: qualification Q31), a folder or a special file. A package copy only
    ever adds a placement. Pure when the two sets of regular-file paths are passed."""
    t = trusted_regular if trusted_regular is not None else regular_paths(trusted or TRUSTED_ROOT)
    c = cand_regular if cand_regular is not None else regular_paths(repo)
    return sorted(p for p in placement_paths(required, roots) if p in t and p not in c)


def state_map(rep):
    """HG-2026-12-25-P1: evidence lines about package-folder copies are left out, so adding a byte-exact package does
    not count as churn for a unit whose class is unchanged; a class change, and every flat-copy line, still count."""
    return {f["identity"]: {"class": code(f["class"]),
                            "evidence": [e for e in f.get("evidence", []) if not str(e).startswith(PACKAGE_ROOT)]}
            for f in rep["failures"]}


def load_packages(here):
    """The trusted package index, or None when the trusted tree has none (bootstrap and older trees)."""
    p = os.path.join(here, PACKAGES)
    return json.load(open(p)) if os.path.lexists(p) else None


def package_lines(rep):
    pk = rep.get("packages") or {}
    out = [f"PACKAGE CHECK: {len(pk.get('present', []))} package folder(s) present, "
           f"{len(pk.get('failures', []))} problem(s)"]
    out += [f"PACKAGE FAIL: {x}" for x in (pk.get("failures") or [])[:50]]
    if len(pk.get("failures") or []) > 50:
        out.append(f"PACKAGE FAIL: … {len(pk['failures']) - 50} more")
    return out + register_gaps(rep)


def register_gaps(rep):
    """Package files at a place that the register does not record (in_packages: copy, unregistered). Open until the register is
    reconciled, so always printed."""
    return [f"REGISTER GAP (open): not recorded in the register: {x}" for x in rep.get("unregistered") or []]


def compare(base, rep, req_hash):
    """Return (regressions, notes). Pure, exercised by the self-test."""
    reg, notes = [], []
    if req_hash != base["sha256"][INPUTS[0]]:
        reg.append(f"required set hash {req_hash[:12]}… differs from the baseline's {base['sha256'][INPUTS[0]][:12]}…")
    before, now = base["failing"], state_map(rep)
    newly = sorted(i for i in now if i not in before)
    if newly:
        reg.append(f"{len(newly)} requirement(s) satisfied at baseline now fail, e.g. " +
                   "; ".join(f"{i} [{now[i]['class']}]" for i in newly[:5]))
    worse, churn, better = [], [], []
    for i, s in now.items():
        b = before.get(i)
        if not b:
            continue
        tb, tn = TIER[b["class"]], TIER[s["class"]]
        if tn < tb:
            worse.append(f"{i} {b['class']}→{s['class']}")
        elif tn == tb and (s["class"] != b["class"] or s["evidence"] != b["evidence"]):
            churn.append(f"{i} {b['class']}→{s['class']} evidence {'changed' if s['evidence'] != b['evidence'] else 'same'}")
        elif tn > tb:
            better.append(f"{i} {b['class']}→{s['class']}")
    if worse:
        reg.append(f"{len(worse)} failing requirement(s) moved to a worse tier, e.g. " + "; ".join(worse[:5]))
    if churn:
        reg.append(f"{len(churn)} failing requirement(s) changed within their tier, e.g. " + "; ".join(churn[:5]))
    if better:
        notes.append(f"{len(better)} failing requirement(s) moved forward (still failing), e.g. " + "; ".join(better[:5]))
    resolved = [i for i in before if i not in now]
    if resolved:
        notes.append(f"{len(resolved)} requirement(s) now satisfied")
    total = sum(rep["by_class"].values())
    if total > base["total"]:
        reg.append(f"total defects rose from {base['total']} to {total}")
    return reg, notes


MAX_GOVERNING_BYTES = 64 * 2**20


def _read_small(q):
    """Bytes of a regular file of at most MAX_GOVERNING_BYTES; ValueError otherwise (reported, never fatal)."""
    parts, n = [], 0
    with open(q, "rb") as fh:                   # chunked: never reserves the whole bound up front
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            n += len(chunk)
            if n > MAX_GOVERNING_BYTES:
                raise ValueError(f"larger than {MAX_GOVERNING_BYTES} bytes")
            parts.append(chunk)
    return b"".join(parts)


def entry_sha256(old, new):
    """The hash a re-point ruling names: SHA-256 of the UTF-8 JSON array [old, new] (ensure_ascii off, no spaces)."""
    return hashlib.sha256(json.dumps([old, new], ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def read_breaks(path):
    """A break list read as data, never executed: {"V": [(name, old, new), ...], "S": [...]}. Allowed: an optional
    leading docstring and assignments V = [...], S = [...], V += [...], S += [...] of list literals whose entries are
    three strings. Anything else (an import, a call, any other name) is ValueError, and so are duplicate names."""
    raw = _read_small(path)
    tree = ast.parse(raw.decode("utf-8"), filename=BREAKS)
    out = {"V": [], "S": []}
    for i, node in enumerate(tree.body):
        if i == 0 and isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) \
                and isinstance(node.value.value, str):
            continue
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) \
                and node.targets[0].id in out:
            key, value, reset = node.targets[0].id, node.value, True
        elif isinstance(node, ast.AugAssign) and isinstance(node.op, ast.Add) and isinstance(node.target, ast.Name) \
                and node.target.id in out:
            key, value, reset = node.target.id, node.value, False
        else:
            raise ValueError(f"line {getattr(node, 'lineno', '?')}: only a docstring and V/S list assignments are allowed")
        if not isinstance(value, ast.List):
            raise ValueError(f"line {node.lineno}: {key} must be assigned a list literal")
        items = ast.literal_eval(value)
        if not all(isinstance(e, (list, tuple)) and len(e) == 3 and all(isinstance(x, str) for x in e) for e in items):
            raise ValueError(f"line {node.lineno}: every {key} entry must be three strings (name, old text, new text)")
        for e in items:                  # PR-10 qualification K36: text must be encodable (no lone surrogates)
            for x in e:
                x.encode("utf-8")
        out[key] = ([] if reset else out[key]) + [tuple(e) for e in items]
    for key, entries in out.items():
        names = [e[0] for e in entries]
        if len(set(names)) != len(names):
            raise ValueError(f"duplicate {key} break names")
    return out


def break_guard(repo, rulings):
    """HG-2026-12-24-G2. Returns (problems, notes). No break list on the trusted tree: nothing to protect yet."""
    tp, cp = os.path.join(TRUSTED_ROOT, BREAKS), os.path.join(repo, BREAKS)
    if fsha(tp) is None:
        return [], [f"no break list on the trusted tree ({BREAKS}); nothing to protect yet"]
    if fsha(cp) is None:
        return [f"{BREAKS} is missing or not a regular file, but the trusted tree has a break list"], []
    # Any exception from reading candidate input is a reported FAIL, never a crash of the trusted job (PR-10
    # qualification F1: a deeply nested or overlong list makes ast.parse raise RecursionError or MemoryError).
    try:
        base = read_breaks(tp)
    except Exception as e:
        return [f"the trusted break list cannot be read as data: {type(e).__name__}: {str(e)[:200]}"], []
    try:
        cand = read_breaks(cp)
    except Exception as e:
        return [f"{BREAKS} is not plain data: {type(e).__name__}: {str(e)[:200]}"], []
    allowed = set()
    for rid, r in sorted((rulings or {}).items()):
        for x in (r.get("break_repoints") or []) if isinstance(r, dict) else []:
            if isinstance(x, dict):
                allowed.add((x.get("list"), x.get("name"), x.get("entry_sha256")))
    problems, notes = [], []
    for key, target in BREAK_TARGETS.items():
        tf = os.path.join(repo, target)
        try:
            body = _read_small(tf).decode("utf-8", "replace") if fsha(tf) else ""
        except Exception as e:           # PR-10 qualification F2: an oversized or unreadable target is a FAIL
            problems.append(f"{target} cannot be read to judge its breaks: {type(e).__name__}: {str(e)[:200]}")
            continue
        have = {n: (o, w) for n, o, w in cand[key]}
        for n, o, w in base[key]:
            if n not in have:
                problems.append(f"{key} '{n}': dropped from the break list")
            elif have[n] != (o, w):
                h = entry_sha256(*have[n])
                if body.count(o) == 1:
                    problems.append(f"{key} '{n}': content changed although its trusted text still matches {target}")
                elif (key, n, h) not in allowed:
                    problems.append(f"{key} '{n}': re-pointed without a Human Gate ruling (break_repoints entry with "
                                    f"list {key}, name {n!r}, entry_sha256 {h})")
                else:
                    notes.append(f"{key} '{n}': re-pointed under a Human Gate ruling (entry_sha256 {h[:12]}…)")
        added = len(set(have) - {n for n, _, _ in base[key]})
        notes.append(f"{key}: {len(base[key])} trusted breaks, {len(cand[key])} in the candidate ({added} added)")
    return problems, notes


def describe_ruling_pr(repo, gov):
    """List every governing change without executing candidate code. Each JSON file is recognised by its NAME, never
    by its content (a baseline also holds a 'required' count); anything malformed is reported, never fatal."""
    lines = []
    for g in gov:
        try:
            lines.extend(_describe_one(repo, g))
        except Exception as e:           # PR-10 qualification F8: report, never crash, on any candidate input
            lines.append(f"CHANGED {g}: could not be itemised ({type(e).__name__}: {str(e)[:160]})")
    return lines


def _describe_one(repo, g):
    lines = []
    a, b = os.path.join(TRUSTED_ROOT, g), os.path.join(repo, g)
    lines.append(f"CHANGED {g}: {(fsha(a) or 'absent')[:12]} → {(fsha(b) or 'absent')[:12]}")
    name = g.rsplit("/", 1)[-1]
    if g == SUMS and fsha(b) is not None:
        rd = lambda q: set(_read_small(q).decode("utf-8", "replace").splitlines()) if fsha(q) else set()
        o, n = rd(a), rd(b)
        for l in sorted(n - o):
            lines.append(f"  sums line added: {l[:200]}")
        for l in sorted(o - n):
            lines.append(f"  sums line removed: {l[:200]}")
        return lines
    if not name.endswith(".json") or fsha(b) is None:      # candidate copy must be a regular file (no links)
        return lines
    try:
        old = json.loads(_read_small(a)) if fsha(a) else None
        _read_small(b)                                          # bounded and regular, before it is read again strictly
        new = G.strict_json(b)
    except (ValueError, OSError) as e:
        lines.append(f"  unreadable JSON: {e}"); return lines
    try:
        if name == INPUTS[0]:
            ids = lambda d: {r["identity"] for r in (d.get("required") if isinstance(d, dict) else d) or []}
            o, n = ids(old or {}), ids(new)
            lines.append(f"  required set: +{len(n - o)} −{len(o - n)} (e.g. +{sorted(n - o)[:3]} −{sorted(o - n)[:3]})")
        elif name == PACKAGES:                             # PR-12 qualification X4: itemised, not opaque
            def pk(d):
                return {p["name"]: p for p in ((d or {}).get("packages") or [])}
            o, n = pk(old), pk(new)
            mem = lambda p: {m["path"]: (m["sha256"], m.get("executable")) for m in p.get("members") or []}
            lines.append(f"  package index: {len(o)} → {len(n)} packages, "
                         f"{sum(len(p.get('members') or []) for p in o.values())} → "
                         f"{sum(len(p.get('members') or []) for p in n.values())} members; "
                         f"central_commit {(old or {}).get('central_commit')} → {new.get('central_commit')}")
            for k in sorted(set(n) - set(o))[:100]:
                lines.append(f"  package added: {k} ({len(n[k].get('members') or [])} members) from "
                             f"{str(n[k].get('location'))[-120:]}")
            for k in sorted(set(o) - set(n))[:100]:
                lines.append(f"  package removed: {k}")
            for k in sorted(set(o) & set(n)):
                a_, b_ = mem(o[k]), mem(n[k])
                if a_ != b_ or o[k].get("location") != n[k].get("location") or o[k].get("zip_sha256") != n[k].get("zip_sha256"):
                    lines.append(f"  package changed: {k}: members +{len(set(b_) - set(a_))} −{len(set(a_) - set(b_))} "
                                 f"~{len([x for x in set(a_) & set(b_) if a_[x] != b_[x]])}"
                                 f"{'; location changed' if o[k].get('location') != n[k].get('location') else ''}"
                                 f"{'; zip changed' if o[k].get('zip_sha256') != n[k].get('zip_sha256') else ''}")
        elif name == FIRE:                                 # HG-2026-12-25-F1: itemised like the package index
            o, n = ((old or {}).get("packages") or {}), (new.get("packages") or {})
            lines.append(f"  FIRE record: {len(o)} → {len(n)} package entries")
            for k in sorted(set(n) - set(o))[:100]:
                e = n[k]
                desc = (f"not_runnable ({str((e.get('not_runnable') or {}).get('ruling'))})" if isinstance(e, dict) and
                        "not_runnable" in e else f"{len((e or {}).get('runs') or [])} run(s)")
                lines.append(f"  FIRE entry added: {k}: {desc}")
            for k in sorted(set(o) - set(n))[:100]:
                lines.append(f"  FIRE entry removed: {k}")
            for k in sorted(set(o) & set(n)):
                if o[k] != n[k]:
                    lines.append(f"  FIRE entry changed: {k}")
        elif name == "GATE_BASELINE.json":
            lines.append(f"  baseline total {(old or {}).get('total')} → {new.get('total')}")
        elif name == "RULINGS.json":
            old = old or {}
            for k in sorted(set(old) | set(new)):
                if old.get(k) != new.get(k):
                    lines.append(f"  ruling {k}: {'added' if k not in old else 'removed' if k not in new else 'changed'}"
                                 f" → {json.dumps(new.get(k))[:400]}")
                    if isinstance(new.get(k), dict) and "transition" in new[k]:
                        lines.append(f"    transition approval: {approval_problem(k, new[k]) or 'complete'}")
                        if not approval_problem(k, new[k]):
                            v = new[k]["transition"]
                            lines.append(f"    approves ruling {v['ruling_id']} ({v['ruling_sha256']})")
                            lines += [f"    unit {i}: {u['from']} → {u['to']}" for i, u in sorted(v["units"].items())]
                            lines += [f"    file {q}: {f['from']} → {f['to']}{' executable' if f['executable'] else ''}"
                                      for q, f in sorted(v["files"].items())]
                    forms = [{(i, q, x) for i, v in ((d.get(k) or {}).get("keep_exact") or {}).items() for q, f in v.items() for x in f} for d in (old, new)]
                    lines += [f"    kept file {q} of {i}: form no longer accepted: {x}" for i, q, x in sorted(forms[0] - forms[1])]
                    lines += [f"    kept file {q} of {i}: form accepted: {x}" for i, q, x in sorted(forms[1] - forms[0])]
                    kept = [{(i, q) for i, v in ((d.get(k) or {}).get("keep_paths") or {}).items() for q in v} for d in (old, new)]
                    lines += [f"    PROTECTION REMOVED: {q} of {i} is no longer kept" for i, q in sorted(kept[0] - kept[1])]
                    lines += [f"    PROTECTION REMOVED: {q} of {i} is kept in any form" for i, q in
                              sorted({f[:2] for f in forms[0]} - {f[:2] for f in forms[1]} - (kept[0] - kept[1]))]
                    for ident, path in sorted(((new.get(k) or {}).get("placements") or {}).items()):
                        lines.append(f"    placement {ident}: judged at {path}")
        elif name == "EXCLUSIONS.json":
            o = {json.dumps(x, sort_keys=True) for x in (old or [])}
            nn = {json.dumps(x, sort_keys=True) for x in new}
            for x in sorted(nn - o):
                lines.append(f"  exclusion added: {x[:400]}")
            for x in sorted(o - nn):
                lines.append(f"  exclusion removed: {x[:400]}")
        else:
            lines.append("  (content not itemised)")
    except (AttributeError, KeyError, TypeError) as e:
        lines.append(f"  malformed {name}: {type(e).__name__}: {e}")
    return lines


def main(argv=None):
    try:                                 # PR-10 qualification F7: a path with undecodable bytes must not crash output
        sys.stdout.reconfigure(errors="backslashreplace")
    except (AttributeError, ValueError):
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=TRUSTED_ROOT)
    ap.add_argument("--changed")
    ap.add_argument("--write-baseline", action="store_true")
    a = ap.parse_args(argv)
    changed = [l.strip() for l in open(a.changed) if l.strip()] if a.changed else None
    mode, gov, missing = mode_of(a.repo, changed)
    print(f"MODE: {mode} (governing inputs and gate code from {TRUSTED_ROOT}; changed set derived from the trees)")
    if missing:
        print(f"NOTE: the supplied changed-file list omits {len(missing)} changed file(s), e.g. {missing[:3]} — ignored; "
              "the derived set decides")
    if mode == "MIXED":
        for l in describe_ruling_pr(a.repo, gov):
            print(l)
        try:
            aid, problems, notes = transition(a.repo)
        except Exception as e:           # the trusted job reports, it never crashes; an error is never a pass
            aid, problems, notes = None, [f"could not be judged: {type(e).__name__}: {str(e)[:200]}"], []
        if aid is not None and not problems:
            for n in notes:
                print("TRANSITION:", n)
            print(f"RATCHET: PASS — TRANSITION {aid}: exactly the change approved on main; no requirement regressed or churned. "
                  "Not migration progress; approval is the Human Gate's merge.")
            return 0
        for q in problems:
            print("NOT A TRANSITION:", q)
        print("RATCHET: FAIL — governing inputs changed together with other files. Put rulings / exclusions / "
              "required-set / gate changes in their own PR for the Human Gate.")
        return 1
    if mode == "RULING":
        for l in describe_ruling_pr(a.repo, gov):
            print(l)
        try:
            problems, notes = judge_ruling(a.repo, gov)
        except Exception as e:           # the trusted job reports, it never crashes; an error is never a pass
            problems, notes = [f"the effect of this ruling PR could not be judged: {type(e).__name__}: {str(e)[:200]}"], []
        for n in notes:
            print("RULING EFFECT:", n)
        if problems:
            for q in problems:
                print("REGRESSION:", q)
            print("RATCHET: FAIL — a ruling PR must not make a requirement fail, worsen or change its evidence. A ruling that "
                  "corrects a satisfied unit goes with its correction as a TRANSITION.")
            return 1
        print("RATCHET: RULING PR — no requirement regressed or churned. Every governing change is listed above. Authority: the "
              "Human Gate's merge. Not cryptographically authenticated.")
        return 0
    if mode == "NORMAL":
        try:
            trusted_rulings = G.strict_json(os.path.join(HERE, INPUTS[2]))
        except (OSError, ValueError) as e:
            print(f"GATE COULD NOT RUN: trusted rulings unreadable: {e}"); return 2
        try:
            problems, notes = break_guard(a.repo, trusted_rulings)
        except Exception as e:           # last line of defence: the trusted job reports, it never crashes
            problems, notes = [f"break-list guard error: {type(e).__name__}: {str(e)[:200]}"], []
        for n in notes:
            print("BREAK LIST:", n)
        if problems:
            for p in problems:
                print("BREAK LIST FAIL:", p)
            print("RATCHET: FAIL — the break list was cut or weakened (Human Gate ruling HG-2026-12-24-G2)")
            return 1
    try:
        load = lambda n: G.strict_json(os.path.join(HERE, n))
        rep = G.gate(load(INPUTS[0]), load(INPUTS[1]), load(INPUTS[2]), a.repo, load_packages(HERE))
    except Exception as e:
        print(f"GATE COULD NOT RUN: {type(e).__name__}: {e}"); return 2
    hashes = {n: fsha(os.path.join(HERE, n)) for n in INPUTS[:3]}   # the recorded baseline keeps its three hashes
    total = sum(rep["by_class"].values())
    bpath = os.path.join(HERE, "GATE_BASELINE.json")
    if a.write_baseline:
        if mode != "SELF":
            print("refusing to write a baseline from a candidate tree"); return 2
        if (rep.get("packages") or {}).get("failures"):
            print("refusing to write a baseline while a package folder is not complete and exact"); return 2
        fd, tmp = tempfile.mkstemp(dir=HERE, prefix=".baseline.")       # rev 8: never leave a half-written baseline
        with os.fdopen(fd, "w") as fh:
            json.dump({"total": total, "by_class": rep["by_class"], "required": rep["required"], "sha256": hashes,
                       "failing": state_map(rep)}, fh, indent=0, sort_keys=True)
        os.replace(tmp, bpath)
        print(f"baseline written: {total} defects over {rep['required']} required units"); return 0
    if mode == "NORMAL":
        # rev 8: a PR is judged against CURRENT main (the trusted tree, evaluated now with the same gate and inputs),
        # not against the PR-01 snapshot — otherwise a later PR could undo progress an earlier merged PR made.
        try:
            brep = G.gate(load(INPUTS[0]), load(INPUTS[1]), load(INPUTS[2]), TRUSTED_ROOT, load_packages(HERE))
        except Exception as e:
            print(f"GATE COULD NOT RUN ON THE TRUSTED TREE: {type(e).__name__}: {e}"); return 2
        base = {"total": sum(brep["by_class"].values()), "by_class": brep["by_class"], "sha256": hashes,
                "failing": state_map(brep)}
        label = "current main"
    else:
        base = json.load(open(bpath))
        label = "recorded baseline"
    print(f"MIGRATION GATE: {rep['result']} — {total} defects over {rep['required']} required units "
          f"({label} {base['total']})")
    for c in G.CLASSES:
        b, n = base["by_class"].get(c, 0), rep["by_class"].get(c, 0)
        if b or n:
            print(f"  {c:80} {b:5} -> {n:5}")
    if os.environ.get("GATE_REPORT"):
        json.dump(rep, open(os.environ["GATE_REPORT"], "w"), indent=1)
    reg, notes = compare(base, rep, hashes[INPUTS[0]])
    if mode == "NORMAL":
        gone = removed_flat_copies(load(INPUTS[0]), G.ROOTS, repo=a.repo)
        for prob in fire_gaps(HERE, TRUSTED_ROOT, a.repo):
            reg.append(f"FIRE record (HG-2026-12-25-F1): {prob}")
        if gone:
            reg.append(f"{len(gone)} flat placement(s) on current main removed, e.g. {gone[:3]} "
                       "(a package copy never replaces a flat copy)")
    for n in notes:
        print("NOTE:", n)
    for l in package_lines(rep):
        print(l)
    if (rep.get("packages") or {}).get("failures"):
        print("RATCHET: FAIL — a package folder is not complete and exact (Human Gate ruling HG-2026-12-25-P1)")
        return 1
    if reg:
        for r in reg:
            print("REGRESSION:", r)
        print("RATCHET: FAIL"); return 1
    if mode == "NORMAL" and base["total"] > 0 and total >= base["total"]:
        # Human Gate requirement (PR-01): every later PR has to lower the count — unless it is MAINTENANCE
        # (Human Gate ruling D1, 2026-12-22): it changes no file where a required unit is placed and the full gate
        # result is identical to current main. Its approval is the Human Gate's merge.
        rows = G.validate_required(load(INPUTS[0]))
        moved = G.placements_of(rows, load(INPUTS[2]))          # a ruled path is a place of migration content too
        rows = rows + [{**r, "path": moved[r["identity"]]} for r in rows if r["identity"] in moved]
        ok, why = maintenance(changed_files(a.repo), rows, base["failing"], state_map(rep), G.ROOTS)
        if ok:
            print(f"RATCHET: PASS — MAINTENANCE: {why}. Not migration progress; approval is the Human Gate's merge "
                  "(ruling D1).")
            return 0
        print(f"NOTE: not maintenance: {why}")
        print(f"RATCHET: FAIL — no migration progress: {total} defects, current main {base['total']}. "
              "Every migration PR must lower the count.")
        return 1
    print(f"RATCHET: PASS — {'lowered by ' + str(base['total'] - total) if total < base['total'] else 'no change'}; "
          "no requirement regressed or churned")
    return 0


if __name__ == "__main__":
    sys.exit(main())
