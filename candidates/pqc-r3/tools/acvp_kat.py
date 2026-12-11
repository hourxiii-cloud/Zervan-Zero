"""FIPS 203 / FIPS 204 known-answer tests against NIST ACVP vectors (ML-KEM-768, ML-DSA-65), run through the same
library calls the protocol uses. Usage: acvp_kat.py <vectors_dir or ''> <out.json>

Vectors are read from <vectors_dir>/<set>/internalProjection.json and must match the pinned SHA-256 values below;
any mismatch is a FAIL. Every test in a 768/65 group is either run (pass/fail) or counted as not runnable with a stated
reason. A group shape this tool does not recognise is a FAIL, never a silent skip.

The library (cryptography 50.0.1) accepts private keys only as seeds and takes no caller-supplied encapsulation
randomness, so vectors that need an expanded dk/sk or a fixed m cannot be driven through it. Those are reported as
not runnable; the requirement then stays NOT RUN, never PASS."""
import hashlib
import json
import os
import sys

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric import mldsa, mlkem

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


def mu_for(g, t, pk):
    """FIPS 204: mu = H(H(pk, 64) || M', 64). Returns None for external pure (verified with verify() directly)."""
    tr = hashlib.shake_256(pk).digest(64)
    if g["signatureInterface"] == "internal":
        if g["externalMu"]:
            return bytes.fromhex(t["mu"])
        return hashlib.shake_256(tr + bytes.fromhex(t["message"])).digest(64)
    if g["preHash"] == "preHash":
        ctx = bytes.fromhex(t["context"])
        oid = bytes.fromhex("06096086480165030402") + bytes([HASH_OID_TAIL[t["hashAlg"]]])
        mp = b"\x01" + bytes([len(ctx)]) + ctx + oid + ph(t["hashAlg"], bytes.fromhex(t["message"]))
        return hashlib.shake_256(tr + mp).digest(64)
    return None


def dsa_verifies(g, t, pk_bytes, sig):
    try:
        pk = mldsa.MLDSA65PublicKey.from_public_bytes(pk_bytes)
        mu = mu_for(g, t, pk_bytes)
        if mu is None:
            pk.verify(sig, bytes.fromhex(t["message"]), bytes.fromhex(t["context"]))
        else:
            pk.verify_mu(sig, mu)
        return True
    except (InvalidSignature, ValueError):  # malformed pk/signature in a negative vector: does not verify
        return False


class Tally:
    def __init__(self):
        self.rows = []

    def add(self, name, kind, ran=0, passed=0, failed=None, not_runnable=0, reason="", unhandled=None):
        self.rows.append({"set": name, "kind": kind, "ran": ran, "passed": passed, "failed": failed or [],
                          "not_runnable": not_runnable, "reason": reason, "unhandled": unhandled or []})


def kem_keygen(j, T, name):
    ran = ok = 0
    bad = []
    for g in j["testGroups"]:
        if g.get("parameterSet") != "ML-KEM-768":
            continue
        for t in g["tests"]:
            ran += 1
            k = mlkem.MLKEM768PrivateKey.from_seed_bytes(bytes.fromhex(t["d"]) + bytes.fromhex(t["z"]))
            if k.public_key().public_bytes_raw() == bytes.fromhex(t["ek"]):
                ok += 1
            else:
                bad.append(t["tcId"])
    T.add(name, "keyGen: seed (d||z) -> ek", ran, ok, bad,
          reason="dk not compared: the library exposes private keys only as seeds")


def kem_encapdecap(j, T, name):
    counts = {}
    for g in j["testGroups"]:
        if g.get("parameterSet") != "ML-KEM-768":
            continue
        f = g.get("function")
        c = counts.setdefault(f, {"ran": 0, "ok": 0, "bad": [], "nr": 0})
        for t in g["tests"]:
            if f == "encapsulationKeyCheck":
                c["ran"] += 1
                try:
                    mlkem.MLKEM768PublicKey.from_public_bytes(bytes.fromhex(t["ek"]))
                    accepted = True
                except ValueError:
                    accepted = False
                if accepted == bool(t["testPassed"]):
                    c["ok"] += 1
                else:
                    c["bad"].append(t["tcId"])
            elif f in ("encapsulation", "decapsulation", "decapsulationKeyCheck"):
                c["nr"] += 1
            else:
                c.setdefault("unhandled", []).append(t.get("tcId"))
    why = {"encapsulation": "library takes no caller-supplied m",
           "decapsulation": "library cannot load an expanded dk",
           "decapsulationKeyCheck": "library cannot load an expanded dk"}
    for f, c in sorted(counts.items(), key=lambda kv: str(kv[0])):
        T.add(name, "encapDecap: %s" % f, c["ran"], c["ok"], c["bad"], c["nr"], why.get(f, ""),
              ["function %r" % f] if c.get("unhandled") else None)


def dsa_keygen(j, T, name):
    ran = ok = 0
    bad = []
    for g in j["testGroups"]:
        if g.get("parameterSet") != "ML-DSA-65":
            continue
        for t in g["tests"]:
            ran += 1
            k = mldsa.MLDSA65PrivateKey.from_seed_bytes(bytes.fromhex(t["seed"]))
            if k.public_key().public_bytes_raw() == bytes.fromhex(t["pk"]):
                ok += 1
            else:
                bad.append(t["tcId"])
    T.add(name, "keyGen: seed -> pk", ran, ok, bad, reason="sk not compared: the library exposes private keys only as seeds")


def group_label(g):
    return "%s/%s/externalMu=%s" % (g["signatureInterface"], g["preHash"], g["externalMu"])


def dsa_sig(j, T, name, mode):
    for g in j["testGroups"]:
        if g.get("parameterSet") != "ML-DSA-65":
            continue
        lab = group_label(g)
        ran = ok = 0
        bad, unh = [], []
        for t in g["tests"]:
            if t.get("hashAlg") not in (None, "none") and t["hashAlg"] not in HASH_OID_TAIL:
                unh.append("hashAlg %r" % t["hashAlg"])
                continue
            ran += 1
            got = dsa_verifies(g, t, bytes.fromhex(t["pk"]), bytes.fromhex(t["signature"]))
            want = bool(t["testPassed"]) if mode == "sigVer" else True
            if got == want:
                ok += 1
            else:
                bad.append(t["tcId"])
        if mode == "sigVer":
            T.add(name, "sigVer: " + lab, ran, ok, bad, unhandled=unh)
        else:
            T.add(name, "sigGen (deterministic=%s): expected signature verifies under pk" % g.get("deterministic"),
                  ran, ok, bad, ran, "signing itself not runnable: the library cannot load an expanded sk", unh)


def main(vdir, out):
    rep = {"source": SOURCE, "files": {}, "rows": [], "limits": __doc__.split("\n\n")[-1]}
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
        runners = {"ML-KEM-keyGen-FIPS203": kem_keygen, "ML-KEM-encapDecap-FIPS203": kem_encapdecap,
                   "ML-DSA-keyGen-FIPS204": dsa_keygen,
                   "ML-DSA-sigGen-FIPS204": lambda j, T, n: dsa_sig(j, T, n, "sigGen"),
                   "ML-DSA-sigVer-FIPS204": lambda j, T, n: dsa_sig(j, T, n, "sigVer")}
        for s, fn in runners.items():
            try:
                fn(loaded[s], T, s)
            except (KeyError, TypeError, ValueError) as e:  # unrecognised shape: FAIL, never skip
                T.add(s, "shape", unhandled=["%s: %s" % (type(e).__name__, e)])
    rep["vectors_integrity"] = "PASS" if integrity_ok else "FAIL"
    rep["rows"] = T.rows

    def verdict(prefix):
        rows = [r for r in T.rows if r["set"].startswith(prefix)]
        if not integrity_ok or any(r["failed"] or r["unhandled"] for r in rows) or not rows:
            return "FAIL"
        if sum(r["ran"] for r in rows) == 0:
            return "NOT RUN"
        return "NOT RUN" if any(r["not_runnable"] for r in rows) else "PASS"
    rep["result_fips203"], rep["result_fips204"] = verdict("ML-KEM"), verdict("ML-DSA")
    for k in ("fips203", "fips204"):
        pre = "ML-KEM" if k == "fips203" else "ML-DSA"
        rows = [r for r in T.rows if r["set"].startswith(pre)]
        rep["summary_" + k] = {"ran": sum(r["ran"] for r in rows), "passed": sum(r["passed"] for r in rows),
                               "failed": sum(len(r["failed"]) for r in rows),
                               "not_runnable": sum(r["not_runnable"] for r in rows),
                               "unhandled": sum(len(r["unhandled"]) for r in rows)}
    json.dump(rep, open(out, "w"), indent=2)
    print("FIPS 203", rep["result_fips203"], rep["summary_fips203"], "| FIPS 204", rep["result_fips204"],
          rep["summary_fips204"])


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
