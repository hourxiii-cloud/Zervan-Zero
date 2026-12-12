"""Human Gate tool for the gate root key K3 (O-6 P2, ruling H-1). Run OFFLINE, with the PRODUCTION vault build.

  gate_keytool.py generate --env prod --out DIR   create K3 inside the vault; write ZGK1 copy 1 of 2 and 2 of 2
                                                  (binary .zgk and printable .txt); print the fingerprint to pin
  gate_keytool.py info FILE                       show a sealed copy's header (no passphrase needed)
  gate_keytool.py verify FILE                     unseal with the passphrase and confirm the fingerprint

The seed never leaves the vault unsealed: Argon2id (256 MiB, 3 passes, 4 lanes) derives the wrap key from the
passphrase, the vault encrypts the seed with AES-256-GCM, and the whole header is authenticated. Both copies use the
same passphrase (H-1); each copy has its own salt and nonce. Keep the passphrase away from both copies: if it is lost,
both copies are useless and nothing can recover them."""
import argparse
import base64
import getpass
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from zpqc import crypto, custody as O, vault as V  # noqa: E402

BEGIN, END = "-----BEGIN ZERVAN GATE KEY SEALED-----", "-----END ZERVAN GATE KEY SEALED-----"
ENV_NAME = {1: "prod", 2: "test"}


def header(blob: bytes) -> dict:
    if len(blob) != V.ZGK1_LEN or blob[:4] != b"ZGK1":
        raise ValueError("not a ZGK1 sealed copy")
    be = lambda b: int.from_bytes(b, "big")  # noqa: E731
    return {"version": blob[4], "kdf": "Argon2id" if blob[5] == 1 else "?", "m_kib": be(blob[6:10]),
            "t": be(blob[10:14]), "p": be(blob[14:18]), "copy": "%d of %d" % (blob[62], blob[63]),
            "env": ENV_NAME.get(blob[64], "?"), "fingerprint": blob[65:113].hex()}


def armor(blob: bytes, created: str) -> str:
    h = header(blob)
    b64 = base64.b64encode(blob).decode()
    lines = [b64[i:i + 64] for i in range(0, len(b64), 64)]
    fp = h["fingerprint"]
    return "\n".join([BEGIN, "Copy: %s   Env: %s   Created: %s" % (h["copy"], h["env"], created),
                      "Fingerprint: %s...%s" % (fp[:8], fp[-8:]), ""] + lines + [END, ""])


def dearmor(text: str) -> bytes:
    body = text.split(BEGIN, 1)[1].split(END, 1)[0].strip().splitlines()
    b64 = "".join(x.strip() for x in body if x.strip() and ":" not in x)
    blob = base64.b64decode(b64, validate=True)
    header(blob)
    return blob


def read_copy(path) -> bytes:
    data = open(path, "rb").read()
    return dearmor(data.decode("ascii")) if data.startswith(b"-----BEGIN") else data


def _passphrase(confirm):
    p = getpass.getpass("Gate passphrase (about 6 random words): ").encode()
    if confirm and getpass.getpass("Again: ").encode() != p:
        sys.exit("passphrases differ; nothing written")
    if len(p) < 12:
        sys.exit("passphrase too short (minimum 12 characters; about 6 random words recommended)")
    return p


def main(argv):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate")
    g.add_argument("--env", choices=("prod", "test"), required=True)
    g.add_argument("--out", required=True)
    sub.add_parser("info").add_argument("file")
    sub.add_parser("verify").add_argument("file")
    a = ap.parse_args(argv)
    if a.cmd == "info":
        for k, v in header(read_copy(a.file)).items():
            print("%-12s %s" % (k, v))
        return 0
    if a.cmd == "verify":
        blob = read_copy(a.file)
        sk, pk = crypto.zgk1_open(blob, _passphrase(False))
        sk.zeroize()
        print("OK: copy %s unseals; fingerprint %s" % (header(blob)["copy"], O.fingerprint(pk).hex()))
        return 0
    if a.env == "prod" and hasattr(V.lib(), "zv_test_import"):
        sys.exit("refusing: a production gate key must be generated with the production vault build")
    os.makedirs(a.out, exist_ok=True)
    p = _passphrase(True)
    sk, pk = crypto.dsa_generate()
    created = time.strftime("%Y-%m-%d", time.gmtime())
    try:
        for i in (1, 2):
            blob = crypto.zgk1_seal(sk, p, i, 2, a.env)
            check, pk2 = crypto.zgk1_open(blob, p)  # every copy is proven to unseal before it is written
            check.zeroize()
            if pk2 != pk:
                sys.exit("copy %d failed its unseal check; nothing trusted" % i)
            base = os.path.join(a.out, "zervan_gate_%s_copy%d" % (a.env, i))
            open(base + ".zgk", "wb").write(blob)
            open(base + ".txt", "w").write(armor(blob, created))
    finally:
        sk.zeroize()
    fp = O.fingerprint(pk).hex()
    print("Gate root fingerprint (pin in zpqc/trust_root.py for the %s build):\n%s" % (a.env, fp))
    print("Wrote copy 1 of 2 and 2 of 2 to %s. Store them in two different places." % a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
