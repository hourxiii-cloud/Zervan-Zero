"""Central -> Zero migration gate (Seat C, rev 3, 2026-12-21; Seat B rev-2 review B-R2-01..15 built in).

A required unit passes only when, in the Zero tree under test:
  placement  every copy at the required path under Zero's placement roots (layer1/, kit/layer1/, repository root) is
             present, and no copy elsewhere is accepted (a copy only elsewhere = F6)
  version    EVERY present copy carries the authorized version (exact-byte SHA-256 of the definition from its first
             decorator line to its last line; artifacts: SHA-256 of the file). One wrong copy fails the unit.
  reference  (code only) static reference found: a Python AST use (name / attribute) in another file that imports the
             defining module, or a use in its own module outside its own definition; constructors / operators via their
             class; tests when Zero's runner lists them (kit/QUALIFIED_TESTS.json), a command names their file, or a
             discovering runner is pointed at their directory; scripts when another file names them. Comments, unused
             imports and workflow trigger filters never count. Runtime connectivity is NOT verified (F7 label).
Exclusions need a ruling entry consistent with the change. Consistency is not authentication: the ratchet only takes
rulings from the trusted (base) revision, so a candidate PR cannot add its own (see gate_ratchet.py).

Inputs: --required REQUIRED.json (the register object or its "required" list), --exclusions, --rulings, --zero DIR.
Exit 0 = PASS, 1 = FAIL, 2 = invalid input. Report: JSON on stdout with every failure, its class and evidence.
"""
import argparse, ast, collections, hashlib, json, os, re, sys

CLASSES = [
    "F1 required function missing", "F2 required module missing", "F3 unauthorized body change",
    "F4 required artifact missing", "F5 exclusion without valid Human Gate ruling",
    "F6 body only in an unrelated module", "F7 present but no static reference found (runtime connectivity not verified)",
    "F8 required contract or schema missing", "F9 required shell script missing",
    "F10 test replaced with unconditional success", "F11 superseded historical version substituted",
    "F12 approval reference fabricated or mismatched",
]
ROOTS = ("layer1/", "kit/layer1/", "")          # where Zero places Central content
CODE_EXT = (".py", ".sh")
TEXT_SCAN_EXT = (".py", ".sh", ".yml", ".yaml")
REQ_KEYS = ("identity", "path", "qualname", "kind", "owner", "body_sha256", "artifact")


def sha(b):
    return hashlib.sha256(b).hexdigest()


def is_code(name):
    return name.endswith(CODE_EXT) or name.rsplit("/", 1)[-1] == "Makefile"


def enumerate_defs(data):
    """Every function, class and method anywhere in a module (top level, nested, inside if/try/with/for, methods).
    Qualified name = enclosing definitions joined by '.'; a repeated qualified name gets '#2', '#3'… in source order.
    body hash = exact source BYTES from the first decorator line through the last line, line endings kept (B-R2-14).
    Shared by register.py and the gate so the two can never hash differently."""
    if isinstance(data, str):
        data = data.encode()
    tree = ast.parse(data)
    lines = data.splitlines(keepends=True)
    out, seen = {}, {}

    def visit(node, prefix):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                q = prefix + ch.name
                seen[q] = seen.get(q, 0) + 1
                if seen[q] > 1:
                    q = f"{q}#{seen[q]}"
                first = min([ch.lineno] + [d.lineno for d in ch.decorator_list])
                out[q] = (sha(b"".join(lines[first - 1:ch.end_lineno])),
                          sha(ast.dump(ch, include_attributes=False).encode()), ch, first, ch.end_lineno)
                visit(ch, q + ".")
            else:
                visit(ch, prefix)
    visit(tree, "")
    return out


def units(path):
    data = open(path, "rb").read()
    if not path.endswith(".py"):
        return {"<script>": (sha(data), None, None, 1, 0)}, data
    try:
        return enumerate_defs(data), data
    except (SyntaxError, ValueError):
        return {}, data


def _truthy_const(e):
    return isinstance(e, ast.Constant) and bool(e.value)


def _trivial_stmt(st):
    if isinstance(st, ast.Pass) or (isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant)):
        return True
    if isinstance(st, ast.Assert) and _truthy_const(st.test):
        return True
    if isinstance(st, ast.Expr) and isinstance(st.value, ast.Call):          # self.assertTrue(True), assertEqual(1, 1)
        f, a = st.value.func, st.value.args
        if isinstance(f, ast.Attribute) and f.attr.startswith("assert") and a and all(isinstance(x, ast.Constant) for x in a):
            if f.attr in ("assertTrue",) and _truthy_const(a[0]):
                return True
            if f.attr in ("assertEqual", "assertIs") and len(a) >= 2 and a[0].value == a[1].value:
                return True
    return False


def _cannot_fail(body):
    """True when control flow reaches a return/exit before any statement that could fail (B-R2-05).
    Statements after an unconditional return are unreachable and ignored."""
    for st in body:
        if isinstance(st, ast.Return):
            return True
        if isinstance(st, ast.If) and _truthy_const(st.test):
            return _cannot_fail(st.body)
        if _trivial_stmt(st):
            continue
        return False
    return True


def trivial_test(node):
    """A test whose body cannot fail. Static control-flow check only; mutation qualification is not done here."""
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or not node.name.startswith("test"):
        return False
    return _cannot_fail(node.body)


_TOK = re.compile(r"[A-Za-z_][A-Za-z0-9_./-]*")


def _yaml_run_text(text):
    """Only the commands of a workflow (`run:` values, single-line or block) execute anything; trigger filters such as
    `paths:` name files without running them, so they never count as references."""
    out, block = [], None
    for line in text.splitlines():
        ind = len(line) - len(line.lstrip())
        if block is not None:
            if line.strip() and ind <= block:
                block = None
            else:
                out.append(line); continue
        m = re.match(r"^(\s*)(?:-\s*)?run:\s*(.*)$", line)
        if m:
            rest = m.group(2).strip()
            if rest in ("|", ">", "|-", ">-", "|+", ">+"):
                block = len(m.group(1))
            else:
                out.append(rest)
    return "\n".join(out)


def _strip_comments(text, kind):
    """Remove comments from shell / Makefile / YAML text so a comment never counts as a reference (B-R2-01)."""
    if kind.endswith((".yml", ".yaml")):
        text = _yaml_run_text(text)
    out = []
    for line in text.splitlines():
        s = line.lstrip()
        if s.startswith("#"):
            continue
        out.append(re.sub(r"(^|\s)#.*$", "", line))
    return "\n".join(out)


def _py_refs(src):
    """From a Python file's AST (B-R2-01/02; comments never appear in an AST): identifiers it USES (Name and
    Attribute nodes, e.g. pkg.core.scale; an unused import does not count), the modules it imports (every dotted component and alias), and string
    constants as path tokens (file paths named for importlib / subprocess)."""
    names, mods, paths = set(), set(), set()
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, ast.Name):
            names.add(n.id)
        elif isinstance(n, ast.Attribute):
            names.add(n.attr)
        elif isinstance(n, ast.Import):
            for a in n.names:
                mods.update(a.name.split("."))
        elif isinstance(n, ast.ImportFrom):
            mods.update((n.module or "").split("."))
            for a in n.names:
                mods.add(a.name)                                # `from pkg import core` imports module core;
                                                                # an imported name alone is NOT a use (only Name /
                                                                # Attribute nodes below count)
        elif isinstance(n, ast.Constant) and isinstance(n.value, str):
            paths.update(_TOK.findall(n.value))
    mods.discard("")
    return names, mods, paths


GOVERNING_PREFIX = "kit/migration/"                         # the gate's own files never count as references
QUALIFIED_MANIFEST = "kit/QUALIFIED_TESTS.json"             # Zero's regression runner executes exactly these ids


def scan_zero(root):
    """Index of the tree: files; per other file the names it references, the modules it imports, its path tokens."""
    files = {}
    for d, dirs, fs in os.walk(root):
        dirs[:] = [x for x in dirs if x != ".git"]
        for f in fs:
            p = os.path.join(d, f)
            files[os.path.relpath(p, root).replace(os.sep, "/")] = p
    name_refs, path_refs, imports = collections.defaultdict(set), collections.defaultdict(set), {}
    discover_dirs = collections.defaultdict(set)        # dir -> files that run a discovering test runner on it
    for rel, p in files.items():
        base = rel.rsplit("/", 1)[-1]
        if rel.startswith(GOVERNING_PREFIX) or not (rel.endswith(TEXT_SCAN_EXT) or base == "Makefile"):
            continue
        try:
            data = open(p, "rb").read()
        except OSError:
            continue
        if rel.endswith(".py"):
            try:
                names, mods, paths = _py_refs(data)
            except (SyntaxError, ValueError):
                names, mods, paths = set(), set(), set()
        else:
            toks = set(_TOK.findall(_strip_comments(data.decode("utf-8", "replace"), base)))
            parts = {x for t in toks for x in re.split(r"[./]", t) if x}
            names = mods = parts
            paths = toks
        imports[rel] = mods | {t.rsplit("/", 1)[-1][:-3] for t in paths if t.endswith(".py")}
        if {"discover", "pytest"} & (names | paths):
            for t in paths:
                discover_dirs[t.rstrip("/")].add(rel)
        for t in names:
            name_refs[t].add(rel)
        for t in paths:
            path_refs[t].add(rel)
            path_refs[t.rstrip("/")].add(rel)
    qualified = {}
    qpath = files.get(QUALIFIED_MANIFEST)
    if qpath:
        try:
            for d, ids in json.load(open(qpath)).items():
                qualified[d.strip("/")] = set(ids)
        except (ValueError, AttributeError, OSError):
            qualified = {}
    return files, name_refs, path_refs, imports, qualified, discover_dirs


def locate(files, path):
    """Exact placement: the required path under one of Zero's placement roots. Copies elsewhere do not count."""
    return [root + path for root in ROOTS if root + path in files]


def _own_module_use(src_bytes, name, node):
    """Uses of `name` in its own module's AST outside its own definition subtree."""
    try:
        tree = ast.parse(src_bytes)
    except (SyntaxError, ValueError):
        return False
    inside = {id(n) for n in ast.walk(node)} if node is not None else set()
    for n in ast.walk(tree):
        if id(n) in inside:
            continue
        if (isinstance(n, ast.Name) and n.id == name) or (isinstance(n, ast.Attribute) and n.attr == name):
            return True
    return False


UNITTEST_HOOKS = {"setUp", "tearDown", "setUpClass", "tearDownClass", "asyncSetUp", "asyncTearDown"}


def connected(rel, qualname, node, index, zero_files):
    """Static reference only. Code unit: another file references its name AND imports its module (by any dotted
    component equal to the module name, or names the module file); or its own module uses it outside its own
    definition. Scripts: their file named by another file. Tests: see test_connected()."""
    files, name_refs, path_refs, imports, qualified, discover_dirs = index
    others = lambda tab, tok: any(f != rel for f in tab.get(tok, ()))
    base = rel.rsplit("/", 1)[-1]
    if qualname == "<script>":
        return others(path_refs, base) or others(path_refs, rel) or others(name_refs, base)
    quals = [re.sub(r"#\d+$", "", q) for q in qualname.split(".")]
    leaf, top = quals[-1], quals[0]
    if len(quals) > 1 and leaf.startswith("__") and leaf.endswith("__"):
        # implicitly called (constructor, operators): connected when its class is
        return connected(rel, ".".join(qualname.split(".")[:-1]), None, index, zero_files)
    is_test_class = top.startswith("Test") or top.endswith(("Test", "Tests"))
    if leaf.startswith("test") or (is_test_class and (len(quals) == 1 or leaf in UNITTEST_HOOKS)):
        return test_connected(rel, quals, index)
    mod = base[:-3] if base.endswith(".py") else base
    if any(f != rel and mod in imports.get(f, ()) for f in name_refs.get(leaf, ())):
        return True
    return _own_module_use(open(zero_files[rel], "rb").read(), leaf, node)


def test_connected(rel, quals, index):
    """A test runs when (a) Zero's regression runner lists it: kit/QUALIFIED_TESTS.json maps a start directory (in the
    assembled layer1/ + kit/layer1/ tree) to unittest ids module.Class.method — a method by its exact id, a class or
    hook when any test of its class is listed; or (b) another file names the test file in a command; or (c) another
    file runs a discovering runner (unittest discover / pytest) on the test's own directory. Ancestor directories and
    workflow trigger filters do not count."""
    files, name_refs, path_refs, imports, qualified, discover_dirs = index
    base = rel.rsplit("/", 1)[-1]
    mod = base[:-3]
    for root in ROOTS:
        if root and not rel.startswith(root):
            continue
        sub = rel[len(root):]
        d = sub.rsplit("/", 1)[0] if "/" in sub else ""
        ids = qualified.get(d)
        if not ids:
            continue
        if len(quals) == 1 and not quals[0][0].isupper():                       # module-level test function
            if f"{mod}.{quals[0]}" in ids:
                return True
        elif len(quals) >= 2 and quals[-1].startswith("test"):
            if f"{mod}.{quals[0]}.{quals[-1]}" in ids:
                return True
        elif any(i.startswith(f"{mod}.{quals[0]}.") for i in ids):
            return True
    others = lambda tab, tok: any(f != rel for f in tab.get(tok, ()))
    dotted = rel[:-3].replace("/", ".")
    if others(path_refs, rel) or others(path_refs, base) or others(path_refs, dotted):
        return True
    parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
    return any(f != rel for f in discover_dirs.get(parent, ()))


def validate_required(required):
    """B-R2-06/13: schema of the required set. Accepts the register object or its list."""
    if isinstance(required, dict):
        required = required.get("required")
    if not isinstance(required, list) or not required:
        raise ValueError("empty or malformed required set: the gate refuses to pass vacuously")
    seen = set()
    for i, r in enumerate(required):
        if not isinstance(r, dict) or any(k not in r for k in REQ_KEYS):
            raise ValueError(f"required[{i}] lacks one of {REQ_KEYS}")
        if not isinstance(r["owner"], str) or not r["owner"].strip():
            raise ValueError(f"required[{i}] {r['identity']}: owner must be a non-empty string")
        if r["identity"] in seen:
            raise ValueError(f"duplicate identity {r['identity']}")
        seen.add(r["identity"])
    return required


def gate(required, exclusions, rulings, zero):
    required = validate_required(required)
    index = scan_zero(zero)
    files = index[0]
    vrul = {}                                                   # identity -> (ruling id, authorized body) by ruling
    for rid, rl in (rulings or {}).items():
        for ident, body in (rl.get("versions") or {}).items():
            vrul[ident] = (rid, body)
    unit_cache, body_index, file_index = {}, collections.defaultdict(set), collections.defaultdict(set)

    def get_units(rel):
        if rel not in unit_cache:
            unit_cache[rel] = units(files[rel])[0]
        return unit_cache[rel]

    for rel, p in files.items():
        if is_code(rel):
            for q, u in get_units(rel).items():
                body_index[u[0]].add(rel)
    excl = {e["identity"]: e for e in (exclusions or [])}
    fails = []

    def fail(cls, r, detail, evidence):
        fails.append({"class": CLASSES[cls - 1], "identity": r["identity"], "owner": r["owner"],
                      "detail": detail, "evidence": sorted(evidence)})

    file_sha = {}

    def fsha(rel):
        if rel not in file_sha:
            file_sha[rel] = sha(open(files[rel], "rb").read())
        return file_sha[rel]

    for r in required:
        ident = r["identity"]
        if ident in excl:
            e = excl[ident]
            rl = (rulings or {}).get(e.get("ruling_id"))
            if not rl or rl.get("sha256") != e.get("ruling_sha256"):
                fail(5, r, f"ruling {e.get('ruling_id')} missing or hash mismatch", [])
            elif ident not in rl.get("covers", []) or rl.get("change_sha256") != e.get("change_sha256"):
                fail(12, r, f"ruling {e.get('ruling_id')} does not cover this identity/change", [])
            continue
        if ident in vrul:                                       # Human Gate version ruling (e.g. HG R2)
            r = {**r, "body_sha256": vrul[ident][1], "ambiguous_candidates": None}
        hits = locate(files, r["path"])
        kind = r["kind"]
        amb = r.get("ambiguous_candidates")
        if r["artifact"]:
            ev = [f"{h}={fsha(h)}" for h in hits]
            if not hits:
                elsewhere = [rel for rel in files if rel.rsplit("/", 1)[-1] == r["path"].rsplit("/", 1)[-1]
                             and fsha(rel) == r["body_sha256"]]
                if elsewhere:
                    fail(6, r, "artifact found only outside its placement: " + ";".join(sorted(elsewhere))[:300], elsewhere)
                else:
                    fail(8 if kind in ("contract", "schema") else 4, r, "artifact absent", [])
            elif any(fsha(h) != r["body_sha256"] for h in hits):
                old = set(r.get("superseded_sha256") or [])
                if any(fsha(h) in old for h in hits):
                    fail(11, r, "superseded Central version of the artifact present", ev)
                else:
                    fail(3, r, "artifact differs from the authorized version in at least one copy", ev)
            continue
        if not hits:
            if r["body_sha256"] in body_index:
                where = sorted(body_index[r["body_sha256"]])
                fail(6, r, "body found only in " + ";".join(where)[:300], where)
            else:
                fail(9 if kind == "script" else 2, r, "shell script absent" if kind == "script" else "module absent", [])
            continue
        found = [(h, get_units(h).get(r["qualname"])) for h in hits]
        ev = [f"{h}={u[0] if u else 'ABSENT'}" for h, u in found]
        present = [(h, u) for h, u in found if u]
        if not present:
            fail(9 if kind == "script" else 1, r, "module present, unit absent: " + ";".join(hits), ev)
            continue
        bad = [(h, u) for h, u in present if u[0] != r["body_sha256"]]
        if bad or len(present) < len(found):                       # B-R2-03: every present copy must be right
            if len(present) < len(found) and not bad:
                fail(1, r, "unit absent from at least one placed copy of its module", ev)
            elif any(u[0] in set(r.get("superseded_sha256") or []) for _, u in bad):
                fail(11, r, "superseded Central version present in at least one copy", ev)
            elif any(trivial_test(u[2]) for _, u in bad):
                fail(10, r, "test body cannot fail", ev)
            elif amb:
                fail(3, r, "version ambiguous in Central (several versions at the history frontier): Human Gate "
                           "version ruling required", ev)
            else:
                fail(3, r, "body differs from the authorized version in at least one copy", ev)
            continue
        if not any(connected(h, r["qualname"], u[2], index, files) for h, u in present):
            fail(7, r, "no static reference found (comments excluded); runtime connectivity not verified", ev)
    by = collections.Counter(f["class"] for f in fails)
    return {"result": "PASS" if not fails else "FAIL", "required": len(required),
            "by_class": {c: by.get(c, 0) for c in CLASSES}, "failures": fails}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--required", required=True)
    ap.add_argument("--exclusions")
    ap.add_argument("--rulings")
    ap.add_argument("--zero", required=True)
    a = ap.parse_args()
    load = lambda p, d: json.load(open(p)) if p else d
    try:
        rep = gate(load(a.required, None), load(a.exclusions, []), load(a.rulings, {}), a.zero)
    except ValueError as e:
        print(f"INVALID INPUT: {e}", file=sys.stderr); sys.exit(2)
    json.dump(rep, sys.stdout, indent=1)
    print()
    sys.exit(0 if rep["result"] == "PASS" else 1)
