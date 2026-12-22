"""Central -> Zero migration gate (Seat C, rev 2, 2026-12-21; Seat B amendments built in).

A required unit passes only when its BOUND identity is satisfied in Zero:
  identity      canonical module path + qualified name (not the body hash alone)
  owner         the component the register assigns it to
  version       the authorized version (its body SHA-256; an older Central version does not satisfy it)
  execution     the unit is connected: its module is imported, or its name is referenced, by another Zero file,
                or its file is an entrypoint invoked by CI, a Makefile or a shell script
Deficiency classes are counted independently; a PR can resolve any class without moving the others.

Inputs (all JSON/CSV, hash-bound):
  --required   required.json  [{identity, path, qualname, kind, owner, body_sha256, ast_sha256,
                                 superseded_sha256:[...], artifact:false}]
  --exclusions exclusions.json [{identity, ruling_id, ruling_sha256, change_sha256}]  (Human Gate rulings)
  --rulings    rulings.json    {ruling_id: {sha256, covers:[identity...], change_sha256}}
  --zero       path to a Zero tree
Exit 0 = PASS, 1 = FAIL. Report: JSON on stdout with every failure and its class.
"""
import argparse, ast, hashlib, json, os, re, sys, collections

CLASSES = [
    "F1 required function missing", "F2 required module missing", "F3 unauthorized body change",
    "F4 required artifact missing", "F5 exclusion without valid Human Gate ruling",
    "F6 body only in an unrelated module", "F7 present but no static reference found (runtime connectivity not verified)",
    "F8 required contract or schema missing", "F9 required shell script missing",
    "F10 test replaced with unconditional success", "F11 superseded historical version substituted",
    "F12 approval reference fabricated or mismatched",
]


def sha(b):
    return hashlib.sha256(b).hexdigest()


ROOTS = ("layer1/", "kit/layer1/", "")   # where Zero places Central code (runtime, verification kit, repository root)


def enumerate_defs(src):
    """Every function, class and method anywhere in a module: top level, inside if/try/with/for blocks, nested in other
    functions, methods of classes (Seat B R-PR01 finding). Qualified name = enclosing definitions joined by '.'.
    A repeated qualified name in one module (e.g. alternative definitions under if/else) gets '#2', '#3'… in source order.
    Definition hash covers decorators: from the first decorator line to the end of the definition."""
    tree = ast.parse(src); lines = src.splitlines(); out = {}; seen = {}

    def visit(node, prefix):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                q = prefix + ch.name
                seen[q] = seen.get(q, 0) + 1
                if seen[q] > 1:
                    q = f"{q}#{seen[q]}"
                first = min([ch.lineno] + [d.lineno for d in ch.decorator_list])
                seg = "\n".join(lines[first - 1:ch.end_lineno])
                out[q] = (sha(seg.encode()), sha(ast.dump(ch, include_attributes=False).encode()), ch)
                visit(ch, q + ".")
            else:
                visit(ch, prefix)
    visit(tree, "")
    return out


def units(path):
    data = open(path, "rb").read()
    if not path.endswith(".py"):
        return {"<script>": (sha(data), None, None)}, data
    try:
        return enumerate_defs(data.decode()), data
    except Exception:
        return {}, data


def trivial_test(node):
    """A test whose body cannot fail: only pass / docstring / `assert True` / `return` / constant expressions."""
    if node is None or not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    if not node.name.startswith("test"):
        return False
    for st in node.body:
        if isinstance(st, ast.Pass) or (isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant)):
            continue
        if isinstance(st, ast.Assert) and isinstance(st.test, ast.Constant) and st.test.value:
            continue
        if isinstance(st, ast.Return) and (st.value is None or isinstance(st.value, ast.Constant)):
            continue
        return False
    return True


def scan_zero(root):
    files, refs = {}, collections.Counter()
    for d, _, fs in os.walk(root):
        if "/.git" in d + "/":
            continue
        for f in fs:
            p = os.path.join(d, f)
            rel = os.path.relpath(p, root).replace(os.sep, "/")
            files[rel] = p
    text_refs = collections.defaultdict(set)   # name -> files that mention it
    for rel, p in files.items():
        if not (rel.endswith((".py", ".sh", ".yml", ".yaml")) or rel.rsplit("/", 1)[-1] == "Makefile"):
            continue
        try:
            s = open(p, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        for tok in set(re.findall(r"[A-Za-z_][A-Za-z0-9_./-]*", s)):
            text_refs[tok].add(rel)
    return files, text_refs


def locate(files, path):
    """Exact placement only (Seat B R-PR01 finding): the required path under one of Zero's placement roots.
    A copy anywhere else (a candidate package, an archive) does not satisfy the requirement."""
    return [root + path for root in ROOTS if root + path in files]


def connected(rel, qualname, text_refs, zero_files):
    """Scripts: the file is referenced by another file (CI, Makefile, script, code).
    Functions/classes/methods: the name is referenced by another file, or used inside its own module outside its
    own definition. Importing the module alone does not connect every function in it."""
    base = rel.rsplit("/", 1)[-1]
    others = lambda tok: {f for f in text_refs.get(tok, ()) if f != rel}
    if qualname == "<script>":
        return bool(others(base) or others(rel))
    leaf = re.sub(r"#\d+$", "", qualname.split(".")[-1])
    if leaf.startswith("test") or qualname.split(".")[0].startswith("Test"):
        # pytest-collected: connected when its test file, or a directory containing it, is invoked by another file
        parts = rel.split("/")
        dirs = ["/".join(parts[:i]) for i in range(1, len(parts))]
        return bool(others(base) or others(rel) or any(others(d) or others(d + "/") for d in dirs))
    name = re.sub(r"#\d+$", "", qualname.split(".")[-1])   # a repeated definition is referenced by its plain name
    if others(name):
        return True
    try:
        src = open(zero_files[rel], encoding="utf-8", errors="replace").read()
    except OSError:
        return False
    uses = len(re.findall(r"\b%s\b" % re.escape(name), src))
    defs = len(re.findall(r"\b(?:def|class)\s+%s\b" % re.escape(name), src))
    return uses > defs


def gate(required, exclusions, rulings, zero):
    if not required:
        raise ValueError("empty required set: the gate refuses to pass vacuously")
    files, text_refs = scan_zero(zero)
    unit_cache, body_index = {}, collections.defaultdict(set)
    for rel, p in files.items():
        if rel.endswith((".py", ".sh")) or rel.rsplit("/", 1)[-1] == "Makefile":
            u, _ = units(p)
            unit_cache[rel] = u
            for q, (b, _, _) in u.items():
                body_index[b].add(rel)
    excl = {e["identity"]: e for e in exclusions}
    fails = []

    def fail(cls, r, detail):
        fails.append({"class": CLASSES[cls - 1], "identity": r.get("identity"), "owner": r.get("owner"), "detail": detail})

    for r in required:
        ident = r["identity"]
        if ident in excl:
            e = excl[ident]
            rl = rulings.get(e.get("ruling_id"))
            if not rl or rl.get("sha256") != e.get("ruling_sha256"):
                fail(5, r, f"ruling {e.get('ruling_id')} missing or hash mismatch")
            elif ident not in rl.get("covers", []) or rl.get("change_sha256") != e.get("change_sha256"):
                fail(12, r, f"ruling {e.get('ruling_id')} does not cover this identity/change")
            continue
        hits = locate(files, r["path"])
        kind = r.get("kind")
        if r.get("artifact"):
            if not any(sha(open(files[h], "rb").read()) == r["body_sha256"] for h in hits):
                fail(8 if kind in ("contract", "schema") else 4, r, "artifact absent or hash differs")
            continue
        if not hits:
            if r["body_sha256"] in body_index:
                fail(6, r, "body found only in " + ";".join(sorted(body_index[r["body_sha256"]]))[:300])
            elif kind == "script":
                fail(9, r, "shell script absent")
            else:
                fail(2, r, "module absent")
            continue
        found = [(h, unit_cache.get(h, {}).get(r["qualname"])) for h in hits]
        found = [(h, u) for h, u in found if u]
        if not found:
            fail(9 if kind == "script" else 1, r, "module present, unit absent: " + ";".join(hits))
            continue
        ok = [(h, u) for h, u in found if u[0] == r["body_sha256"]]
        if not ok:
            if any(u[0] in set(r.get("superseded_sha256", [])) for _, u in found):
                fail(11, r, "superseded Central version present")
            elif any(trivial_test(u[2]) for _, u in found):
                fail(10, r, "test body cannot fail")
            else:
                fail(3, r, "body differs from the authorized version")
            continue
        if not any(connected(h, r["qualname"], text_refs, files) for h, _ in ok):
            fail(7, r, "no other file references it by name, file or directory (static check only)")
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
    rep = gate(load(a.required, []), load(a.exclusions, []), load(a.rulings, {}), a.zero)
    json.dump(rep, sys.stdout, indent=1)
    print()
    sys.exit(0 if rep["result"] == "PASS" else 1)
