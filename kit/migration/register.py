"""Central -> Zero function register (Seat C, 2026-12-21).

Unit: one Python function, class or method (qualified name), or one shell script / Makefile, found anywhere in
Central's history (all commits on all refs, including PR refs) or inside any ZIP (nested ZIPs opened), and the
same for Zero main. Two hashes per unit, both full SHA-256 and kept in separate columns (never compared to each
other): body_sha256 = exact source text of the unit; ast_sha256 = normalized AST (ast.dump, no positions).

Usage: python3 -I -B register.py CENTRAL_REPO ZERO_REPO PAIRS_TSV OUT_DIR
"""
import re, ast, csv, hashlib, io, json, os, subprocess, sys, zipfile, collections

CENTRAL, ZERO, PAIRS, OUT = sys.argv[1:5]
CODE_EXT = (".py", ".sh")


def sha(b):
    return hashlib.sha256(b).hexdigest()


def is_code(name):
    base = name.rsplit("/", 1)[-1]
    return name.endswith(CODE_EXT) or base == "Makefile"


def units_from_source(data, name):
    """Yield (qualname, kind, start, end, body_sha256, ast_sha256, parse_ok); same enumeration as migration_gate.enumerate_defs."""
    if not name.endswith(".py"):
        yield ("<script>", "script", 1, data.count(b"\n") + 1, sha(data), None, True)
        return
    try:
        src = data.decode("utf-8")
        tree = ast.parse(src)
    except Exception:
        yield ("<unparsed module>", "module", 1, data.count(b"\n") + 1, sha(data), None, False)
        return
    lines = src.splitlines(); seen = {}; out = []

    def visit(node, prefix):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                q = prefix + ch.name
                seen[q] = seen.get(q, 0) + 1
                if seen[q] > 1:
                    q = f"{q}#{seen[q]}"
                first = min([ch.lineno] + [d.lineno for d in ch.decorator_list])
                out.append((q, "class" if isinstance(ch, ast.ClassDef) else "def", first, ch.end_lineno,
                            sha("\n".join(lines[first - 1:ch.end_lineno]).encode()),
                            sha(ast.dump(ch, include_attributes=False).encode()), True))
                visit(ch, q + ".")
            else:
                visit(ch, prefix)
    visit(tree, "")
    yield from out


def from_zip(data, container, depth=0):
    """Yield (location, member_name, bytes) for code members, recursing into nested ZIPs."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except Exception:
        yield (container, None, None)  # unreadable archive, recorded
        return
    for info in z.infolist():
        if info.is_dir():
            continue
        try:
            b = z.read(info)
        except Exception:
            yield (container + "!" + info.filename, None, None)
            continue
        loc = container + "!" + info.filename
        if info.filename.lower().endswith(".zip") and depth < 8:
            yield from from_zip(b, loc, depth + 1)
        elif is_code(info.filename):
            yield (loc, info.filename, b)


def blob(repo, oid):
    return subprocess.run(["git", "cat-file", "blob", oid], cwd=repo, capture_output=True, check=True).stdout


# ---------- Central: every (path, blob) across history, with the latest commit time it appears in
seen = {}
for line in open(PAIRS):
    c, t, path, oid = line.rstrip("\n").split("\t")
    t = int(t)
    k = (path, oid)
    if k not in seen or t > seen[k][0]:
        seen[k] = (t, c)

central = []      # rows
unreadable = []
for (path, oid), (t, commit) in sorted(seen.items()):
    data = blob(CENTRAL, oid)
    sources = [(path, path, data)] if is_code(path) else list(from_zip(data, path))
    for loc, member, b in sources:
        if b is None:
            unreadable.append({"location": loc, "blob": oid, "commit": commit})
            continue
        for u in units_from_source(b, member):
            central.append({"location": loc, "file": member, "qualname": u[0], "kind": u[1],
                            "lines": f"{u[2]}-{u[3]}", "body_sha256": u[4], "ast_sha256": u[5] or "",
                            "parses": u[6], "commit": commit, "commit_time": t, "blob": oid})

# ---------- Zero main (tracked files + ZIP members)
zero = []
files = subprocess.run(["git", "ls-files", "-s"], cwd=ZERO, capture_output=True, text=True, check=True).stdout
for line in files.splitlines():
    meta, path = line.split("\t", 1)
    oid = meta.split()[1]
    if not (is_code(path) or path.endswith(".zip")):
        continue
    data = blob(ZERO, oid)
    sources = [(path, path, data)] if is_code(path) else list(from_zip(data, path))
    for loc, member, b in sources:
        if b is None:
            continue
        for u in units_from_source(b, member):
            zero.append({"location": loc, "file": member, "qualname": u[0], "body_sha256": u[4],
                         "ast_sha256": u[5] or ""})

# ---------- latest version of each Central identity (location-independent: file tail + qualname)
# Package / snapshot wrappers that are not part of a module's identity (each one listed, nothing generic):
#   GitHub archive roots (<repo>-main/), branch snapshots, uncommitted worktrees, source/payload/repo/worktree,
#   one-push review candidates (Zervan_v47_*), "implementation/" install trees.
SNAP = re.compile(r"^(?:.*/)?(?:branch_snapshots/[^/]+|uncommitted_[^/]+|source|payload|repo|worktree|"
                  r"[A-Za-z0-9_.-]+-main|Zervan_v\d+_\d+_One_Push[^/]*|implementation)/")


def tail(f):
    """Canonical module path: strip snapshot/package wrappers so copies of one module share an identity."""
    f = f.replace("\\", "/").lstrip("./")
    prev = None
    while prev != f:
        prev = f
        f = SNAP.sub("", f, count=1)
    return f


def zero_match(ident_path, zpath):
    zpath = zpath.replace("\\", "/")
    return zpath == ident_path or zpath.endswith("/" + ident_path) or tail(zpath) == ident_path

latest = {}
for r in central:
    ident = (tail(r["file"]), r["qualname"])
    if ident not in latest or r["commit_time"] > latest[ident]["commit_time"]:
        latest[ident] = r
versions = collections.Counter((tail(r["file"]), r["qualname"]) for r in central)
distinct_versions = collections.defaultdict(set)
for r in central:
    distinct_versions[(tail(r["file"]), r["qualname"])].add(r["body_sha256"])

z_by_ident = collections.defaultdict(list)
z_by_body = collections.defaultdict(list)
z_by_name = collections.defaultdict(list)
for r in zero:
    z_by_ident[(tail(r["file"]), r["qualname"])].append(r)
    z_by_name[r["qualname"]].append(r)
    z_by_body[r["body_sha256"]].append(r)

rows = []
for ident, r in sorted(latest.items()):
    zs = z_by_ident.get(ident, []) or [z for z in z_by_name.get(ident[1], []) if zero_match(ident[0], tail(z["file"]))]
    if any(z["body_sha256"] == r["body_sha256"] for z in zs):
        st = "IN ZERO (identical)"
    elif zs:
        older = any(z["body_sha256"] in distinct_versions[ident] for z in zs)
        st = "IN ZERO (older Central version)" if older else "IN ZERO (different version)"
    elif z_by_body.get(r["body_sha256"]):
        st = "BODY ONLY IN UNRELATED MODULE"   # Seat B mutation 6: does not satisfy presence
    else:
        st = "MISSING FROM ZERO"
    f = r["file"].lower()
    rows.append({
        "identity": f"{ident[0]}::{ident[1]}", "kind": r["kind"],
        "code_or_test": "test" if ("test" in f.rsplit("/", 1)[-1] or "/tests/" in "/" + f) else "code",
        "central_location": r["location"], "lines": r["lines"],
        "in_zip": "!" in r["location"], "parses": r["parses"],
        "body_sha256": r["body_sha256"], "ast_sha256": r["ast_sha256"],
        "latest_commit": r["commit"], "central_versions": len(distinct_versions[ident]),
        "superseded_sha256": ";".join(sorted(distinct_versions[ident] - {r["body_sha256"]})),
        "zero_status": st,
        "zero_locations": ";".join(sorted({z["location"] for z in zs}))[:500],
    })

os.makedirs(OUT, exist_ok=True)
with open(os.path.join(OUT, "ZERVAN_CENTRAL_FUNCTION_REGISTER_2026-12-21.csv"), "w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
summary = {
    "central_head": subprocess.run(["git", "rev-parse", "HEAD"], cwd=CENTRAL, capture_output=True, text=True).stdout.strip(),
    "zero_head": subprocess.run(["git", "rev-parse", "HEAD"], cwd=ZERO, capture_output=True, text=True).stdout.strip(),
    "central_path_blob_pairs": len(seen), "central_unit_occurrences": len(central),
    "central_identities_latest": len(rows), "zero_units": len(zero),
    "unreadable_archives_or_members": len(unreadable),
    "by_status": dict(collections.Counter(r["zero_status"] for r in rows)),
    "by_status_code_only": dict(collections.Counter(r["zero_status"] for r in rows if r["code_or_test"] == "code")),
    "unparsed_latest": sum(1 for r in rows if not r["parses"]),
}
json.dump({"summary": summary, "unreadable": unreadable}, open(os.path.join(OUT, "register_summary.json"), "w"), indent=1)
print(json.dumps(summary, indent=1))
