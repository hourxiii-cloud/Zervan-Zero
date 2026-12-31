"""Central -> Zero migration gate (Seat C, rev 3, 2026-12-21; Seat B rev-2 review B-R2-01..15 built in).

A required unit passes only when, in the Zero tree under test:
  placement  every copy at the required path under Zero's placement roots (layer1/, kit/layer1/, repository root) is
             present, and no copy elsewhere is accepted (a copy only elsewhere = F6)
  version    EVERY present copy carries the authorized version (exact-byte SHA-256 of the definition from its first
             decorator line to its last line; artifacts: SHA-256 of the file). One wrong copy fails the unit.
  module     every module's module-level code (imports, statements, guards outside its definitions) is a unit too
  reference  (code only) a resolved static reference — see connected() and test_connected(). Comments, unused imports,
             descriptive strings, workflow trigger filters and self-recursion never count. Runtime connectivity is NOT
             verified (F7 label).
A ruling may correct where an artifact is judged ("placements", see placements_of): never what it must contain.
A ruling may judge files of one name in several packages each in its own package ("in_packages", see in_packages_of).
A ruling that excludes a unit may keep its files ("keep_paths": they must be there) and name every form in which each may stand
("keep_exact": SHA-256 and mode). To change such a file, a RULING PR first adds the new form beside the old one, then the file changes.
Exclusions need a ruling entry consistent with the change. Consistency is not authentication: the ratchet only takes
rulings from the trusted (base) revision, so a candidate PR cannot add its own (see gate_ratchet.py).

Inputs: --required REQUIRED.json (the register object or its "required" list), --exclusions, --rulings, --zero DIR,
--packages PACKAGES.json (HG-2026-12-25-P1: a unit from inside a Central package is also placed by its copy in its own
package folder, kit/layer1/packages/<name>/<member path>; every package folder must be complete and exact).
Exit 0 = PASS, 1 = FAIL, 2 = invalid input. Report: JSON on stdout with every failure, its class and evidence.
"""
import argparse, ast, collections, hashlib, json, os, re, stat, sys

CLASSES = [
    "F1 required function missing", "F2 required module missing", "F3 unauthorized body change",
    "F4 required artifact missing", "F5 exclusion without valid Human Gate ruling",
    "F6 body only in an unrelated module", "F7 present but no static reference found (runtime connectivity not verified)",
    "F8 required contract or schema missing", "F9 required shell script missing",
    "F10 test replaced with unconditional success", "F11 superseded historical version substituted",
    "F12 approval reference fabricated or mismatched",
]
ROOTS = ("layer1/", "kit/layer1/", "")          # where Zero places Central content
PACKAGE_ROOT = "kit/layer1/packages/"           # HG-2026-12-25-P1: Central packages, intact, one folder each
PACKAGES_SCHEMA = "ZERVAN-CENTRAL-PACKAGES-v1"
PACKAGE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.()+,-]*$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
FORM = re.compile(r"[0-9a-f]{64} 100(?:644|755)")    # one exact form of a kept file: its SHA-256 and its Git mode
RULING_FIELDS = {"approved_by", "date", "text", "sha256", "covers", "change_sha256", "keep_paths", "keep_exact", "versions", "placements",
                 "in_packages", "break_repoints", "transition", "hash_meaning"}
CODE_EXT = (".py", ".sh")
TEXT_SCAN_EXT = (".py", ".sh", ".yml", ".yaml")
REQ_KEYS = ("identity", "path", "qualname", "kind", "owner", "body_sha256", "artifact")


def sha(b):
    return hashlib.sha256(b).hexdigest()


def is_code(name):
    return name.endswith(CODE_EXT) or name.rsplit("/", 1)[-1] == "Makefile"


def _enum_tree(tree, lines):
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


def enumerate_defs(data):
    """Every function, class and method anywhere in a module (top level, nested, inside if/try/with/for, methods).
    Qualified name = enclosing definitions joined by '.'; a repeated qualified name gets '#2', '#3'… in source order.
    body hash = exact source BYTES from the first decorator line through the last line, line endings kept (B-R2-14).
    Plus one '<module>' unit (B-R3-02): exact bytes of every line outside the module's outermost definitions —
    imports, module-level statements, guards, initialisation — so disabling or rebinding a module without touching
    its functions is a change. Shared by register.py and the gate so the two can never hash differently."""
    if isinstance(data, str):
        data = data.encode()
    tree = ast.parse(data)
    lines = data.splitlines(keepends=True)
    out = _enum_tree(tree, lines)
    starts = {}
    for q, u in out.items():
        if "." not in q:
            starts[u[3]] = (q, u[4])
    parts, i = [], 1
    while i <= len(lines):                              # B-R4-07: an ordered marker keeps each definition's position
        if i in starts:
            q, end = starts[i]
            parts.append(b"\x00DEF " + q.encode() + b"\n")
            i = end + 1
        else:
            parts.append(lines[i - 1]); i += 1
    skel = b"".join(parts)
    out["<module>"] = (sha(skel), None, None, 1, len(lines))
    return out


MAX_UNIT_BYTES = 256 * 2**20        # largest Central blob is 53.8 MB; anything bigger is refused, never read whole
MAX_SCAN_BYTES = 32 * 2**20         # reference scanning reads at most this much of a text file


def regular(path):
    """A regular file that is not a symlink (devices, FIFOs and links are never opened)."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode)


def read_bounded(path, limit):
    """Bytes of a regular file, or None when it is not a regular file or is larger than `limit` (rev 8: a symlink to
    /dev/zero or a huge file can no longer exhaust the job)."""
    if not regular(path):
        return None
    parts, n = [], 0
    with open(path, "rb") as fh:                # chunked: read(limit) would reserve `limit` bytes even for a tiny file
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            n += len(chunk)
            if n > limit:
                return None
            parts.append(chunk)
    return b"".join(parts)


def units(path):
    data = read_bounded(path, MAX_UNIT_BYTES)
    if data is None:
        return {}, b""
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


_PATHLIKE = re.compile(r"^[A-Za-z0-9_./-]+$")


def _call_name(c):
    f = c.func
    return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""


def _chain(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr); node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return parts[::-1]
    return None


def _consts(expr, assigns, depth=0, rebound=None):
    """String constants an expression is built from. A plain name is followed only when it is assigned exactly once in
    the file and never otherwise rebound (B-R6-04: a reassigned command or path gives no evidence), two levels deep."""
    out = set()
    for x in ast.walk(expr):
        if isinstance(x, ast.Constant) and isinstance(x.value, str):
            out.add(x.value)
        elif isinstance(x, ast.Name) and depth < 2:
            vals = assigns.get(x.id, ())
            if len(vals) == 1 and (rebound is None or rebound[x.id] == 1):
                out |= _consts(vals[0], assigns, depth + 1, rebound)
    return out


# B-R6-02/03: a loader / process / discovery call counts only when the callable resolves, through the file's imports,
# to the real library function; a local function or object with the same name gets no credit.
SPEC_FNS = {"importlib.util.spec_from_file_location"}
MODSPEC_FNS = {"importlib.util.module_from_spec"}
LOADMOD_FNS = {"importlib.machinery.SourceFileLoader().load_module"}
IMPORTMOD_FNS = {"importlib.import_module"}
PROCESS_FNS = {"subprocess.run", "subprocess.call", "subprocess.check_call", "subprocess.check_output", "subprocess.Popen",
               "subprocess.getoutput", "subprocess.getstatusoutput", "os.system", "os.execv", "os.execvp", "os.spawnv",
               "runpy.run_path"}
PATH_ARGV_FNS = {"os.execv", "os.execvp", "os.spawnv"}
DISCOVER_FNS = {"unittest.TestLoader().discover", "unittest.defaultTestLoader.discover",
                "unittest.loader.TestLoader().discover", "unittest.loader.defaultTestLoader.discover"}


def _package_of(rel):
    for root in ROOTS:
        if root and rel.startswith(root):
            return rel[len(root):].split("/")[:-1]
    return rel.split("/")[:-1]


def _py_refs(src, rel):
    """What a Python file statically references. Only READ uses count (ast.Load); comments never appear in an AST;
    an unused import is not a use. A use binds to the module it was imported from:
      from M import X … X          -> (M, X)
      import M [as A] … A.X / M.X  -> (M, X)       (dotted chains resolved)
      from P import m … m.X        -> (P.m, X)
    Relative imports resolve against the importing file's own package (B-R4-03); beyond the top they stay unresolved.
    An imported name that is rebound anywhere in the file (assignment, def, class, parameter, loop/with/except target,
    another import) no longer counts (B-R4-02; scope-insensitive, so it errs toward "not referenced").
    __init__.py re-exports count. Loading by path: only the strings that are the ACTUAL argument of a loader call
    (followed through variables) name the loaded file, and only attributes read on the module object the loader
    produced count (B-R4-04). Commands: only the ACTUAL arguments of process calls (B-R4-05)."""
    tree = ast.parse(src)
    pkg = _package_of(rel)
    alias, assigns, rebound = {}, collections.defaultdict(list), collections.Counter()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                key = a.asname or a.name.split(".")[0]
                rebound[key] += 1
                alias[key] = ("mod", a.name if a.asname else a.name.split(".")[0])
        elif isinstance(n, ast.ImportFrom):
            m = n.module or ""
            if n.level:                             # B-R5-06: no package context = unresolved
                up = pkg[:len(pkg) - (n.level - 1)] if (pkg and n.level - 1 < len(pkg)) else None
                m = None if up is None else ".".join(up + ([m] if m else []))
            for a in n.names:
                key = a.asname or a.name
                rebound[key] += 1
                if m is not None:
                    alias[key] = ("from", m, a.name)
        elif isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                for x in ast.walk(t):
                    if isinstance(x, ast.Name):
                        rebound[x.id] += 1
                        if n.value is not None:
                            assigns[x.id].append(n.value)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            rebound[n.name] += 1
        elif isinstance(n, ast.arg):
            rebound[n.arg] += 1
        elif isinstance(n, ast.ExceptHandler) and n.name:
            rebound[n.name] += 1
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Del):
            rebound[n.id] += 1                      # B-R5-02: `del f` ends the imported binding
        elif isinstance(n, (ast.MatchAs, ast.MatchStar)) and n.name:
            rebound[n.name] += 1                    # B-R5-03: `case f:` / `case [*f]:` capture-bind
        elif isinstance(n, ast.MatchMapping) and n.rest:
            rebound[n.rest] += 1
    for n in ast.walk(tree):
        if isinstance(n, (ast.For, ast.AsyncFor, ast.comprehension)):
            for x in ast.walk(n.target):
                if isinstance(x, ast.Name):
                    rebound[x.id] += 1
        elif isinstance(n, ast.withitem) and n.optional_vars is not None:
            for x in ast.walk(n.optional_vars):
                if isinstance(x, ast.Name):
                    rebound[x.id] += 1
        elif isinstance(n, (ast.NamedExpr,)):
            rebound[n.target.id] += 1
    alias = {k: v for k, v in alias.items() if rebound[k] <= 1}
    refs, attrs = set(), set()
    exec_strs, discover_args = set(), set()
    chain_count = collections.Counter()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                ch = _chain(t)
                if ch:
                    chain_count[".".join(ch)] += 1
        elif isinstance(n, ast.Delete):
            for t in n.targets:
                ch = _chain(t)
                if ch:
                    chain_count[".".join(ch)] += 1
    once = lambda key: chain_count[key] == 1 and ("." in key or rebound[key] == 1)
    objs = {}                                   # single-assigned variable -> provenance of the call that produced it

    def prov(f):
        """Fully qualified name of a callable through the file's imports, or None (local / unknown)."""
        if isinstance(f, ast.Call):
            p_ = prov(f.func)
            return p_ + "()" if p_ else None
        if isinstance(f, ast.Attribute):
            inner = f.value
            if isinstance(inner, ast.Call):
                p_ = prov(inner)
                return p_ + "." + f.attr if p_ else None
            ch = _chain(f)
            if not ch:
                return None
            if ch[0] in alias:
                b_ = alias[ch[0]]
                base_ = b_[1] if b_[0] == "mod" else ".".join(x for x in (b_[1], b_[2]) if x)
                return ".".join([base_] + ch[1:])
            head = ".".join(ch[:-1])
            if head in objs:
                return objs[head] + "." + ch[-1]
            return None
        if isinstance(f, ast.Name):
            b_ = alias.get(f.id)
            if b_:
                return b_[1] if b_[0] == "mod" else ".".join(x for x in (b_[1], b_[2]) if x)
            return objs.get(f.id)
        return None

    # B-R5-05 / B-R6-01: spec variable -> path strings; module variable -> only through its own spec; only variables
    # assigned exactly once (a later reassignment, deletion or capture ends the binding)
    specs, modules = {}, {}
    for n in sorted((n for n in ast.walk(tree) if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call)),
                    key=lambda n: (n.lineno, n.col_offset)):
        c = n.value
        targets = [k for k in (".".join(ch) for ch in map(_chain, n.targets) if ch) if once(k)]
        pc = prov(c.func)
        if pc is None:
            continue
        for t in targets:
            objs[t] = pc + "()"
        paths = None
        if pc in SPEC_FNS:
            arg = c.args[1] if len(c.args) > 1 else next((k.value for k in c.keywords if k.arg == "location"), None)
            for t in targets:
                specs[t] = _consts(arg, assigns, 0, rebound) if arg is not None else set()
        elif pc in MODSPEC_FNS and c.args:
            a0 = c.args[0]
            if isinstance(a0, ast.Call) and prov(a0.func) in SPEC_FNS:
                arg = a0.args[1] if len(a0.args) > 1 else next((k.value for k in a0.keywords if k.arg == "location"), None)
                paths = _consts(arg, assigns, 0, rebound) if arg is not None else set()
            else:
                paths = specs.get(".".join(_chain(a0) or []), set())
        elif pc in LOADMOD_FNS and isinstance(c.func, ast.Attribute) and isinstance(c.func.value, ast.Call) \
                and len(c.func.value.args) > 1:
            paths = _consts(c.func.value.args[1], assigns, 0, rebound)
        elif pc in IMPORTMOD_FNS and c.args:
            for t in targets:
                modules[t] = {("module", v) for v in _consts(c.args[0], assigns, 0, rebound)}
        if paths is not None:
            for t in targets:
                modules[t] = {("path", v) for v in paths}
    loaded_pairs = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
            b = alias.get(n.id)
            if b and b[0] == "from":
                refs.add((b[1], b[2]))
        elif isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load):
            attrs.add(n.attr)
            ch = _chain(n)
            if ch and ".".join(ch[:-1]) in modules:
                for kind, v in modules[".".join(ch[:-1])]:
                    if kind == "module":
                        refs.add((v, ch[-1]))
                    elif _PATHLIKE.match(v) and v.endswith(".py"):
                        loaded_pairs.add((re.sub(r"^(\./)+", "", v), ch[-1]))
            if ch and ch[0] in alias:
                b = alias[ch[0]]
                base = b[1] if b[0] == "mod" else ".".join(x for x in (b[1], b[2]) if x)
                refs.add((".".join([base] + ch[1:-1]), ch[-1]))
        elif isinstance(n, ast.Call):
            pc = prov(n.func)
            # B-R5-04: only the command itself; B-R6-03: only the real process functions
            if pc in PROCESS_FNS:
                cmd = list(n.args[:2]) if pc in PATH_ARGV_FNS else n.args[:1]
                cmd += [k.value for k in n.keywords if k.arg in ("args", "executable", "path_name")]
                for x in cmd:
                    exec_strs |= _consts(x, assigns, 0, rebound)
            if pc in DISCOVER_FNS:
                for x in list(n.args[:1]) + [k.value for k in n.keywords if k.arg == "start_dir"]:
                    discover_args |= {v.rstrip("/") for v in _consts(x, assigns, 0, rebound)}
    if rel.endswith("__init__.py"):
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom):
                m = n.module or ""
                if n.level:
                    up = pkg[:len(pkg) - (n.level - 1)] if (pkg and n.level - 1 < len(pkg)) else None
                    if up is None:
                        continue
                    m = ".".join(up + ([m] if m else []))
                for a in n.names:
                    refs.add((m, a.name))
    execs = {t for x in exec_strs for t in x.split() if _PATHLIKE.match(t)}
    if {"pytest", "discover"} & execs:
        discover_args |= {t.rstrip("/") for t in execs}
    return refs, attrs, loaded_pairs, execs, discover_args


GOVERNING_PREFIX = "kit/migration/"                         # the gate's own files never count as references
QUALIFIED_MANIFEST = "kit/QUALIFIED_TESTS.json"             # Zero's regression runner executes exactly these ids


def scan_zero(root):
    """Index of the tree (the gate's own files under kit/migration/ are never references)."""
    files = {}
    for d, dirs, fs in os.walk(root):
        dirs[:] = [x for x in dirs if x != ".git"]
        for f in fs:
            p = os.path.join(d, f)
            files[os.path.relpath(p, root).replace(os.sep, "/")] = p
    ix = {"files": files, "sym": collections.defaultdict(set), "attr": collections.defaultdict(set),
          "loaded": collections.defaultdict(set), "exec": collections.defaultdict(set),
          "discover": collections.defaultdict(set), "defs": {},
          "loadattr": collections.defaultdict(set)}
    for rel, p in files.items():
        base = rel.rsplit("/", 1)[-1]
        if rel.startswith(GOVERNING_PREFIX) or not (rel.endswith(TEXT_SCAN_EXT) or base == "Makefile"):
            continue
        try:
            data = read_bounded(p, MAX_SCAN_BYTES)
        except OSError:
            continue
        if data is None:
            continue
        if rel.endswith(".py"):
            try:
                refs, attrs, pairs, execs, disc = _py_refs(data, rel)
            except (SyntaxError, ValueError):
                continue
            for path_str, at in pairs:                  # keyed by file name; the full string is kept for matching
                ix["loadattr"][(path_str.rsplit("/", 1)[-1], at)].add((path_str, rel))
        else:
            toks = set(_TOK.findall(_strip_comments(data.decode("utf-8", "replace"), base)))
            refs = {(t.rsplit(".", 1)[0], t.rsplit(".", 1)[1]) for t in toks if "." in t and "/" not in t}
            attrs, execs = set(), toks
            disc = {t.rstrip("/") for t in toks} if {"discover", "pytest"} & toks else set()
        for k in refs:
            ix["sym"][k].add(rel)
        for k in attrs:
            ix["attr"][k].add(rel)
        for k in execs:
            k = re.sub(r"^(\./)+", "", k)              # ./tools/run.sh names tools/run.sh
            ix["exec"][k].add(rel); ix["exec"][k.rstrip("/")].add(rel)
        for k in disc:
            ix["discover"][k].add(rel)
    qualified = {}
    qpath = files.get(QUALIFIED_MANIFEST)
    if qpath and regular(qpath):
        try:
            for d, ids in json.loads(read_bounded(qpath, MAX_SCAN_BYTES) or b"{}").items():
                qualified[d.strip("/")] = set(ids)
        except (ValueError, AttributeError, OSError, TypeError):
            qualified = {}
    ix["qualified"] = qualified
    return ix


def _regular_inside(path, root):
    """A regular file (not a symlink), whose real location is inside the tree under test."""
    real, top = os.path.realpath(path), os.path.realpath(root)
    return (not os.path.islink(path)) and os.path.isfile(path) and (real == top or real.startswith(top + os.sep))


def locate(files, path):
    """Exact placement: the required path under one of Zero's placement roots. Copies elsewhere do not count."""
    return [root + path for root in ROOTS if root + path in files]


def module_names(rel):
    """Dotted names the module at rel can be imported as (every suffix of its path below a placement root)."""
    out = set()
    for root in ROOTS:
        if root and not rel.startswith(root):
            continue
        parts = rel[len(root):-3].split("/")
        if parts[-1] == "__init__":
            parts = parts[:-1]
        for i in range(len(parts)):
            out.add(".".join(parts[i:]))
    return out


def _defs(ix, rel):
    """(tree, defs) of a file, parsed ONCE, so subtree exclusion compares nodes of the same tree (B-R3-04)."""
    if rel not in ix["defs"]:
        try:
            data = read_bounded(ix["files"][rel], MAX_UNIT_BYTES)
            if data is None:
                raise ValueError("not a bounded regular file")
            tree = ast.parse(data)
            ix["defs"][rel] = (tree, _enum_tree(tree, data.splitlines(keepends=True)))
        except (SyntaxError, ValueError, OSError):
            ix["defs"][rel] = (None, {})
    return ix["defs"][rel]


def _own_use(ix, rel, qualname, leaf, receivers=None):
    """A READ use in its own module outside the definition's own subtree (recursion does not count; B-R3-04).
    receivers None: only a plain Name `leaf` counts (B-R4-06: obj.f is not a use of module-level f).
    receivers set: only Attribute `.leaf` whose receiver is one of them (self, cls, the class name, ClassName())."""
    tree, defs = _defs(ix, rel)
    if tree is None or qualname not in defs:
        return False
    inside = {id(n) for n in ast.walk(defs[qualname][2])}
    for n in ast.walk(tree):
        if id(n) in inside:
            continue
        if receivers is None:
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id == leaf:
                return True
        elif isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load) and n.attr == leaf:
            v = n.value
            if isinstance(v, ast.Call):
                v = v.func
            if isinstance(v, ast.Name) and v.id in receivers:
                return True
    return False


def _module_users(ix, rel):
    if "users" not in ix:
        ix["users"] = collections.defaultdict(set)
        for (m, _), fs in ix["sym"].items():
            ix["users"][("m", m)] |= fs
        for (k, _), pairs in ix["loadattr"].items():
            ix["users"][("f", k)] |= set(pairs)
    base = rel.rsplit("/", 1)[-1]
    out = {f for ps, f in ix["users"].get(("f", base), ()) if _names_file(ps, rel)}
    for m in module_names(rel):
        out |= ix["users"].get(("m", m), set())
    return out


def _names_file(path_str, rel):
    """A loader path names rel when it is rel's file name or a trailing part of rel's path (B-R5-05)."""
    return rel == path_str or rel.endswith("/" + path_str)


def _constructed(ix, rel, cls):
    """Names in the module assigned from ClassName(...): `result = C(...); result.m()` is a use of C.m."""
    tree, _ = _defs(ix, rel)
    out = set()
    for n in ast.walk(tree) if tree is not None else ():
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Name) \
                and n.value.func.id == cls:
            out |= {t.id for t in n.targets if isinstance(t, ast.Name)}
    return out


UNITTEST_HOOKS = {"setUp", "tearDown", "setUpClass", "tearDownClass", "asyncSetUp", "asyncTearDown"}


def connected(rel, qualname, node, index, zero_files):
    """Static reference only (F7 never claims runtime connectivity).
    Top-level function/class X of module M: another file has a resolved reference (M', X) where M' is a dotted name
      M can be imported as; or loads M by file path and reads attribute X; or M itself reads X outside X's definition.
    Method C.m: class C connected AND attribute m read somewhere (another file, or M outside m's own definition).
    Nested function: read in its own module outside its own definition. Constructors / operators: via the class.
    Scripts: named in a command (shell, Makefile, workflow run:, or an exact path in a file that runs processes).
    Tests: test_connected()."""
    ix = index
    base = rel.rsplit("/", 1)[-1]
    if qualname == "<script>":
        ex = ix["exec"]
        if base == "Makefile":
            return any(f != rel for f in ex.get("make", ()))
        return any(f != rel for t in (rel, base) for f in ex.get(t, ()))
    raw = qualname.split(".")
    quals = [re.sub(r"#\d+$", "", q) for q in raw]
    leaf, top = quals[-1], quals[0]
    if len(quals) > 1 and leaf.startswith("__") and leaf.endswith("__"):
        return connected(rel, ".".join(raw[:-1]), None, index, zero_files)
    if leaf.startswith("test") or (_is_test_class(ix, rel, raw[0], top) and (len(quals) == 1 or leaf in UNITTEST_HOOKS)):
        if test_connected(rel, quals, index):
            return True
        if len(quals) > 1:
            return False
        # an unlisted test class still counts when it is used, e.g. as the base class of tests that run
    names = module_names(rel)
    if len(quals) == 1:
        if any(f != rel for m in names for f in ix["sym"].get((m, leaf), ())):
            return True
        if any(f != rel and _names_file(ps, rel) for ps, f in ix["loadattr"].get((base, leaf), ())):
            return True
        return _own_use(ix, rel, qualname, leaf)
    tree, defs = _defs(ix, rel)
    parent = ".".join(raw[:-1])
    if isinstance(defs.get(parent, (None, None, None))[2], ast.ClassDef):
        if not connected(rel, parent, None, index, zero_files):
            return False
        cls = re.sub(r"#\d+$", "", raw[-2])
        # another file reads .leaf AND references the class (import of it, or loads its module by path)
        # another file reads .leaf AND uses the method's module (imports anything from it, or loads it by path)
        if (_module_users(ix, rel) & set(ix["attr"].get(leaf, ()))) - {rel}:
            return True
        return _own_use(ix, rel, qualname, leaf, receivers={"self", "cls", cls} | _constructed(ix, rel, cls))
    return _own_use(ix, rel, qualname, leaf)


def _is_test_class(ix, rel, raw_top, top, _depth=0):
    """Named Test* / *Test(s); or subclasses a *TestCase base, directly or through classes defined in the same module;
    or the runner manifest lists a test of this class."""
    if top.startswith("Test") or top.endswith(("Test", "Tests")):
        return True
    mod = rel.rsplit("/", 1)[-1][:-3]
    if any(i.startswith(f"{mod}.{top}.") for ids in ix["qualified"].values() for i in ids):
        return True
    defs = _defs(ix, rel)[1]
    node = defs.get(raw_top, (None, None, None))[2]
    if isinstance(node, ast.ClassDef) and _depth < 8:
        for b in node.bases:
            ch = _chain(b)
            if not ch:
                continue
            if ch[-1].endswith("TestCase"):
                return True
            if len(ch) == 1 and ch[0] in defs and ch[0] != raw_top and _is_test_class(ix, rel, ch[0], ch[0], _depth + 1):
                return True
    return False


def test_connected(rel, quals, index):
    """A test runs when (a) Zero's regression runner lists it: kit/QUALIFIED_TESTS.json maps a start directory (in the
    assembled layer1/ + kit/layer1/ tree) to unittest ids module.Class.method — a method by its exact id, a class or
    hook when any test of its class is listed; or (b) a command names the test file (shell, Makefile, workflow run:,
    or an exact path in a file that runs processes — a descriptive string does not count, B-R3-03); or (c) a
    discovering runner (unittest discover / pytest) is pointed at the test's own directory."""
    ix = index
    base = rel.rsplit("/", 1)[-1]
    mod = base[:-3]
    for root in ROOTS:
        if root and not rel.startswith(root):
            continue
        sub = rel[len(root):]
        d = sub.rsplit("/", 1)[0] if "/" in sub else ""
        ids = ix["qualified"].get(d)
        if not ids:
            continue
        if len(quals) == 1 and not quals[0][0].isupper():
            if f"{mod}.{quals[0]}" in ids:
                return True
        elif len(quals) >= 2 and quals[-1].startswith("test"):
            if f"{mod}.{quals[0]}.{quals[-1]}" in ids:
                return True
        elif any(i.startswith(f"{mod}.{quals[0]}.") for i in ids):
            return True
    dotted = rel[:-3].replace("/", ".")
    if any(f != rel for t in (rel, base, dotted) for f in ix["exec"].get(t, ())):
        return True
    parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
    return any(f != rel for f in ix["discover"].get(parent, ()))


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
        if not isinstance(r["identity"], str) or not isinstance(r["path"], str) or not isinstance(r["qualname"], str):
            raise ValueError(f"required[{i}]: identity, path and qualname must be strings")
        if r["identity"] in seen:
            raise ValueError(f"duplicate identity {r['identity']}")
        seen.add(r["identity"])
    return required


def _safe_member(p):
    return (isinstance(p, str) and bool(p) and not p.startswith("/") and "\\" not in p and "\x00" not in p
            and all(seg not in ("", ".", "..", ".git") for seg in p.split("/")))


def validate_packages(packages, required):
    """HG-2026-12-25-P1. Schema of PACKAGES.json and its consistency with the register. Returns
    {location prefix: (name, {member path: sha256})}. Every package location the register names must be listed,
    every listed location must be one the register names, and every register artifact inside a package must be the
    listed member with the register's SHA-256: an index that contradicts the register is invalid input."""
    if not isinstance(packages, dict) or packages.get("schema") != PACKAGES_SCHEMA or \
            packages.get("root") != PACKAGE_ROOT or not isinstance(packages.get("packages"), list):
        raise ValueError("package index: schema, root and a packages list are required")
    by_loc, names = {}, set()
    for i, p in enumerate(packages["packages"]):
        if not isinstance(p, dict) or not isinstance(p.get("name"), str) or not PACKAGE_NAME_RE.match(p["name"]):
            raise ValueError(f"package index [{i}]: missing or disallowed name")
        if p["name"] in names:
            raise ValueError(f"package index: duplicate package name {p['name']!r}")
        names.add(p["name"])
        loc = p.get("location")
        if not isinstance(loc, str) or not loc or loc in by_loc:
            raise ValueError(f"package {p['name']!r}: missing or duplicate location")
        if not isinstance(p.get("zip_sha256"), str) or not HEX64.match(p["zip_sha256"]):
            raise ValueError(f"package {p['name']!r}: zip_sha256 must be 64 lowercase hex digits")
        mem, ms = {}, p.get("members")
        if not isinstance(ms, list) or not ms:
            raise ValueError(f"package {p['name']!r}: members must be a non-empty list")
        for m in ms:
            if not isinstance(m, dict) or not _safe_member(m.get("path")) or \
                    not isinstance(m.get("sha256"), str) or not HEX64.match(m["sha256"]) or \
                    not isinstance(m.get("size"), int) or isinstance(m.get("size"), bool) or m["size"] < 0 or \
                    not isinstance(m.get("executable"), bool):
                raise ValueError(f"package {p['name']!r}: malformed member {str(m)[:80]}")
            if m["path"] in mem:
                raise ValueError(f"package {p['name']!r}: duplicate member {m['path']!r}")
            mem[m["path"]] = (m["sha256"], m.get("executable"))     # validated as a bool above
        folders = {"/".join(k.split("/")[:j]) for k in mem for j in range(1, k.count("/") + 1)}
        if folders & set(mem):
            raise ValueError(f"package {p['name']!r}: a member path is also a folder")
        by_loc[loc] = (p["name"], mem)
    named = set()
    for r in required:
        loc = r.get("central_location") or ""
        if "!" not in loc:
            continue
        prefix, member = loc.rsplit("!", 1)
        named.add(prefix)
        if prefix not in by_loc:
            raise ValueError(f"package index lacks the package of {r['identity']} ({prefix[-80:]})")
        mem = by_loc[prefix][1]
        if member not in mem:
            raise ValueError(f"package index: {r['identity']} names member {member!r}, not listed for "
                             f"{by_loc[prefix][0]!r}")
        if r["artifact"] and r["body_sha256"] and mem[member][0] != r["body_sha256"]:
            raise ValueError(f"package index contradicts the register for {r['identity']}")
    extra = sorted(set(by_loc) - named)
    if extra:
        raise ValueError(f"package index lists {len(extra)} location(s) the register does not name, e.g. {extra[0][-80:]}")
    return by_loc


def package_check(zero, index):
    """HG-2026-12-25-P1: every folder under kit/layer1/packages/ is a listed package and is COMPLETE and EXACT —
    every member present as a regular file with its SHA-256 and its executable bit as in its ZIP (Git keeps only
    that bit of a file's mode), nothing else (no extra file, no symlink to a file or a folder, no special file).
    Returns (names present, failures)."""
    fails, present = [], []
    top = os.path.join(zero, PACKAGE_ROOT.rstrip("/"))
    for part in ("kit", "kit/layer1", PACKAGE_ROOT.rstrip("/")):
        q = os.path.join(zero, part)
        if os.path.islink(q):
            return present, [f"{part} is a symbolic link"]
    if not os.path.lexists(top):
        return present, fails
    if not os.path.isdir(top):
        return present, [f"{PACKAGE_ROOT} is not a folder"]
    names = {} if index is None else {n: mem for n, mem in index.values()}
    for entry in sorted(os.listdir(top)):
        p = os.path.join(top, entry)
        if os.path.islink(p) or not os.path.isdir(p):
            fails.append(f"{PACKAGE_ROOT}{entry}: not a package folder (a file or a link)")
            continue
        if entry not in names:
            fails.append(f"{PACKAGE_ROOT}{entry}: not a listed package" + ("" if index is not None else
                         " (no package index)"))
            continue
        present.append(entry)
        want, seen = names[entry], set()
        for d, dirs, fs in os.walk(p):
            for x in list(dirs):
                if os.path.islink(os.path.join(d, x)):
                    fails.append(f"{PACKAGE_ROOT}{entry}/{os.path.relpath(os.path.join(d, x), p)}: symbolic link")
                    dirs.remove(x)
            for x in fs:
                q = os.path.join(d, x)
                rel = os.path.relpath(q, p).replace(os.sep, "/")
                st = os.lstat(q)
                if not stat.S_ISREG(st.st_mode):
                    fails.append(f"{PACKAGE_ROOT}{entry}/{rel}: not a regular file")
                    continue
                if rel not in want:
                    fails.append(f"{PACKAGE_ROOT}{entry}/{rel}: not a member of the package")
                    continue
                seen.add(rel)
                h = hashlib.sha256()
                with open(q, "rb") as fh:
                    for chunk in iter(lambda: fh.read(1 << 20), b""):
                        h.update(chunk)
                if h.hexdigest() != want[rel][0]:
                    fails.append(f"{PACKAGE_ROOT}{entry}/{rel}: differs from Central")
                elif bool(st.st_mode & 0o100) != want[rel][1]:
                    fails.append(f"{PACKAGE_ROOT}{entry}/{rel}: executable bit is "
                                 f"{'set' if st.st_mode & 0o100 else 'not set'}; in its ZIP it is "
                                 f"{'set' if want[rel][1] else 'not set'}")
        for rel in sorted(set(want) - seen):
            fails.append(f"{PACKAGE_ROOT}{entry}/{rel}: missing")
    return present, fails


def _exec_ok(files, hits):
    """B-R4-01 with HG-2026-12-25-P1: ZIP members carry no git mode, so package-folder copies are not judged for the
    executable bit; an executable unit still needs at least one flat placement, and every flat copy must be
    executable."""
    flat = [h for h in hits if not h.startswith(PACKAGE_ROOT)]
    return bool(flat) and all(os.access(files[h], os.X_OK) for h in flat)


def placements_of(required, rulings, excluded=()):
    """identity -> the one path a ruling says the artifact is judged at (HG-2026-12-29-P1 and -P2). Only two corrections can
    be written: the location that the frozen register itself records for the artifact, and the register's own path in other
    letter case. So a ruling cannot accept a copy anywhere else, and the content is judged by the same hash as before."""
    known, found = {r["identity"]: r for r in required}, {}
    owned = collections.defaultdict(set)                        # path, letter case ignored -> the paths requirements stand at
    for r in required:
        owned[r["path"].casefold()].add(r["path"])
    for rid in sorted(rulings or {}):
        if "placements" not in rulings[rid]:                    # absent is fine; present as null is malformed
            continue
        given = rulings[rid]["placements"]
        if not isinstance(given, dict):
            raise ValueError(f"ruling {rid}: placements must be an object")
        for ident, path in given.items():
            r = known.get(ident)
            if r is None or not r["artifact"]:
                raise ValueError(f"ruling {rid}: placements: not a required artifact: {ident}")
            if not isinstance(path, str) or not path or path != os.path.normpath(path) or path.startswith("/") or path.split("/")[0] == "..":
                raise ValueError(f"ruling {rid}: placements: not a plain relative path: {path!r}")
            if path == r["path"] or not (path == r.get("central_location") or path.casefold() == r["path"].casefold()):
                raise ValueError(f"ruling {rid}: placements: {ident} may only move to its recorded Central location or to its "
                                 f"own path in other letter case, not to {path!r}")
            if ident in found or ident in excluded:
                raise ValueError(f"ruling {rid}: placements: {ident} is already placed or excluded by a ruling")
            clash = [i for i, p in found.items() if p.casefold() == path.casefold()] + \
                    sorted(owned[path.casefold()] - {r["path"]})
            if clash:                                           # one file never answers for two requirements
                raise ValueError(f"ruling {rid}: placements: {path!r} already belongs to {clash[0]}")
            found[ident] = path
    return found


def own_places(r, packages):
    """Every place of the package index that has the requirement's path: at the top of a package, or inside its one top folder.
    <package name>/<member path>"""
    out = set()
    for p in packages["packages"]:
        tops = {m["path"].split("/")[0] for m in p["members"]}
        for m in p["members"]:
            if m["path"] == r["path"] or len(tops) == 1 and m["path"] == next(iter(tops)) + "/" + r["path"]:
                out.add(f"{p['name']}/{m['path']}")
    return out


def in_packages_of(required, rulings, taken, excluded, packages):
    """Identities that a ruling (field `in_packages`) judges in their packages: files of one name in several Central packages. The
    register has no package name in its paths, so it took them for versions of one file. Returns {identity: {place: (word, of)}}.
    The ruling accounts for EVERY place of that path in the package index, by one of five words:
      version <SHA-256>       one of the register's versions of this identity. Each version needs at least one place
      requirement <identity>  another requirement, which the register records at exactly this place
      excluded <identity>     the same, for a requirement that a Human Gate ruling excludes
      copy <identity>         the register records nothing at this place. The bytes are those of a requirement recorded elsewhere
      unregistered <SHA-256>  the register records nothing at this place, and no requirement has these bytes
    The same bytes do not make an owner (B-PR42-R1-01): two requirements can have them, so the recorded place decides. The last two
    words name gaps in the register: they stay reported as open and are never settled here.
    What the ruling says is checked against the register here. gate() proves each word against the bytes in Zero."""
    known, found = {r["identity"]: r for r in required}, {}
    at = collections.defaultdict(set)                           # (is it a file, recorded Central location) -> identities
    for r in required:
        at[r["artifact"], r.get("central_location")].add(r["identity"])
    for rid in sorted(rulings):
        if "in_packages" not in rulings[rid]:                   # absent is fine; present as null is malformed
            continue
        given = rulings[rid]["in_packages"]
        if not isinstance(given, dict) or not given or not all(
                isinstance(v, dict) and all(isinstance(d, str) for d in v.values()) for v in given.values()):
            raise ValueError(f"ruling {rid}: in_packages must map identities to objects of places and dispositions, and not be empty")
        if packages is None:
            raise ValueError(f"ruling {rid}: in_packages needs the package index")
        for ident, places in given.items():
            r, bad = known.get(ident), f"ruling {rid}: in_packages: {ident}"
            if r is None or len(r.get("ambiguous_candidates") or []) < 2:
                raise ValueError(f"{bad} is not a requirement with several versions")
            if not (r["artifact"] or r["qualname"] == "<module>"):  # a function needs a reference too, which is not judged here
                raise ValueError(f"{bad} is neither a file nor module-level code")
            if r.get("executable"):                             # HG-2026-12-25-P1 judges that bit on loose copies only
                raise ValueError(f"{bad} must be executable, which a package copy cannot show")
            if ident in found or ident in taken:
                raise ValueError(f"{bad} is already decided by a ruling")
            gap = own_places(r, packages) ^ set(places)
            if gap:
                raise ValueError(f"{bad}: a place without a disposition, or a disposition without a place: {sorted(gap)[0]}")
            said = {p: tuple((d + " ").split(" ", 1)) for p, d in places.items()}
            said = {p: (w, of.removesuffix(" ")) for p, (w, of) in said.items()}
            zips = {p["name"]: p["location"] for p in packages["packages"]}
            for p, (word, of) in said.items():
                name, member = p.split("/", 1)
                here = at[r["artifact"], zips[name] + "!" + member] - {ident}
                if not (word == "version" and of in r["ambiguous_candidates"]
                        or word == "requirement" and of in known and of not in excluded
                        or word == "excluded" and of in excluded
                        or word == "copy" and of in known and of != ident
                        or word == "unregistered" and HEX64.fullmatch(of)):
                    raise ValueError(f"{bad}: {p}: not a disposition: {places[p]!r}")
                if word in ("requirement", "excluded") and of not in here:
                    raise ValueError(f"{bad}: {p}: the register does not record {of} at this place")
                if word in ("version", "copy", "unregistered") and here:
                    raise ValueError(f"{bad}: {p}: the register records {min(here)} at this place")
            if {of for word, of in said.values() if word == "version"} != set(r["ambiguous_candidates"]):
                raise ValueError(f"{bad}: a version of the register has no place")
            found[ident] = said
    return found


def strict_json(path):
    """A governing JSON file. A key written twice in one object is refused: JSON would silently keep only the last."""
    def once(pairs):
        d = dict(pairs)
        if len(d) != len(pairs):
            twice = next(k for k, n in collections.Counter(k for k, _ in pairs).items() if n > 1)
            raise ValueError(f"{os.path.basename(path)}: the key {twice!r} is written twice in one object")
        return d
    with open(path, encoding="utf-8") as f:
        return json.load(f, object_pairs_hook=once)


def gate(required, exclusions, rulings, zero, packages=None):
    required = validate_required(required)
    pindex = validate_packages(packages, required) if packages is not None else None
    if rulings is None:
        rulings = {}
    if exclusions is None:
        exclusions = []
    if not isinstance(rulings, dict) or not all(isinstance(v, dict) for v in rulings.values()):
        raise ValueError("rulings must be an object of ruling objects")
    if not isinstance(exclusions, list) or not all(isinstance(e, dict) and isinstance(e.get("identity"), str) for e in exclusions):
        raise ValueError("exclusions must be a list of objects with a string identity")
    known, ruled_out = {r["identity"] for r in required}, collections.defaultdict(set)
    for e in exclusions:
        ruled_out[e["identity"]].add(e.get("ruling_id"))
    vrul = {}                                                   # identity -> (ruling id, authorized body) by ruling
    for rid in sorted(rulings):
        # C-PR32-01: a field that is absent asks for nothing. A field that is present must say what it asks for: a null or
        # empty value was read as "absent", and the check that the ruling wanted was dropped without a word.
        for field in sorted(set(rulings[rid]) - RULING_FIELDS):  # a misspelt field would be ignored, and its check dropped with it
            raise ValueError(f"ruling {rid}: no rule reads the field {field!r}")
        covers = rulings[rid].get("covers", [])
        if not isinstance(covers, list) or not all(isinstance(x, str) for x in covers):
            raise ValueError(f"ruling {rid}: covers must be a list of identities")
        keep = rulings[rid].get("keep_paths", {})
        if not isinstance(keep, dict) or not all(
                isinstance(k, str) and isinstance(v, list) and v and all(isinstance(x, str) and x for x in v) for k, v in keep.items()):
            raise ValueError(f"ruling {rid}: keep_paths must map identities to lists of paths")
        for ident in keep:                                      # a kept file is looked for only through its own exclusion
            if ident not in known:
                raise ValueError(f"ruling {rid}: keep_paths names an identity that nothing requires: {ident}")
            if ident in ruled_out and rid not in ruled_out[ident]:
                raise ValueError(f"ruling {rid}: keep_paths names {ident}, which is excluded by another ruling, "
                                 "so the kept file would not be looked for")
        exact = rulings[rid].get("keep_exact", {})              # B-THE47-01: the forms in which a kept file may stand
        if not isinstance(exact, dict) or not all(isinstance(v, dict) and v and all(
                isinstance(f, list) and f and all(isinstance(x, str) and FORM.fullmatch(x) for x in f) and len(set(f)) == len(f) for f in v.values()) for v in exact.values()):
            raise ValueError(f"ruling {rid}: keep_exact must map identities to objects of paths, each with a list of "
                             "'<SHA-256> 100644' or '<SHA-256> 100755'")
        for ident, forms in exact.items():
            if set(forms) != set(keep.get(ident, [])):
                raise ValueError(f"ruling {rid}: keep_exact must name exactly the files that keep_paths keeps for {ident}")
        versions = rulings[rid].get("versions", {})
        if not isinstance(versions, dict) or not all(isinstance(b, str) and HEX64.fullmatch(b) for b in versions.values()):
            raise ValueError(f"ruling {rid}: versions must be an object of identities and SHA-256 values")
        for ident, body in versions.items():
            if ident in vrul and vrul[ident][1] != body:      # rev 8: never decided by JSON order
                raise ValueError(f"conflicting version rulings for {ident}: {vrul[ident][0]} and {rid}")
            vrul[ident] = (rid, body)
    out = {e["identity"] for e in exclusions}
    place = placements_of(required, rulings, out)
    inpk = in_packages_of(required, rulings, {*vrul, *place, *out}, out, packages)
    whose, gaps = collections.defaultdict(set), []              # (is it a file, SHA-256) -> the requirements that have it
    for r in required:
        for h in [vrul[r["identity"]][1]] if r["identity"] in vrul else r.get("ambiguous_candidates") or [r["body_sha256"]]:
            whose[r["artifact"], h].add(r["identity"])
    index = scan_zero(zero)                                     # inputs are validated before the tree is read
    files = index["files"]
    unit_cache, body_index, file_index = {}, collections.defaultdict(set), collections.defaultdict(set)

    def get_units(rel):
        if rel not in unit_cache:
            unit_cache[rel] = units(files[rel])[0]
        return unit_cache[rel]

    for rel, p in files.items():
        if is_code(rel) and regular(p):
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
            data = read_bounded(files[rel], MAX_UNIT_BYTES)
            file_sha[rel] = sha(data) if data is not None else "UNREADABLE:not-a-bounded-regular-file"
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
            else:                                               # PR-02: a ruled file must stand at its ruled path
                gone = [p for p in rl.get("keep_paths", {}).get(ident, [])
                        if p not in files or not _regular_inside(files[p], zero)]
                if gone:
                    fail(4, r, f"excluded by ruling {e.get('ruling_id')}, but the file the ruling keeps is missing or "
                               "not a regular file: " + ", ".join(gone), [f"{p}:kept_file_present=False" for p in gone])
                    continue
                stands = {p: f"{fsha(p)} {'100755' if os.stat(files[p]).st_mode & 0o100 else '100644'}"
                          for p in rl.get("keep_exact", {}).get(ident, {})}
                other = [f"{p}={form}" for p, form in stands.items() if form not in rl["keep_exact"][ident][p]]
                if other:
                    fail(3, r, f"excluded by ruling {e.get('ruling_id')}, but a file that the ruling keeps is not in a form that it names", other)
            continue
        if ident in vrul:                                       # Human Gate version ruling (e.g. HG R2)
            r = {**r, "body_sha256": vrul[ident][1], "ambiguous_candidates": None}
        if ident in place:                                      # judged there and nowhere else, by the same hash
            r = {**r, "path": place[ident]}
        hits = locate(files, r["path"])
        loc = r.get("central_location") or ""
        if pindex is not None and "!" in loc and ident not in vrul and ident not in place:
            # HG-2026-12-25-P1: the copy in its own package folder. Not for an identity with a Human Gate version
            # ruling: its recorded package holds a different historical version, and the ruling decides.
            prefix, member = loc.rsplit("!", 1)
            pk = pindex.get(prefix)                         # validate_packages is the one guard for completeness
            pp = PACKAGE_ROOT + pk[0] + "/" + member if pk else None
            if pp in files:
                hits = hits + [pp]
        kind = r["kind"]
        amb = r.get("ambiguous_candidates")
        dirlinks = [root + r["path"] for root in ROOTS if root + r["path"] not in files
                    and os.path.islink(os.path.join(zero, root + r["path"]))]
        if dirlinks:                                            # PR-12 qualification Q31: a link to a folder at a
            fail(3, r, "placed copy is a symbolic link to a folder", [f"{h}:regular_file=False" for h in dirlinks])
            continue                                            # placement path is never "no copy"
        odd = [h for h in hits if not _regular_inside(files[h], zero)]
        if odd:                                                 # B-R5-01: Central has no symlinks
            fail(3, r, "placed copy is not a regular file inside the repository (symlink or outside object)",
                 [f"{h}:regular_file=False" for h in odd])
            continue
        if ident in inpk:                                       # each word of the ruling, proven on the bytes that stand there
            wrong = [f"{h}=outside the packages" for h in locate(files, r["path"])]
            for p, (word, of) in sorted(inpk[ident].items()):
                h = PACKAGE_ROOT + p
                have = "ABSENT" if h not in files else fsha(h) if r["artifact"] else (get_units(h).get("<module>") or ["ABSENT"])[0]
                owners = whose[r["artifact"], have]
                if not (have == of and (word == "version" or not owners) if word in ("version", "unregistered") else of in owners):
                    wrong.append(f"{h}={have}")
                elif word in ("copy", "unregistered"):
                    gaps.append(h + (f" (the bytes of {of})" if word == "copy" else ""))
            if wrong:
                fail(3, r, "a package copy is not what the ruling calls it, or a copy stands outside the packages", wrong)
            continue
        if r["artifact"]:
            ev = [f"{h}={fsha(h)}" for h in hits]
            if not hits:
                elsewhere = [rel for rel in files if rel.rsplit("/", 1)[-1] == r["path"].rsplit("/", 1)[-1]
                             and fsha(rel) == r["body_sha256"]]
                if elsewhere:
                    fail(6, r, "artifact found only outside its placement: " + ";".join(sorted(elsewhere))[:300], elsewhere)
                else:
                    fail(8 if kind in ("contract", "schema") else 4, r, "artifact absent", [])
            elif r.get("executable") and not _exec_ok(files, hits):
                fail(3, r, "executable permission lost on a placed copy (Central mode 100755)",
                     ev + [f"{h}:executable={os.access(files[h], os.X_OK)}" for h in hits])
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
        if r.get("executable") and not _exec_ok(files, [h for h, _ in present]):
            fail(3, r, "executable permission lost on a placed copy (Central mode 100755)",
                 ev + [f"{h}:executable={os.access(files[h], os.X_OK)}" for h, _ in present])
            continue
        if r["qualname"] == "<module>":
            continue                                            # module-level code: placement + version only
        if not any(connected(h, r["qualname"], u[2], index, files) for h, u in present):
            fail(7, r, "no static reference found (comments excluded); runtime connectivity not verified", ev)
    by = collections.Counter(f["class"] for f in fails)
    present, pfails = package_check(zero, pindex)
    return {"result": "PASS" if not fails and not pfails else "FAIL", "required": len(required),
            "by_class": {c: by.get(c, 0) for c in CLASSES}, "failures": fails,
            "packages": {"index": pindex is not None, "present": present, "failures": pfails},
            **({"unregistered": sorted(gaps)} if gaps else {})}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--required", required=True)
    ap.add_argument("--exclusions")
    ap.add_argument("--rulings")
    ap.add_argument("--zero", required=True)
    ap.add_argument("--packages")
    a = ap.parse_args()
    load = lambda p, d: strict_json(p) if p else d
    try:
        rep = gate(load(a.required, None), load(a.exclusions, []), load(a.rulings, {}), a.zero,
                   load(a.packages, None))
    except ValueError as e:
        print(f"INVALID INPUT: {e}", file=sys.stderr); sys.exit(2)
    json.dump(rep, sys.stdout, indent=1)
    print()
    sys.exit(0 if rep["result"] == "PASS" else 1)
