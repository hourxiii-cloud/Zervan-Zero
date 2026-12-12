"""R-21: Wycheproof edge-case vectors (ML-KEM-768, ML-DSA-65) through the R5 native vault (test-export build, same
crates and Cargo.lock as production). ACVP (R-02/R-03) checks correct answers; Wycheproof adds the malicious and
boundary inputs that ACVP does not: unreduced/short/long encapsulation keys, malleable and wrong-length ciphertexts,
corrupted decapsulation-key hash, reversed/duplicate hint encodings, infinity-norm boundaries, use_hint(1, 0),
strcmp-style challenge comparison, zero public keys, rejection-loop KATs, oversized contexts.
Usage: wycheproof_kat.py <vectors dir or ''> <out.json>

Where the protocol has a code path, the vector goes through it: KEM decapsulation from a seed (production vault op),
encapsulation with m (kem_encaps_with_m), ML-DSA verification (production vault op), signing (dsa_sign_ctx) and
external-mu signing. Every test is run or listed as not applicable with a stated reason; per file run + N/A must
equal the number of tests. The ONLY permitted N/A is NA_ALLOWED below; anything else unrunnable is a FAIL.

Oracle (R6 correction 1, Seat B finding a): every run test has one observed outcome --
  "accepted"   the operation returned OK and its output equals the vector's expected output,
  "mismatch"   the operation returned OK but its output differs (or ek differs),
  "rejected"   the vault refused the input with an input-rejection code (REJECT_CODES: E_LEN, E_CRYPTO, E_ARG),
  "error"      any other non-OK code (E_INIT, E_HANDLE, E_KIND, E_FULL, E_RNG, E_LOCK: an operational failure,
               not a judgement on the input), or a key-generation step that did not return OK.
A valid vector passes only on "accepted". An invalid vector passes only on "rejected": returning OK with unexpected
output is a FAIL, not a rejection, and an operational error is a FAIL for every vector (correction 2, Sourcery).
A key that differs from the vector is "mismatch" and is never overridden by a later rejection. ML-KEM implicit rejection is not an error here: Wycheproof lists those
ciphertexts as valid (flag MalleableCiphertext) with the implicit-rejection key as expected K, so they must be
"accepted". Per-file outcome counts for valid and invalid vectors are recorded in the report."""
import ctypes
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from zpqc import vault as V  # noqa: E402
from helpers import secret_bytes, _tl  # noqa: E402
import acvp_kat as A  # noqa: E402  (KAT entry-point signatures)

SOURCE = "C2SP/wycheproof @ c0cfeee0654850a5f407628a00381e6e685227cd (testvectors_v1)"
PINNED = {
    "mlkem_768_test.json": "c59c067ae794c343df575dd90f6f7458f51881b11a22d6e9d8677c8d9ee21e90",
    "mlkem_768_encaps_test.json": "9d4381f94c40853bba430245b94968b7390d9175aacd9f1ae4e250a71c78b713",
    "mlkem_768_semi_expanded_decaps_test.json": "e4438ab7d4dd7b6ace7165e45aeed4403082f981f86300c8369f69d3d071060a",
    "mldsa_65_verify_test.json": "1ca235f61928421a173a171780beb00264ae9155dc33c52a11e1766cc7979034",
    "mldsa_65_sign_seed_test.json": "e26b2bb9ab8d45ed570ba6828c7e40b6fa3e1545bb8bc2c449c77531760133e0",
    "mldsa_65_sign_noseed_test.json": "a83aa58a50bad259d34e0ad626e7eacd095ee7ae80d9717c4cbe1c765edd7223",
}
# The protocol never imports an expanded ML-DSA private key (keys are generated and held as 32-byte seeds inside the
# vault). The crate's deprecated expanded-key decoder does not validate and aborts the process on an out-of-range
# s1/s2 (observed 2026-12-11), so these two vectors cannot run and are unreachable in production.
NA_ALLOWED = {("mldsa_65_sign_noseed_test.json", "InvalidPrivateKey"):
              "expanded private-key import is not part of the protocol (seed-only keys in the vault); the crate's "
              "unvalidated expanded-key decoder aborts on out-of-range s1/s2"}


def H(t, k):
    return bytes.fromhex(t.get(k, "") or "")


REJECT_CODES = frozenset({V.E_LEN, V.E_CRYPTO, V.E_ARG})
OUTCOMES = ("accepted", "mismatch", "rejected", "error")


def refused(rc):
    return "rejected" if rc in REJECT_CODES else "error"


def classify(rc, output_matches):
    if rc != V.OK:
        return refused(rc)
    return "accepted" if output_matches else "mismatch"


def import_rc(kind, data):
    """Import known bytes; returns (rc, Secret or None) so a refusal keeps its return code."""
    h = ctypes.c_uint64(0)
    rc = _tl().zv_test_import(kind, data, len(data), ctypes.byref(h))
    return rc, (V.Secret(h.value, kind) if rc == V.OK else None)


def buf(n):
    return ctypes.create_string_buffer(n)


def kem_test(L, j, tally):
    """seed -> (ek), decapsulate c -> K, via the production decapsulation op on an imported seed."""
    for g in j["testGroups"]:
        for t in g["tests"]:
            seed, c = H(t, "seed"), H(t, "c")
            rc, dk = import_rc(V.K_KEMSEED, seed)  # the vault refuses any seed that is not 64 bytes (E_LEN)
            if dk is None:
                tally.add(t, refused(rc))
                continue
            try:
                if "ek" in t:
                    ek = buf(V.EK_LEN)
                    if L.zv_kat_kem_keygen(seed[:32], seed[32:], ek, buf(2400)) != V.OK:
                        tally.add(t, "error")
                        continue
                    if ek.raw != H(t, "ek"):  # a wrong key is a mismatch whatever decapsulation does next
                        tally.add(t, "mismatch")
                        continue
                h = ctypes.c_uint64(0)
                rc = V.lib().zv_kem_decaps(dk.h, c, len(c), ctypes.byref(h))
                if rc == V.OK:
                    ss = V.Secret(h.value, V.K_SS)
                    got = secret_bytes(ss)
                    ss.zeroize()
                    tally.add(t, "accepted" if got == H(t, "K") else "mismatch")
                else:
                    tally.add(t, refused(rc))
            finally:
                dk.zeroize()


def kem_encaps(L, j, tally):
    for g in j["testGroups"]:
        for t in g["tests"]:
            ek, m = H(t, "ek"), H(t, "m")
            c, k = buf(V.CT_LEN), buf(32)
            rc = L.zv_kat_kem_encaps(ek, len(ek), m, c, k)
            tally.add(t, classify(rc, c.raw == H(t, "c") and k.raw == H(t, "K")))


def kem_semi_expanded(L, j, tally):
    for g in j["testGroups"]:
        for t in g["tests"]:
            dk, c = H(t, "dk"), H(t, "c")
            k = buf(32)
            rc = L.zv_kat_kem_decaps(dk, len(dk), c, len(c), k)
            tally.add(t, classify(rc, k.raw == H(t, "K")))


def dsa_verify(L, j, tally):
    """Production verification op (FIPS 204 external/pure with context)."""
    for g in j["testGroups"]:
        pk = bytes.fromhex(g["publicKey"])
        for t in g["tests"]:
            msg, ctx, sig = H(t, "msg"), H(t, "ctx"), H(t, "sig")
            rc = V.lib().zv_dsa_verify(pk, len(pk), sig, len(sig), msg, len(msg), ctx, len(ctx))
            tally.add(t, classify(rc, True))  # verification has no output beyond accept/reject


def dsa_sign(L, j, tally, name, seeded):
    for g in j["testGroups"]:
        if seeded:
            seed = bytes.fromhex(g["privateSeed"])
            rc, s = import_rc(V.K_DSASEED, seed)  # the vault refuses any ML-DSA seed that is not 32 bytes (E_LEN)
            sk, group_outcome = None, refused(rc)
            if s is not None:
                s.zeroize()
                b = buf(4032)
                if L.zv_kat_dsa_keygen(seed, buf(V.PK_LEN), b) == V.OK:
                    sk = b.raw
                else:
                    group_outcome = "error"
        else:
            sk = bytes.fromhex(g["privateKey"])
        for t in g["tests"]:
            na = next((r for (f, flag), r in NA_ALLOWED.items() if f == name and flag in t["flags"]), None)
            if na:
                tally.na(t, na)
                continue
            if sk is None:
                tally.add(t, group_outcome)  # seed refused (rejected) or key generation failed (error)
                continue
            rnd = H(t, "rnd") or bytes(32)
            out = buf(V.SIG_LEN)
            if "Internal" in t["flags"]:
                rc = L.zv_kat_dsa_sign_mu(sk, len(sk), H(t, "mu"), rnd, out)
            else:
                msg, ctx = H(t, "msg"), H(t, "ctx")
                rc = L.zv_kat_dsa_sign_ctx(sk, len(sk), msg, len(msg), ctx, len(ctx), rnd, out)
            tally.add(t, classify(rc, out.raw == H(t, "sig")))


def oracle_selfcheck(L, j):
    """Plant one test the old oracle would pass: a valid encapsulation vector relabelled invalid with a wrong K. The
    vault returns OK with output that differs from the vector, so the strict oracle must count it as a FAIL."""
    t = dict(next(t for g in j["testGroups"] for t in g["tests"] if t["result"] == "valid"))
    t.update(result="invalid", K="00" * 32)
    tally = Tally("selfcheck", 1)
    kem_encaps(L, {"testGroups": [{"tests": [t]}]}, tally)
    caught = len(tally.failed) == 1 and tally.outcomes["invalid"]["mismatch"] == 1
    # Correction 2: an operational failure must not count as rejecting an invalid input. Decapsulate with a handle
    # the vault never issued: the real vault returns an operational code, which must be tallied "error" and FAIL.
    h = ctypes.c_uint64(0)
    rc = V.lib().zv_kem_decaps(0xFFFFFFFF00000001, t["c"] and H(t, "c") or bytes(V.CT_LEN), V.CT_LEN, ctypes.byref(h))
    t2 = dict(t, tcId="%s-operational" % t["tcId"])
    tally2 = Tally("selfcheck-operational", 1)
    tally2.add(t2, classify(rc, False))
    caught2 = rc != V.OK and rc not in REJECT_CODES and len(tally2.failed) == 1 and tally2.outcomes["invalid"]["error"] == 1
    return {"planted": "valid encaps vector tcId %s relabelled invalid, K zeroed" % t["tcId"],
            "observed": tally.outcomes["invalid"],
            "planted_operational": "decapsulation with an unissued handle on an invalid-labelled vector (rc %d)" % rc,
            "observed_operational": tally2.outcomes["invalid"],
            "result": "PASS" if caught and caught2 else "FAIL"}


class Tally:
    def __init__(self, name, total):
        self.name, self.total = name, total
        self.ran = self.passed = 0
        self.failed, self.na_list = [], []
        self.outcomes = {"valid": dict.fromkeys(OUTCOMES, 0), "invalid": dict.fromkeys(OUTCOMES, 0)}

    def add(self, t, outcome):
        exp = t["result"]
        if exp not in ("valid", "invalid"):  # e.g. "acceptable": no rule for it, so it cannot pass silently
            raise ValueError("tcId %s: unhandled expected result %r" % (t["tcId"], exp))
        self.outcomes[exp][outcome] += 1
        ok = outcome == ("accepted" if exp == "valid" else "rejected")
        self.ran += 1
        if ok:
            self.passed += 1
        else:
            self.failed.append({"tcId": t["tcId"], "comment": t.get("comment", ""), "flags": t.get("flags", []),
                                "expected": t["result"], "observed": outcome})

    def na(self, t, reason):
        self.na_list.append({"tcId": t["tcId"], "comment": t.get("comment", ""), "reason": reason})

    def row(self):
        return {"file": self.name, "tests": self.total, "ran": self.ran, "passed": self.passed,
                "failed": self.failed, "not_applicable": self.na_list, "outcomes": self.outcomes,
                "accounted": self.ran + len(self.na_list) == self.total}


def main(vdir, out):
    rep = {"test": "R-21 Wycheproof ML-KEM-768 / ML-DSA-65 edge cases", "source": SOURCE, "files": {}, "rows": [],
           "library": V.lib_path(), "na_allowed": {"%s:%s" % k: v for k, v in NA_ALLOWED.items()}}
    if not vdir or not os.path.isdir(vdir):
        rep.update(result="NOT RUN", reason="vectors directory not supplied")
        json.dump(rep, open(out, "w"), indent=2)
        print("NOT RUN (no vectors)")
        return
    L = A.kat_lib()
    _tl()
    integrity = True
    runners = {"mlkem_768_test.json": kem_test, "mlkem_768_encaps_test.json": kem_encaps,
               "mlkem_768_semi_expanded_decaps_test.json": kem_semi_expanded,
               "mldsa_65_verify_test.json": dsa_verify,
               "mldsa_65_sign_seed_test.json": lambda L, j, t: dsa_sign(L, j, t, "mldsa_65_sign_seed_test.json", True),
               "mldsa_65_sign_noseed_test.json": lambda L, j, t: dsa_sign(L, j, t, "mldsa_65_sign_noseed_test.json", False)}
    for name, pin in PINNED.items():
        p = os.path.join(vdir, name)
        b = open(p, "rb").read() if os.path.isfile(p) else None
        h = hashlib.sha256(b).hexdigest() if b is not None else None
        rep["files"][name] = {"sha256": h, "pinned": pin, "match": h == pin}
        if h != pin:
            integrity = False
            continue
        j = json.loads(b)
        total = sum(len(g["tests"]) for g in j["testGroups"])
        tally = Tally(name, total)
        if name == "mlkem_768_encaps_test.json":
            rep["oracle_selfcheck"] = oracle_selfcheck(L, j)
        try:
            runners[name](L, j, tally)
        except (KeyError, TypeError, ValueError) as e:
            tally.failed.append({"error": "%s: %s" % (type(e).__name__, e)})
        rep["rows"].append(tally.row())
    rows = rep["rows"]
    rep["vectors_integrity"] = "PASS" if integrity else "FAIL"
    rep["summary"] = {"tests": sum(r["tests"] for r in rows), "ran": sum(r["ran"] for r in rows),
                      "passed": sum(r["passed"] for r in rows), "failed": sum(len(r["failed"]) for r in rows),
                      "not_applicable": sum(len(r["not_applicable"]) for r in rows),
                      "outcomes": {e: {o: sum(r["outcomes"][e][o] for r in rows) for o in OUTCOMES}
                                   for e in ("valid", "invalid")}}
    ok = (integrity and len(rows) == len(PINNED) and all(r["accounted"] and not r["failed"] for r in rows)
          and rep.get("oracle_selfcheck", {}).get("result") == "PASS")
    rep["result"] = "PASS" if ok else "FAIL"
    json.dump(rep, open(out, "w"), indent=2)
    print(rep["result"], rep["summary"])


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
