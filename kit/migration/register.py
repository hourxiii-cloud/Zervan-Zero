"""Central -> Zero required-unit register (Seat C, rev 3, 2026-12-21; Seat B B-R2-09..14 built in).

Unit: every Python function/class/method (any depth), every shell script / Makefile, and every other file (artifact),
found in any commit on any ref of Central (PR refs included) or inside any ZIP at ANY depth (B-R2-11: no depth limit;
each archive is opened once per content hash, so cycles and repeats terminate; every archive is accounted for).
Excluded by rule, listed in the output: compiled bytecode (*.pyc, __pycache__/) and the ZIP containers themselves
(their members are units).

Hash (B-R2-14): exact bytes, no normalization. Code: migration_gate.enumerate_defs (shared with the gate).
Identity: canonical path (documented wrapper stripping, B-R2-10: every original->canonical mapping is written out and
every canonical path reached from more than one original path is reported) + qualified name.
Authoritative version (B-R2-09): by commit ANCESTRY, not timestamps. A version is superseded when every commit that
introduced it has another version introduced after it (descendant). One undominated version = authoritative. More
than one (diverged branches, or two packaged copies introduced by the same commit) = AMBIGUOUS: listed for a
Human Gate ruling; the register then records every undominated version as candidates and the gate accepts none of them
until ruled (kind 'ambiguous' -> body_sha256 = '' never matches).
Executable (B-R4-01): a script/artifact whose authoritative version is mode 100755 in every Central tree location must
stay executable in Zero (ZIP members carry no git mode and are not marked).
Owner (B-R2-13): pipeline stage from the fired Central wire map (CENTRAL_FILES.csv, path -> stage), majority over the
identity's locations at Central HEAD, ties to the lowest stage name; identities seen only in history get
'history-only'. Output is deterministic (no set or hash order reaches it).

Usage: python3 -I -B register.py CENTRAL_REPO CENTRAL_FILES_CSV OUT_DIR
"""
import warnings, collections, csv, hashlib, importlib.util, io, json, os, re, subprocess, sys, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("migration_gate", os.path.join(HERE, "migration_gate.py"))
G = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(G)
sha, is_code = G.sha, G.is_code
warnings.filterwarnings("ignore", category=SyntaxWarning)   # Central sources with legacy escapes still parse

SNAP = re.compile(r"^(?:.*/)?(?:branch_snapshots/[^/]+|uncommitted_[^/]+|source|payload|repo|worktree|"
                  r"[A-Za-z0-9_.-]+-main|Zervan_v\d+_\d+_One_Push[^/]*|implementation)/")


def canonical(f):
    """Strip snapshot/package wrappers (each listed in SNAP, nothing generic) so copies of one module share a path."""
    f = f.replace("\\", "/")
    while f.startswith("./"):                      # rev 8: only a literal "./" prefix; ".github/", ".gitignore" stay
        f = f[2:]
    prev = None
    while prev != f:
        prev = f
        f = SNAP.sub("", f, count=1)
    return f


def excluded_by_rule(name):
    return name.endswith(".pyc") or "/__pycache__/" in "/" + name


def git(repo, *a, text=True):
    return subprocess.run(["git", *a], cwd=repo, capture_output=True, text=text, check=True).stdout


class Archives:
    """Opens each distinct archive once (by SHA-256); yields (member_chain, name, bytes) for non-archive members."""
    def __init__(self):
        self.memo, self.report = {}, {}

    def expand(self, data, label):
        h = sha(data)
        if h in self.memo:
            self.report[h]["seen_as"].add(label)
            return self.memo[h]
        self.report[h] = {"seen_as": {label}, "status": "opening", "members": 0}
        self.memo[h] = []                       # placeholder: a self-containing archive terminates here
        out = []
        try:
            z = zipfile.ZipFile(io.BytesIO(data))
            infos = [i for i in z.infolist() if not i.is_dir()]
        except Exception as e:
            self.report[h]["status"] = f"UNREADABLE: {type(e).__name__}"
            return out
        for info in infos:
            try:
                b = z.read(info)
            except Exception as e:
                out.append((info.filename, None, f"UNREADABLE MEMBER: {type(e).__name__}"))
                continue
            if info.filename.lower().endswith(".zip"):
                for chain, name, mb in self.expand(b, label + "!" + info.filename):
                    out.append((info.filename + "!" + chain, name, mb))
            else:
                out.append((info.filename, info.filename, b))
        self.report[h].update(status="opened", members=len(out))
        self.memo[h] = out
        return out


def main(central, files_csv, out_dir):
    commits = git(central, "rev-list", "--all", "--topo-order").split()
    pos = {c: i for i, c in enumerate(commits)}
    parents = {}
    for line in git(central, "rev-list", "--all", "--parents").splitlines():
        c, *ps = line.split()
        parents[c] = ps
    # descendant bitmask per commit (bit i = commits[i]); topo-order lists children before parents
    desc = {c: 0 for c in commits}
    for c in commits:                            # children first: push own+desc bits to each parent
        for p in parents.get(c, []):
            desc[p] |= desc[c] | (1 << pos[c])

    if git(central, "rev-parse", "--is-shallow-repository").strip() != "false":
        raise SystemExit("refusing a shallow clone: the register needs every commit (clone with --mirror)")
    blob_commits = collections.defaultdict(set)  # (path, oid, git mode) -> commits: mode kept per occurrence (rev 8)
    for c in commits:
        for line in git(central, "ls-tree", "-r", c).splitlines():
            meta, path = line.split("\t", 1)
            m = meta.split()
            if m[1] == "blob":
                blob_commits[(path, m[2], m[0])].add(c)

    stage_of = {}
    for row in csv.DictReader(open(files_csv)):
        stage_of[row["path"]] = row["stage"]

    arch = Archives()
    occ = collections.defaultdict(lambda: collections.defaultdict(set))   # identity -> body -> commits
    meta = {}                                     # identity -> kind/path/qualname
    vlocs = collections.defaultdict(lambda: collections.defaultdict(set))   # identity -> body -> locations
    head_locs = collections.defaultdict(set)      # identity -> locations present at HEAD
    head_vers = collections.defaultdict(set)      # identity -> versions present at HEAD
    path_map = collections.defaultdict(set)       # canonical -> original paths
    excluded, unreadable = collections.Counter(), []
    head = git(central, "rev-parse", "HEAD").strip()
    blob_cache = {}

    vexec = collections.defaultdict(lambda: collections.defaultdict(list))   # identity -> body -> [tree file is 100755]

    def add(ident, kind, cpath, qual, body, cs, loc, mode=None):
        if mode is not None:
            vexec[ident][body].append(mode == "100755")
        occ[ident][body] |= cs
        meta.setdefault(ident, {"kind": kind, "path": cpath, "qualname": qual})
        vlocs[ident][body].add(loc)
        if head in cs:
            head_locs[ident].add(loc)
            head_vers[ident].add(body)

    unparsed = []                                 # rev 8: decided after all versions are known
    parsed_paths = set()
    for (path, oid, gmode), cs in sorted(blob_commits.items()):
        if oid not in blob_cache:
            blob_cache[oid] = git(central, "cat-file", "blob", oid, text=False)
        data = blob_cache[oid]
        if path.lower().endswith(".zip"):
            members = [(path + "!" + chain, name, b) for chain, name, b in arch.expand(data, path)]
        else:
            members = [(path, path, data)]
        tree_mode = None if path.lower().endswith(".zip") else gmode
        for loc, name, b in members:
            if not isinstance(b, (bytes, bytearray)):
                unreadable.append({"location": loc, "status": b}); continue
            if name is None:
                continue
            if excluded_by_rule(name):
                excluded["compiled bytecode (*.pyc, __pycache__/)"] += 1; continue
            cpath = canonical(name)
            path_map[cpath].add(name.replace("\\", "/"))
            if is_code(name) and name.endswith(".py"):
                try:
                    defs = G.enumerate_defs(b)
                except (SyntaxError, ValueError):
                    unparsed.append((cpath, sha(b), cs, loc))
                    continue
                parsed_paths.add(cpath)
                for q, u in defs.items():
                    kind = "module" if q == "<module>" else "class" if isinstance(u[2], G.ast.ClassDef) else "def"
                    add(f"{cpath}::{q}", kind, cpath, q, u[0], cs, loc)
            elif is_code(name):
                add(f"{cpath}::<script>", "script", cpath, "<script>", sha(b), cs, loc, tree_mode)
            else:
                low = name.lower()
                kind = "schema" if "schema" in low else "contract" if "contract" in low else "artifact"
                add(f"{cpath}::<artifact>", kind, cpath, "<artifact>", sha(b), cs, loc, tree_mode)

    superseded_unparsed = []
    for cpath, body, cs, loc in unparsed:
        if cpath in parsed_paths:   # a parseable version exists: its units are required; the broken one is reported
            superseded_unparsed.append({"path": cpath, "body_sha256": body, "location": loc})
        else:                       # no parseable version anywhere: the file itself is the requirement
            add(f"{cpath}::<unparsed module>", "artifact", cpath, "<artifact>", body, cs, loc)
    superseded_unparsed.sort(key=lambda r: (r["path"], r["body_sha256"], r["location"]))

    required, ambiguous = [], []
    for ident in sorted(occ):
        vers = occ[ident]
        # B-R2-09: a version's INTRODUCTIONS are the commits carrying it whose parents do not. A version is
        # superseded when every one of its introductions has another version introduced among its descendants.
        # Undominated versions are the authoritative candidates; more than one = AMBIGUOUS (fail-closed).
        intro = {}
        for b, cs in vers.items():
            mask = 0
            for c in cs:
                if not any(p in cs for p in parents.get(c, [])):
                    mask |= 1 << pos[c]
            intro[b] = mask
        at_front = []
        for b in vers:
            others = 0
            for o, m_ in intro.items():
                if o != b:
                    others |= m_
            bits = [i for i in range(len(commits)) if intro[b] >> i & 1]
            if not all(desc[commits[i]] & others for i in bits):
                at_front.append(b)
        at_front.sort()
        allc = set().union(*vers.values())
        umask = 0
        for c in allc:
            umask |= 1 << pos[c]
        frontier = {c for c in allc if not (desc[c] & umask)}
        m = meta[ident]
        stages = collections.Counter()
        for loc in head_locs[ident]:
            key = loc.replace(".zip!", ".zip.d/").replace("!", "/")
            stages[stage_of.get(key, "99 Unplaced")] += 1
        # deterministic: most locations wins; a tie goes to the lowest stage name (never set/hash order)
        owner = sorted(stages.items(), key=lambda kv: (-kv[1], kv[0]))[0][0] if stages else "history-only"
        rec = {"identity": ident, "path": m["path"], "qualname": m["qualname"], "kind": m["kind"], "owner": owner,
               "artifact": m["qualname"] == "<artifact>", "versions": len(vers),
               "central_location": sorted(vlocs[ident][at_front[0]] if len(at_front) == 1 else vlocs[ident][at_front[0]])[0]}
        if len(at_front) == 1:
            rec["body_sha256"] = at_front[0]
            ex = vexec[ident].get(at_front[0], [])
            rec["executable"] = bool(ex) and all(ex)      # B-R4-01: every tree copy of the authoritative version is 100755
            rec["superseded_sha256"] = sorted(set(vers) - {at_front[0]})
        else:
            rec.update(body_sha256="", superseded_sha256=[], ambiguous_candidates=at_front,
                       detail="more than one undominated version in Central history: Human Gate version ruling required")
            ambiguous.append({"identity": ident, "candidates": {b: {"frontier_commits": sorted(vers[b] & frontier, key=pos.get),
                                                                    "at_central_head": b in head_vers[ident],
                                                                    "locations": sorted(vlocs[ident][b])[:6]}
                                                                for b in at_front},
                              "versions_at_central_head": len(head_vers[ident])})
        required.append(rec)

    collisions = {c: sorted(o) for c, o in path_map.items() if len({canonical(x) for x in o}) == 1 and len(o) > 1}
    os.makedirs(out_dir, exist_ok=True)
    summary = {
        "central_head": head, "commits": len(commits), "path_blob_pairs": len(blob_commits),
        "archives_distinct": len(arch.report),
        "archives_unreadable": sum(1 for v in arch.report.values() if v["status"].startswith("UNREADABLE")),
        "members_unreadable": len(unreadable), "excluded_by_rule": dict(excluded),
        "required": len(required),
        "by_kind": dict(collections.Counter(r["kind"] for r in required)),
        "ambiguous": len(ambiguous),
        "superseded_unparsed_versions": len(superseded_unparsed),
        "canonical_paths_from_multiple_originals": len(collisions),
        "by_owner": dict(collections.Counter(r["owner"] for r in required)),
    }
    reg = {"source": f"Zervan-Central {head}, all {len(commits)} commits on all refs (incl. PR refs), every ZIP at "
                     "any depth; every function/class/method (any depth), script and artifact",
           "hash": "body_sha256 = SHA-256 of exact bytes (definition from first decorator line; artifacts: whole file)",
           "version_rule": "commit ancestry (introductions); ambiguous identities have body_sha256 '' until ruled",
           "generator": "kit/migration/register.py rev 8", "count": len(required), "summary": summary,
           "required": required}
    tmp_req = os.path.join(out_dir, ".REQUIRED_CENTRAL_488bbf9.json.tmp")     # rev 8: both written, then renamed
    tmp_report = os.path.join(out_dir, ".REGISTER_REPORT_488bbf9.json.tmp")
    with open(tmp_req, "w") as fh:    # one record per line: reviewable diffs
        head_part = json.dumps({k: v for k, v in reg.items() if k != "required"}, sort_keys=True)
        fh.write(head_part[:-1] + ', "required": [\n')
        fh.write(",\n".join(json.dumps(r, sort_keys=True, separators=(",", ":")) for r in required))
        fh.write("\n]}\n")
    json.dump({"summary": summary, "ambiguous": ambiguous, "unreadable": unreadable,
               "archives": {h: {**v, "seen_as": sorted(v["seen_as"])} for h, v in arch.report.items()},
               "path_map_multi_origin": collisions, "superseded_unparsed_versions": superseded_unparsed},
              open(tmp_report, "w"), indent=1, sort_keys=True)
    os.replace(tmp_report, os.path.join(out_dir, "REGISTER_REPORT_488bbf9.json"))
    os.replace(tmp_req, os.path.join(out_dir, "REQUIRED_CENTRAL_488bbf9.json"))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:4])
