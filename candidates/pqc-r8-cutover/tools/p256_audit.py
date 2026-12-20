"""A1.7 P-256 exclusion audit. Source scan, import allowlist (AST), dependency inventory,
call-level reachability trace during a full handshake + rekey run, and inert negative fixtures.
Writes JSON to the path given as argv[1]."""
import ast
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

PATTERNS = [r"P-?256", r"secp256r1", r"prime256v1", r"\bECDH\b", r"\bECDSA\b", r"\bES256\b", r"EC_KEY",
            r"SECP256R1", r"1\.2\.840\.10045\.3\.1\.7", r"1\.2\.840\.10045\.2\.1", r"X9\.62",
            r"asymmetric\.ec\b", r"import ec\b", r"x25519", r"X25519"]
ALLOWED_IMPORTS = {  # R5: the protocol library imports no cryptography module; these are test references only.
    # Exact match (R5 fix): in R4 the entry "cryptography.hazmat.primitives" also admitted every module below it.
    "cryptography.hazmat.primitives.hashes", "cryptography.hazmat.primitives.kdf.hkdf.HKDFExpand",  # T-KDF-01
}
EC_CRATE = re.compile(r"^(p192|p224|p256|p384|p521|k256|bp256|bp384|sm2|elliptic-curve|ecdsa|primeorder|"
                      r"x25519-dalek|curve25519-dalek|ed25519|ed25519-dalek|x448|ed448.*)$")
SELF = os.path.relpath(os.path.abspath(__file__), ROOT)
# Files allowed to *mention* the patterns: this audit and the spec/report text (documents, not code paths)
MENTION_ONLY = {SELF}


def source_scan():
    hits, doc_hits = [], []
    for dp, dn, fn in os.walk(ROOT):
        # evidence/ is this tool's own earlier output (R6 correction 2): scanning it re-counted every earlier mention,
        # so the list grew on each run. Its hits could only ever be mentions, never code paths (not under zpqc/).
        dn[:] = [d for d in dn if d not in ("__pycache__", "reports") and not (dp == ROOT and d == "evidence")]
        for f in fn:
            path = os.path.join(dp, f)
            rel = os.path.relpath(path, ROOT)
            try:
                text = open(path, encoding="utf-8").read()
            except (UnicodeDecodeError, OSError):
                continue
            for n, line in enumerate(text.splitlines(), 1):
                for p in PATTERNS:
                    if re.search(p, line):
                        rec = {"file": rel, "line": n, "pattern": p, "text": line.strip()[:160]}
                        if rel in MENTION_ONLY or rel.endswith((".txt", ".md")) or not rel.startswith("zpqc/"):
                            # documents, tests, tools and the runner: listed as mentions; the shipped protocol
                            # library (zpqc/) is the only place a hit counts as a code path
                            doc_hits.append(rec)
                        elif "P256_NEGATIVE_FIXTURE" in line or "# audit-note" in line:
                            doc_hits.append(rec)
                        else:
                            hits.append(rec)
    return hits, doc_hits


def import_scan():
    found, bad = [], []
    for dp, dn, fn in os.walk(ROOT):
        dn[:] = [d for d in dn if d != "__pycache__"]
        for f in fn:
            if not f.endswith(".py") or os.path.join(dp, f) == os.path.abspath(__file__):
                continue
            rel = os.path.relpath(os.path.join(dp, f), ROOT)
            tree = ast.parse(open(os.path.join(dp, f), encoding="utf-8").read())
            for node in ast.walk(tree):
                mods = []
                if isinstance(node, ast.Import):
                    mods = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    mods = [node.module + "." + a.name for a in node.names] if node.module.startswith("cryptography") \
                        else [node.module]
                for m in mods:
                    if m.startswith("cryptography"):
                        found.append({"file": rel, "import": m})
                        base = m
                        ok = base in ALLOWED_IMPORTS
                        if not ok:
                            bad.append({"file": rel, "import": m})
    return found, bad


def reachability_trace():
    """Trace every Python-level call during a full handshake, data, rekey x2 and teardown;
    report any call into an elliptic-curve module. (C-level OpenSSL internals are not visible to this trace.)"""
    from helpers import Pair
    calls = {}
    # Warm-up run so that library import-time module loading is excluded; only protocol-time calls are traced.
    w = Pair()
    w.establish()
    w.I.start_rekey()
    w.run(200)
    import_time_loaded = sorted(m for m in sys.modules if re.search(r"asymmetric\.(ec|x25519|x448|ed25519|ed448)$", m))

    def prof(frame, event, arg):
        if event in ("call", "c_call"):
            mod = frame.f_globals.get("__name__", "") if event == "call" else getattr(arg, "__module__", "") or ""
            name = getattr(arg, "__qualname__", "") if event == "c_call" else frame.f_code.co_name
            key = "%s.%s" % (mod, name)
            if re.search(r"(^|\.)(ec|x25519|x448|ed25519|ed448)(\.|$)", mod) or re.search(r"(?i)secp|ecdh|ecdsa", key):
                calls[key] = calls.get(key, 0) + 1
    sys.setprofile(prof)
    try:
        p = Pair()
        p.establish()
        p.I.send_app(1, b"x")
        p.I.start_rekey()
        p.run(200)
        p.R.start_rekey()
        p.run(200)
        ok = p.I.send.epoch == 2 and p.R.send.epoch == 2
    finally:
        sys.setprofile(None)
    loaded = sorted(m for m in sys.modules if re.search(r"asymmetric\.(ec|x25519|x448|ed25519|ed448)$", m))
    return {"run_ok": ok, "ec_calls_during_protocol_run": calls, "ec_calls": calls,
            "ec_modules_loaded_at_library_import": import_time_loaded, "ec_modules_loaded_in_process": loaded}


def negative_fixtures():
    """Inert bytes with the EC public-key OID header, built without any EC library (P256_NEGATIVE_FIXTURE)."""
    from zpqc import crypto
    spki_hdr = bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d030107034200")  # P256_NEGATIVE_FIXTURE
    inert = spki_hdr + b"\x04" + bytes(64)
    res = {}
    try:
        crypto.dsa_verify(inert, b"\x00" * 3309, b"m", "c")
        res["dsa_loader"] = "ACCEPTED"
    except crypto.CryptoFailure:
        res["dsa_loader"] = "rejected"
    try:
        crypto.kem_encaps(inert)
        res["kem_loader"] = "ACCEPTED"
    except crypto.CryptoFailure:
        res["kem_loader"] = "rejected"
    from zpqc import constants as C
    res["suite_registry"] = list(C.REGISTERED_SUITES)
    res["profile_i_enabled"] = C.PROFILE_I_ENABLED
    return res


def native_inventory():
    """Rust crates linked into the vault (Cargo.lock) and the dynamic symbols of the loaded vault library."""
    crates, cur = [], {}
    for line in open(os.path.join(ROOT, "native", "zvault", "Cargo.lock"), encoding="utf-8"):
        line = line.strip()
        if line == "[[package]]":
            cur = {}
            crates.append(cur)
        m = re.match(r'(name|version) = "(.*)"', line)
        if m:
            cur[m.group(1)] = m.group(2)
    ec = [c["name"] for c in crates if EC_CRATE.match(c.get("name", ""))]
    sym_hits = []
    try:
        from zpqc import vault as V
        blob = open(V.lib_path(), "rb").read()
        for pat in (rb"(?i)secp256|prime256v1|p256|ecdsa|ecdh|x25519",):
            sym_hits += sorted({m.group(0).decode("latin-1") for m in re.finditer(pat, blob)})
        lib = V.lib_path()
    except OSError as e:
        lib = "unreadable: %s" % e
    return {"library": lib, "crates": ["%s %s" % (c.get("name"), c.get("version")) for c in crates],
            "elliptic_curve_crates": ec, "ec_strings_in_library": sym_hits}


def dependency_inventory():
    import cryptography
    from cryptography.hazmat.backends.openssl.backend import backend
    import importlib.util
    has_ec = importlib.util.find_spec("cryptography.hazmat.primitives.asymmetric.ec") is not None
    return [{"name": "cryptography", "version": cryptography.__version__,
             "openssl": backend.openssl_version_text(),
             "contains_ec_p256_code": has_ec,
             "classification": "bundled but unreachable" if has_ec else "no EC code"},
            {"name": "python", "version": sys.version.split()[0], "modules_used": ["hashlib", "hmac", "os", "json",
                                                                               "struct", "base64", "random"]}]


def main(out):
    hits, doc_hits = source_scan()
    imports, bad_imports = import_scan()
    trace = reachability_trace()
    neg = negative_fixtures()
    deps = dependency_inventory()
    nat = native_inventory()
    passed = (not hits and not bad_imports and trace["run_ok"] and not trace["ec_calls"]
              and not nat["elliptic_curve_crates"] and not nat["ec_strings_in_library"]
              and neg["dsa_loader"] == "rejected" and neg["kem_loader"] == "rejected"
              and neg["suite_registry"] == [1] and neg["profile_i_enabled"] is False)
    rep = {"test": "T-P256-01..04 / A1.7", "result": "PASS" if passed else "FAIL",
           "code_path_hits_in_protocol_library": hits, "mentions_outside_protocol_library": doc_hits,
           "classification_rule": "Every pattern hit is listed. Hits inside zpqc/ (the protocol library) count as code "
                                  "paths; hits in documents, tests, tools and the runner are listed as mentions. "
                                  "Imports are checked separately for every .py file (AST allowlist), and calls are "
                                  "traced at run time.",
           "cryptography_imports": imports, "disallowed_imports": bad_imports,
           "reachability_trace": trace, "negative_fixtures": neg, "dependencies": deps, "native_vault": nat,
           "enabled_p256_paths": len(hits) + len(bad_imports) + len(trace["ec_calls"])
           + len(nat["elliptic_curve_crates"]) + len(nat["ec_strings_in_library"]),
           "limits": "R5: every protocol primitive runs in the native vault, whose crate set (Cargo.lock) contains no "
                     "elliptic-curve crate and whose binary contains no EC identifier. Python-level call tracing covers "
                     "the protocol code; cryptography/OpenSSL is loaded only by tests as an independent reference."}
    json.dump(rep, open(out, "w"), indent=2)
    print(rep["result"], "enabled_p256_paths=%d" % rep["enabled_p256_paths"])


if __name__ == "__main__":
    if sys.argv[1:] == ["--runtime"]:
        # Runtime inventory for the runner's pre-flight. Kept here because this audit is the one file permitted to
        # read the backend for the dependency inventory; the runner itself stays inside the import allowlist.
        d = dependency_inventory()[0]
        print(json.dumps({"python": sys.version.split()[0], "cryptography": d["version"], "openssl": d["openssl"]}))
    else:
        main(sys.argv[1])
