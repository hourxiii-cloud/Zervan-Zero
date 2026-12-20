#!/usr/bin/env python3
"""Human Gate cutover tool (spec R3-1 TB1-TB2, R3-2 §D3), using the cutover build's own vault and G5 module.

Human Gate rulings (2026-12-20): the cutover is signed with a SEPARATE ML-DSA-65 key used only for G5 (not the master
gate key), made the same way as the master gate key (Codespace session: create it, copy it, clear it), and sealed as two
passphrase copies. Run from the repository root, with ZPQC_VAULT_LIB set to the cutover build's PRODUCTION vault:

  g5_tool.py keygen --out DIR            new G5 key in the vault; two sealed copies (.zgk + printable .txt) and the
                                         Trust Bootstrap Record TBR.json; prints the key id and the TBR hash
  g5_tool.py make-ar --tbr TBR.json --rollback-sha256 HEX --out AR.json
                                         Anchor Record: TBR hashes, key id, cutover build package and verifier hashes,
                                         rollback package hash. Prints its SHA-256: write it on paper (RT3)
  g5_tool.py make-cr --ar AR.json --not-before UTC --not-after UTC --out CR.json
                                         Cutover Record for the activation window (UTC as YYYY-MM-DDTHH:MM:SSZ)
  g5_tool.py sign-cr --key COPY --tbr TBR.json --cr CR.json --out CR.sig
                                         unseal one copy with the passphrase and sign the CR (ctx "ZERVAN-PQC-R3 G5 cutover")
  g5_tool.py activate --offline-ar-sha256 HEX --ar AR.json --tbr TBR.json --cr CR.json --sig CR.sig
                                         RT5 + V0-V3 now; if all pass, copies the records into cutover/ and writes the
                                         PQC-R8 ENVELOPE_POLICY.json, then re-loads it through the envelope module.
                                         Any failure leaves the P-256 baseline in place.
  g5_tool.py make-rr --ar cutover/AR.json --not-before UTC --not-after UTC --out RR.json
  g5_tool.py sign-rr --key COPY --tbr cutover/TBR.json --rr RR.json --out RR.sig
                                         Rollback Record and its signature (ctx "ZERVAN-PQC-R3 G5 rollback", spec V4)
  g5_tool.py rollback --offline-ar-sha256 HEX --rr RR.json --sig RR.sig
                                         verifies the rollback chain now; if it passes, copies the records into cutover/
                                         and writes the P-256 rollback policy (restoring the baseline file is refused
                                         once a cutover exists). Any failure leaves the PQC-R8 policy in place.
Never paste a passphrase or a sealed copy into a chat. The passphrase is read with a hidden prompt.
"""
import argparse
import base64
import calendar
import getpass
import hashlib
import importlib.util
import json
import os
import shutil
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PKG = os.path.join(REPO, "candidates", "pqc-r8-cutover")
BEGIN, END = "-----BEGIN ZERVAN G5 SIGNING KEY SEALED-----", "-----END ZERVAN G5 SIGNING KEY SEALED-----"
sys.path.insert(0, PKG)
from zpqc import crypto, g5  # noqa: E402
from zpqc import vault as V  # noqa: E402


def sha(b):
    return hashlib.sha256(b).hexdigest()


def utc(s):
    return calendar.timegm(time.strptime(s, "%Y-%m-%dT%H:%M:%SZ"))


def passphrase(confirm):
    p = getpass.getpass("G5 key passphrase (about 6 random words; NOT the master gate key's): ").encode()
    if confirm and getpass.getpass("Again: ").encode() != p:
        sys.exit("passphrases differ; nothing written")
    if len(p) < 12:
        sys.exit("passphrase too short (minimum 12 characters; about 6 random words recommended)")
    return p


def armor(blob, created, kid):
    b64 = base64.b64encode(blob).decode()
    return "\n".join([BEGIN, f"Copy: {blob[62]} of {blob[63]}   Created: {created}   G5 key id: {kid[:8]}...{kid[-8:]}", ""]
                     + [b64[i:i + 64] for i in range(0, len(b64), 64)] + [END, ""])


def read_copy(path):
    data = open(path, "rb").read()
    if data.startswith(b"-----BEGIN"):
        text = data.decode("ascii")
        if BEGIN not in text:
            sys.exit("this is not a G5 signing-key copy (the master gate key is never used here)")
        body = text.split(BEGIN, 1)[1].split(END, 1)[0].strip().splitlines()
        data = base64.b64decode("".join(x.strip() for x in body if x.strip() and ":" not in x), validate=True)
    if len(data) != V.ZGK1_LEN or data[:4] != b"ZGK1":
        sys.exit("not a sealed copy")
    return data


def require_production_vault():
    if hasattr(V.lib(), "zv_test_import"):
        sys.exit("refusing: use the cutover build's PRODUCTION vault (not the test-export build)")


def package_bytes():
    return open(os.path.join(PKG, "SHA256SUMS.txt"), "rb").read(), open(os.path.join(PKG, "zpqc", "g5.py"), "rb").read()


def _policy_module():
    spec = importlib.util.spec_from_file_location("zervan_envelope_policy",
                                                  os.path.join(REPO, "layer1", "envelope", "envelope_policy.py"))
    E = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(E)
    return E


def main(argv):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("keygen")
    k.add_argument("--out", required=True)
    m = sub.add_parser("make-ar")
    m.add_argument("--tbr", required=True)
    m.add_argument("--rollback-sha256", required=True)
    m.add_argument("--out", required=True)
    c = sub.add_parser("make-cr")
    c.add_argument("--ar", required=True)
    c.add_argument("--not-before", required=True)
    c.add_argument("--not-after", required=True)
    c.add_argument("--out", required=True)
    s = sub.add_parser("sign-cr")
    for x in ("--key", "--tbr", "--cr", "--out"):
        s.add_argument(x, required=True)
    rr = sub.add_parser("make-rr")
    rr.add_argument("--ar", required=True)
    rr.add_argument("--not-before", required=True)
    rr.add_argument("--not-after", required=True)
    rr.add_argument("--out", required=True)
    sr = sub.add_parser("sign-rr")
    for x in ("--key", "--tbr", "--rr", "--out"):
        sr.add_argument(x, required=True)
    rb = sub.add_parser("rollback")
    for x in ("--offline-ar-sha256", "--rr", "--sig"):
        rb.add_argument(x, required=True)
    v = sub.add_parser("activate")
    for x in ("--offline-ar-sha256", "--ar", "--tbr", "--cr", "--sig"):
        v.add_argument(x, required=True)
    a = ap.parse_args(argv)

    if a.cmd == "keygen":
        require_production_vault()
        if os.path.lexists(a.out):
            sys.exit("output folder already exists; give a new one")
        os.mkdir(a.out, 0o700)
        p = passphrase(True)
        sk, pk = crypto.dsa_generate()
        created = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        kid = crypto.kid_of(pk).hex()
        try:
            for i in (1, 2):
                blob = crypto.zgk1_seal(sk, p, i, 2, "prod")
                chk, pk2 = crypto.zgk1_open(blob, p)  # every copy is proven to unseal before it is written
                chk.zeroize()
                if pk2 != pk:
                    sys.exit(f"copy {i} failed its unseal check; nothing trusted")
                base = os.path.join(a.out, f"zervan_g5_copy{i}")
                open(base + ".zgk", "wb").write(blob)
                open(base + ".txt", "w").write(armor(blob, created, kid))
        finally:
            sk.zeroize()
        tbr = g5.make_tbr(pk, created)
        open(os.path.join(a.out, "TBR.json"), "wb").write(tbr)
        print(f"G5 key id: {kid}\nTBR.json SHA-256: {sha(tbr)}")
        print(f"Wrote copy 1 of 2 and 2 of 2 and TBR.json to {a.out}. Store the copies in two different places.")
        return 0

    if a.cmd == "make-ar":
        tbr = open(a.tbr, "rb").read()
        t = json.loads(tbr)
        if len(a.rollback_sha256) != 64:
            sys.exit("--rollback-sha256 must be 64 hex characters")
        pkg, ver = package_bytes()
        ar = g5.make_ar(tbr, bytes.fromhex(t["kid"]), pkg, ver, a.rollback_sha256.lower(),
                        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        open(a.out, "wb").write(ar)
        print(f"AR.json SHA-256 (write this on paper, RT3): {sha(ar)}")
        return 0

    if a.cmd in ("make-cr", "make-rr"):
        ar = open(a.ar, "rb").read()
        r = json.loads(ar)
        nb, na = utc(a.not_before), utc(a.not_after)
        if not nb < na:
            sys.exit("not-before must be earlier than not-after")
        action = "activate" if a.cmd == "make-cr" else "rollback"
        rec = g5.make_record(action, ar, r["pqc_package_sha256"], r["rollback_package_sha256"], nb, na)
        open(a.out, "wb").write(rec)
        print(f"{'CR' if action == 'activate' else 'RR'}.json SHA-256: {sha(rec)}  window {a.not_before} .. {a.not_after}")
        return 0

    if a.cmd in ("sign-cr", "sign-rr"):
        require_production_vault()
        blob = read_copy(a.key)
        t = json.loads(open(a.tbr, "rb").read())
        rec = open(a.cr if a.cmd == "sign-cr" else a.rr, "rb").read()
        want = "activate" if a.cmd == "sign-cr" else "rollback"
        if json.loads(rec).get("action") != want:
            sys.exit(f"this record's action is not {want!r}; nothing signed")
        sk, pk = crypto.zgk1_open(blob, passphrase(False))
        try:
            if crypto.kid_of(pk).hex() != t["kid"]:
                sys.exit("this sealed copy is not the key named in the TBR; nothing signed")
            sig = g5.sign_record(sk, rec, g5.CTX_CUTOVER if want == "activate" else g5.CTX_ROLLBACK)
        finally:
            sk.zeroize()
        open(a.out, "wb").write(sig)
        print(f"{'CR' if want == 'activate' else 'RR'}.sig written ({len(sig)} bytes), SHA-256 {sha(sig)}")
        return 0

    if a.cmd == "rollback":
        E = _policy_module()
        pol_path = os.path.join(REPO, E.POLICY_NAME)
        cur = json.loads(open(pol_path, "rb").read())
        if cur.get("active") != "PQC-R8":
            sys.exit("the current policy is not PQC-R8; nothing to roll back")
        E.load(REPO)  # the cutover being undone must itself verify
        c = cur["cutover"]
        now = int(time.time())
        pkg, ver = package_bytes()
        rr, sig = open(a.rr, "rb").read(), open(a.sig, "rb").read()
        g5.verify_activation(offline_ar_sha256=a.offline_ar_sha256.lower(), ar=open(os.path.join(REPO, c["anchor_record"]), "rb").read(),
                             tbr=open(os.path.join(REPO, c["trust_bootstrap_record"]), "rb").read(), pkg=pkg, verifier=ver,
                             record=rr, sig=sig, now=now, action="rollback")
        if a.offline_ar_sha256.lower() != c["offline_ar_sha256"]:
            sys.exit("the offline AR hash differs from the one the cutover used; nothing written")
        for n, b in (("RR.json", rr), ("RR.sig", sig)):
            if os.path.lexists(os.path.join(REPO, "cutover", n)):
                sys.exit(f"cutover/{n} already exists; nothing written")
        for n, b in (("RR.json", rr), ("RR.sig", sig)):
            open(os.path.join(REPO, "cutover", n), "wb").write(b)
        old = open(pol_path, "rb").read()
        pol = dict(cur, active="P-256", disabled=[], rollback={"rollback_record": "cutover/RR.json",
                                                              "rollback_signature": "cutover/RR.sig", "rolled_back_utc": now})
        open(pol_path, "wb").write(E.canonical(pol))
        try:
            res = E.load(REPO)
        except Exception:
            open(pol_path, "wb").write(old)
            for n in ("RR.json", "RR.sig"):
                os.remove(os.path.join(REPO, "cutover", n))
            raise
        print(f"ROLLED BACK: envelope policy is {res['active']} (signed rollback). Commit ENVELOPE_POLICY.json and cutover/.")
        return 0

    # activate
    now = int(time.time())
    pkg, ver = package_bytes()
    files = {"anchor_record": a.ar, "trust_bootstrap_record": a.tbr, "cutover_record": a.cr, "cutover_signature": a.sig}
    data = {k: open(v, "rb").read() for k, v in files.items()}
    g5.verify_activation(offline_ar_sha256=a.offline_ar_sha256.lower(), ar=data["anchor_record"],
                         tbr=data["trust_bootstrap_record"], pkg=pkg, verifier=ver, record=data["cutover_record"],
                         sig=data["cutover_signature"], now=now, action="activate")
    out = os.path.join(REPO, "cutover")
    if os.path.lexists(out):
        sys.exit("cutover/ already exists; nothing written")
    os.mkdir(out)
    names = {"anchor_record": "AR.json", "trust_bootstrap_record": "TBR.json", "cutover_record": "CR.json",
             "cutover_signature": "CR.sig"}
    for k, n in names.items():
        open(os.path.join(out, n), "wb").write(data[k])
    E = _policy_module()
    pol_path = os.path.join(REPO, E.POLICY_NAME)
    baseline = open(pol_path, "rb").read()
    pol = {"active": "PQC-R8", "disabled": ["ECDSA-SHA512", "P-256", "RSA-PSS-SHA512"],
           "policy": "ZERVAN-ENVELOPE-POLICY-v1", "package": E.PACKAGE,
           "cutover": dict({k: "cutover/" + n for k, n in names.items()},
                           offline_ar_sha256=a.offline_ar_sha256.lower(), activated_utc=now)}
    open(pol_path, "wb").write(E.canonical(pol))
    try:
        res = E.load(REPO)
    except Exception:
        open(pol_path, "wb").write(baseline)
        shutil.rmtree(out)
        raise
    print(f"ACTIVATED: envelope policy is {res['active']}; P-256 disabled. Commit ENVELOPE_POLICY.json and cutover/.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
