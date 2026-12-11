"""FIPS 203 / FIPS 204 known-answer tests against NIST ACVP vectors (ML-KEM-768, ML-DSA-65), run through the R5
native vault (test-export build of native/zvault, same crates and same Cargo.lock as production). Where the protocol
has a code path, the KAT goes through that same Rust function: seed keygen, encapsulation with m, decapsulation,
external/pure signing and verification. Usage: acvp_kat.py <vectors_dir or ''> <out.json>

Vectors are read from <vectors_dir>/<set>/internalProjection.json and must match the pinned SHA-256 values below;
any mismatch is a FAIL. Every test in a 768/65 group is either run (pass/fail) or counted as not runnable with a stated
reason, and per set run + not_runnable must equal the number of vectors (each vector counted once). A group shape
this tool does not recognise is a FAIL, never a silent skip. For sigGen, "expected signature verifies under pk" is a
separate cross-check, reported apart from the vector counts (B-R4-01)."""
import ctypes
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from zpqc import vault as V  # noqa: E402

SOURCE = "usnistgov/ACVP-Server @ c719d09ba78c58c8a2083f0967c23fafb2e088bc (gen-val/json-files)"
PINNED = {  # set name -> SHA-256 of internalProjection.json
    "ML-KEM-keyGen-FIPS203": "1708c2d54d17a53577cd56694c002ef7a6687baaf05d567a077fee770a56d713",
    "ML-KEM-encapDecap-FIPS203": "42d4cf0816c9998fd43259ffd28773944be096a94dff2140346fa3f6de75f055",
    "ML-DSA-keyGen-FIPS204": "d4f2771fcb883f8cb77503b6e10416b0e2d4f7c20f5cd4998fa387a3b8ac9c8c",
    "ML-DSA-sigGen-FIPS204": "ba88872cab864233a00a440bd8702fc6592ab28c46f556d608c82e36a6b0d3b6",
    "ML-DSA-sigVer-FIPS204": "4854f7925098fab1a5d934ad9d18c7173588257fded326749977630d5fe9173a",
}
HASH_OID_TAIL = {  # 2.16.840.1.101.3.4.2.x, DER 06 09 60 86 48 01 65 03 04 02 x
    "SHA2-256": 1, "SHA2-384": 2, "SHA2-512": 3, "SHA2-224": 4, "SHA2-512/224": 5, "SHA2-512/256": 6,
    "SHA3-224": 7, "SHA3-256": 8, "SHA3-384": 9, "SHA3-512": 10, "SHAKE-128": 11, "SHAKE-256": 12,
}
HASHLIB = {"SHA2-256": "sha256", "SHA2-384": "sha384", "SHA2-512": "sha512", "SHA2-224": "sha224",
           "SHA2-512/224": "sha512_224", "SHA2-512/256": "sha512_256", "SHA3-224": "sha3_224",
           "SHA3-256": "sha3_256", "SHA3-384": "sha3_384", "SHA3-512": "sha3_512"}


def ph(alg, m):
    if alg == "SHAKE-128":
        return hashlib.shake_128(m).digest(32)
    if alg == "SHAKE-256":
        return hashlib.shake_256(m).digest(64)
    return hashlib.new(HASHLIB[alg], m).digest()


_P, _Z = ctypes.c_char_p, ctypes.c_size_t
_KAT = {"zv_kat_kem_keygen": [_P, _P, _P, _P], "zv_kat_kem_encaps": [_P, _Z, _P, _P, _P],
        "zv_kat_kem_decaps": [_P, _Z, _P, _Z, _P], "zv_kat_kem_dk_check": [_P, _Z], "zv_kat_kem_ek_check": [_P, _Z],
        "zv_kat_dsa_keygen": [_P, _P, _P], "zv_kat_dsa_sign_ctx": [_P, _Z, _P, _Z, _P, _Z, _P, _P],
        "zv_kat_dsa_sign_internal": [_P, _Z, _P, _Z, _P, _P], "zv_kat_dsa_sign_mu": [_P, _Z, _P, _P, _P],
        "zv_kat_dsa_verify_ctx": [_P, _Z, _P, _Z, _P, _Z, _P, _Z], "zv_kat_dsa_verify_internal": [_P, _Z, _P, _Z, _P, _Z],
        "zv_kat_dsa_verify_mu": [_P, _Z, _P, _Z, _P]}


def kat_lib():
    L = V.lib()
    for n, a in _KAT.items():
        f = getattr(L, n)  # AttributeError: not the test-export build
        f.argtypes, f.restype = a, ctypes.c_int32
    return L


def B(t, k):
    return bytes.fromhex(t[k])


def buf(n):
    return ctypes.create_string_buffer(n)


def m_prime(g, t):
    """FIPS 204 M' for the internal interface: internal -> M as given; external preHash -> 1 || |ctx| || ctx || OID || PH(M)."""
    if g["signatureInterface"] == "internal":
        return B(t, "message")
    ctx = B(t, "context")
    oid = bytes.fromhex("06096086480165030402") + bytes([HASH_OID_TAIL[t["hashAlg"]]])
    return b"\x01" + bytes([len(ctx)]) + ctx + oid + ph(t["hashAlg"], B(t, "message"))


def shape(g):
    """'pure' (external pure: protocol path), 'mprime' (internal or preHash, via M'), 'mu' (external mu)."""
    if g["signatureInterface"] == "external" and g["preHash"] == "pure" and not g["externalMu"]:
        return "pure"
    if g["signatureInterface"] == "external" and g["preHash"] == "preHash" and not g["externalMu"]:
        return "mprime"
    if g["signatureInterface"] == "internal" and g["preHash"] == "none":
        return "mu" if g["externalMu"] else "mprime"
    raise ValueError("unrecognised ML-DSA group shape %r" % group_label(g))


def dsa_verify(L, g, t):
    pk, sig = B(t, "pk"), B(t, "signature")
    sh = shape(g)
    if sh == "pure":
        msg, ctx = B(t, "message"), B(t, "context")
        rc = L.zv_kat_dsa_verify_ctx(pk, len(pk), sig, len(sig), msg, len(msg), ctx, len(ctx))
    elif sh == "mprime":
        mp = m_prime(g, t)
        rc = L.zv_kat_dsa_verify_internal(pk, len(pk), sig, len(sig), mp, len(mp))
    else:
        rc = L.zv_kat_dsa_verify_mu(pk, len(pk), sig, len(sig), B(t, "mu"))
    return rc == V.OK


def dsa_sign(L, g, t):
    sk = B(t, "sk")
    rnd = bytes(32) if g.get("deterministic") else B(t, "rnd")
    out = buf(V.SIG_LEN)
    sh = shape(g)
    if sh == "pure":
        msg, ctx = B(t, "message"), B(t, "context")
        rc = L.zv_kat_dsa_sign_ctx(sk, len(sk), msg, len(msg), ctx, len(ctx), rnd, out)
    elif sh == "mprime":
        mp = m_prime(g, t)
        rc = L.zv_kat_dsa_sign_internal(sk, len(sk), mp, len(mp), rnd, out)
    else:
        rc = L.zv_kat_dsa_sign_mu(sk, len(sk), B(t, "mu"), rnd, out)
    return rc == V.OK and out.raw == B(t, "signature")


class Tally:
    def __init__(self):
        self.rows = []

    def add(self, name, kind, vectors, ran=0, passed=0, failed=None, not_runnable=0, reason="", unhandled=None,
            crosscheck=None):
        self.rows.append({"set": name, "kind": kind, "vectors": vectors, "ran": ran, "passed": passed,
                          "failed": failed or [], "not_runnable": not_runnable, "reason": reason,
                          "unhandled": unhandled or [], "crosscheck": crosscheck})


def kem_keygen(L, j, T, name):
    for g in j["testGroups"]:
        if g.get("parameterSet") != "ML-KEM-768":
            continue
        ok, bad = 0, []
        for t in g["tests"]:
            ek, dk = buf(V.EK_LEN), buf(2400)
            rc = L.zv_kat_kem_keygen(B(t, "d"), B(t, "z"), ek, dk)
            if rc == V.OK and ek.raw == B(t, "ek") and dk.raw == B(t, "dk"):
                ok += 1
            else:
                bad.append(t["tcId"])
        n = len(g["tests"])
        T.add(name, "keyGen: seed (d||z) -> ek and dk", n, n, ok, bad)


def kem_encapdecap(L, j, T, name):
    for g in j["testGroups"]:
        if g.get("parameterSet") != "ML-KEM-768":
            continue
        f = g.get("function")
        ok, bad, unh = 0, [], []
        for t in g["tests"]:
            if f == "encapsulation":
                ek = B(t, "ek")
                c, k = buf(V.CT_LEN), buf(32)
                good = L.zv_kat_kem_encaps(ek, len(ek), B(t, "m"), c, k) == V.OK and c.raw == B(t, "c") \
                    and k.raw == B(t, "k")
            elif f == "decapsulation":
                dk, c = B(t, "dk"), B(t, "c")
                k = buf(32)
                good = L.zv_kat_kem_decaps(dk, len(dk), c, len(c), k) == V.OK and k.raw == B(t, "k")
            elif f == "decapsulationKeyCheck":
                dk = B(t, "dk")
                good = (L.zv_kat_kem_dk_check(dk, len(dk)) == V.OK) == bool(t["testPassed"])
            elif f == "encapsulationKeyCheck":
                ek = B(t, "ek")
                good = (L.zv_kat_kem_ek_check(ek, len(ek)) == V.OK) == bool(t["testPassed"])
            else:
                unh.append("function %r tcId %s" % (f, t.get("tcId")))
                continue
            if good:
                ok += 1
            else:
                bad.append(t["tcId"])
        n = len(g["tests"])
        T.add(name, "encapDecap: %s" % f, n, n - len(unh), ok, bad, unhandled=unh)


def dsa_keygen(L, j, T, name):
    for g in j["testGroups"]:
        if g.get("parameterSet") != "ML-DSA-65":
            continue
        ok, bad = 0, []
        for t in g["tests"]:
            pk, sk = buf(V.PK_LEN), buf(4032)
            if L.zv_kat_dsa_keygen(B(t, "seed"), pk, sk) == V.OK and pk.raw == B(t, "pk") and sk.raw == B(t, "sk"):
                ok += 1
            else:
                bad.append(t["tcId"])
        n = len(g["tests"])
        T.add(name, "keyGen: seed -> pk and sk", n, n, ok, bad)


def group_label(g):
    return "%s/%s/externalMu=%s" % (g["signatureInterface"], g["preHash"], g["externalMu"])


def dsa_sig(L, j, T, name, mode):
    for g in j["testGroups"]:
        if g.get("parameterSet") != "ML-DSA-65":
            continue
        lab = group_label(g)
        shape(g)  # unrecognised shape raises -> FAIL row
        ok, bad, unh = 0, [], []
        x_ok, x_bad = 0, []
        for t in g["tests"]:
            if t.get("hashAlg") not in (None, "none") and t["hashAlg"] not in HASH_OID_TAIL:
                unh.append("hashAlg %r tcId %s" % (t["hashAlg"], t["tcId"]))
                continue
            if mode == "sigVer":
                good = dsa_verify(L, g, t) == bool(t["testPassed"])
            else:
                good = dsa_sign(L, g, t)
                if dsa_verify(L, g, t):
                    x_ok += 1
                else:
                    x_bad.append(t["tcId"])
            if good:
                ok += 1
            else:
                bad.append(t["tcId"])
        n = len(g["tests"])
        if mode == "sigVer":
            T.add(name, "sigVer: " + lab, n, n - len(unh), ok, bad, unhandled=unh)
        else:
            T.add(name, "sigGen (deterministic=%s) %s: generated signature == expected" % (g.get("deterministic"), lab),
                  n, n - len(unh), ok, bad, unhandled=unh,
                  crosscheck={"check": "expected signature verifies under pk", "ran": n - len(unh), "passed": x_ok,
                              "failed": x_bad})


def main(vdir, out):
    rep = {"source": SOURCE, "files": {}, "rows": [], "implementation": "native/zvault (test-export build)",
           "library": V.lib_path()}
    if not vdir or not os.path.isdir(vdir):
        rep.update(result_fips203="NOT RUN", result_fips204="NOT RUN", reason="vectors directory not supplied")
        json.dump(rep, open(out, "w"), indent=2)
        print("NOT RUN (no vectors)")
        return
    T = Tally()
    integrity_ok = True
    loaded = {}
    for s, pin in PINNED.items():
        p = os.path.join(vdir, s, "internalProjection.json")
        if not os.path.isfile(p):
            rep["files"][s] = {"sha256": None, "pinned": pin, "match": False}
            integrity_ok = False
            continue
        b = open(p, "rb").read()
        h = hashlib.sha256(b).hexdigest()
        rep["files"][s] = {"sha256": h, "pinned": pin, "match": h == pin}
        integrity_ok &= h == pin
        loaded[s] = json.loads(b)
        rep["files"][s]["isSample"] = loaded[s].get("isSample")
    if integrity_ok:
        L = kat_lib()
        runners = {"ML-KEM-keyGen-FIPS203": kem_keygen, "ML-KEM-encapDecap-FIPS203": kem_encapdecap,
                   "ML-DSA-keyGen-FIPS204": dsa_keygen,
                   "ML-DSA-sigGen-FIPS204": lambda L, j, T, n: dsa_sig(L, j, T, n, "sigGen"),
                   "ML-DSA-sigVer-FIPS204": lambda L, j, T, n: dsa_sig(L, j, T, n, "sigVer")}
        for s, fn in runners.items():
            try:
                fn(L, loaded[s], T, s)
            except (KeyError, TypeError, ValueError) as e:  # unrecognised shape: FAIL, never skip
                T.add(s, "shape", 0, unhandled=["%s: %s" % (type(e).__name__, e)])
        for s in PINNED:  # each vector counted exactly once (B-R4-01)
            want = sum(len(g["tests"]) for g in loaded[s]["testGroups"]
                       if g.get("parameterSet") in ("ML-KEM-768", "ML-DSA-65"))
            rows = [r for r in T.rows if r["set"] == s]
            got = sum(r["ran"] + r["not_runnable"] + len(r["unhandled"]) for r in rows)
            if got != want or sum(r["vectors"] for r in rows) != want:
                T.add(s, "count invariant", 0, unhandled=["accounted %d of %d vectors" % (got, want)])
    rep["vectors_integrity"] = "PASS" if integrity_ok else "FAIL"
    rep["rows"] = T.rows

    def verdict(prefix):
        rows = [r for r in T.rows if r["set"].startswith(prefix)]
        if not integrity_ok or any(r["failed"] or r["unhandled"] for r in rows) or not rows:
            return "FAIL"
        if any(r["crosscheck"] and r["crosscheck"]["failed"] for r in rows):
            return "FAIL"
        if sum(r["ran"] for r in rows) == 0:
            return "NOT RUN"
        return "NOT RUN" if any(r["not_runnable"] for r in rows) else "PASS"
    rep["result_fips203"], rep["result_fips204"] = verdict("ML-KEM"), verdict("ML-DSA")
    for k in ("fips203", "fips204"):
        pre = "ML-KEM" if k == "fips203" else "ML-DSA"
        rows = [r for r in T.rows if r["set"].startswith(pre)]
        xs = [r["crosscheck"] for r in rows if r["crosscheck"]]
        rep["summary_" + k] = {"vectors": sum(r["vectors"] for r in rows), "ran": sum(r["ran"] for r in rows),
                               "passed": sum(r["passed"] for r in rows),
                               "failed": sum(len(r["failed"]) for r in rows),
                               "not_runnable": sum(r["not_runnable"] for r in rows),
                               "unhandled": sum(len(r["unhandled"]) for r in rows),
                               "crosscheck_ran": sum(x["ran"] for x in xs),
                               "crosscheck_passed": sum(x["passed"] for x in xs)}
    json.dump(rep, open(out, "w"), indent=2)
    print("FIPS 203", rep["result_fips203"], rep["summary_fips203"], "| FIPS 204", rep["result_fips204"],
          rep["summary_fips204"])


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
