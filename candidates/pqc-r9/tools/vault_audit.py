"""Production vault audit (R-13 Z2/Z3 on the library that ships). Usage: vault_audit.py <production libzvault.so> <out.json>

In a child process that loads ONLY the production library:
  1. no test or KAT entry point is exported (zv_test_*, zv_kat_*), and the expected protocol entry points are;
  2. the vault starts; its arena is locked, excluded from core dumps and wiped on fork, and its stack is locked and
     excluded from core dumps (smaps; the stack is deliberately not wipe-on-fork, see native/zvault/src/lib.rs);
  3. a ZGK1 seal/unseal (R7, O-6) and a full session (handshake under an O-6 link certificate, data, rekey x2,
     drain, teardown) run; afterwards no secret is left in the vault
     (slots back to the baseline) and the vault thread made zero heap allocations;
  4. the Rust dependency set (Cargo.lock) contains no elliptic-curve crate (A1.7)."""
import hashlib
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXPECTED = ["zv_init", "zv_stats", "zv_free", "zv_kind", "zv_kem_generate", "zv_kem_encaps", "zv_kem_decaps",
            "zv_dsa_generate", "zv_dsa_sign", "zv_dsa_verify", "zv_extract", "zv_expand", "zv_finmac", "zv_sid",
            "zv_seal", "zv_open", "zv_dsa_public", "zv_state_mac", "zv_zgk1_seal", "zv_zgk1_open"]
FORBIDDEN = ["zv_test_import", "zv_test_export_masked", "zv_kat_kem_keygen", "zv_kat_kem_encaps", "zv_kat_kem_decaps",
             "zv_kat_kem_dk_check", "zv_kat_kem_ek_check", "zv_kat_dsa_keygen", "zv_kat_dsa_sign_ctx",
             "zv_kat_dsa_sign_internal", "zv_kat_dsa_sign_mu", "zv_kat_dsa_verify_ctx", "zv_kat_dsa_verify_internal",
             "zv_kat_dsa_verify_mu"]
EC_CRATES = re.compile(r"^(p192|p224|p256|p384|p521|k256|bp256|bp384|sm2|elliptic-curve|ecdsa|primeorder|"
                       r"x25519-dalek|curve25519-dalek|ed25519|ed25519-dalek|x448|ed448.*)$")

CHILD = r'''
import ctypes, gc, json, os, re, sys
sys.path.insert(0, %(tests)r); sys.path.insert(0, %(root)r)
from zpqc import vault as V
L = ctypes.CDLL(os.environ["ZPQC_VAULT_LIB"])
sym = {"present": [n for n in %(expected)r if hasattr(L, n)], "forbidden_present": [n for n in %(forbidden)r if hasattr(L, n)]}
V.lib()
from helpers import Pair
from zpqc import crypto
gc.collect(); before = V.stats()
# R7: ZGK1 seal/unseal on the production build (Argon2id runs on the caller thread, never on the vault thread)
gsk, gpk = crypto.dsa_generate()
blob = crypto.zgk1_seal(gsk, b"audit passphrase words here", 1, 2, "prod")
h2, gpk2 = crypto.zgk1_open(blob, b"audit passphrase words here")
zgk_ok = gpk2 == gpk and len(blob) == 161
h2.zeroize(); gsk.zeroize()
p = Pair(); ok = p.establish()
for i in range(10):
    p.I.send_app(1, b"a"); p.R.send_app(2, b"b")
p.run(30)
p.I.start_rekey(); p.run(200); p.R.start_rekey(); p.run(200)
ok = ok and p.I.send.epoch == 2 and p.R.send.epoch == 2 and len(p.R.delivered) >= 10
p.I.terminate("audit"); p.R.terminate("audit"); del p; gc.collect()
after = V.stats()
def smaps(lo, n, need):
    size = locked = 0; flags = set(); cur = False
    for line in open("/proc/self/smaps"):
        m = re.match(r"([0-9a-f]+)-([0-9a-f]+) ", line)
        if m:
            a, b = int(m.group(1), 16), int(m.group(2), 16); cur = a < lo + n and b > lo
        elif cur and line.startswith("Size:"): size += int(line.split()[1])
        elif cur and line.startswith("Locked:"): locked += int(line.split()[1])
        elif cur and line.startswith("VmFlags:"): flags |= set(line.split()[1:])
    return {"size_kb": size, "locked_kb": locked, "vmflags": sorted(flags),
            "required_vmflags": sorted(need),
            "locked_and_not_dumped": size * 1024 >= n and locked * 1024 >= n and set(need) <= flags}
print(json.dumps({"symbols": sym, "session_ok": ok, "zgk1_ok": zgk_ok, "before": before, "after": after,
                  "arena": smaps(after["arena_addr"], after["arena_len"], ("lo", "dd", "wf")),
                  "stack": smaps(after["stack_addr"], after["stack_len"], ("lo", "dd"))}))
'''


def cargo_lock_packages(path):
    pk, cur = [], {}
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line == "[[package]]":
            if cur:
                pk.append(cur)
            cur = {}
        m = re.match(r'(name|version|source|checksum) = "(.*)"', line)
        if m:
            cur[m.group(1)] = m.group(2)
    if cur:
        pk.append(cur)
    return pk


def main(lib, out):
    rep = {"test": "production vault audit", "library": lib}
    if not lib or not os.path.isfile(lib):
        rep.update(result="NOT RUN", reason="production library not built")
        json.dump(rep, open(out, "w"), indent=2)
        print("NOT RUN")
        return
    rep["library_sha256"] = hashlib.sha256(open(lib, "rb").read()).hexdigest()
    env = dict(os.environ, ZPQC_VAULT_LIB=lib)
    code = CHILD % {"root": ROOT, "tests": os.path.join(ROOT, "tests"), "expected": EXPECTED, "forbidden": FORBIDDEN}
    r = subprocess.run([sys.executable, "-I", "-B", "-c", code], capture_output=True, text=True, env=env)
    try:
        c = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        rep.update(result="FAIL", error=(r.stderr.strip().splitlines() or ["no output"])[-1])
        json.dump(rep, open(out, "w"), indent=2)
        print("FAIL")
        return
    pk = cargo_lock_packages(os.path.join(ROOT, "native", "zvault", "Cargo.lock"))
    ec = [p["name"] for p in pk if EC_CRATES.match(p.get("name", ""))]
    no_source = [p["name"] for p in pk if p.get("name") != "zvault" and not p.get("source", "").startswith(
        "registry+https://github.com/rust-lang/crates.io-index")]
    checks = {
        "no_test_or_kat_entry_points": not c["symbols"]["forbidden_present"],
        "all_protocol_entry_points": sorted(c["symbols"]["present"]) == sorted(EXPECTED),
        "vault_started": c["after"]["init_rc"] == 0,
        "arena_locked_not_dumped_wiped_on_fork": c["arena"]["locked_and_not_dumped"],
        "stack_locked_not_dumped": c["stack"]["locked_and_not_dumped"],
        "full_session_ran": c["session_ok"],
        "zgk1_seal_and_unseal_on_production_build": c["zgk1_ok"],
        "no_secret_left_after_teardown": c["after"]["slots_in_use"] == c["before"]["slots_in_use"],
        "zero_vault_thread_heap_allocations": c["after"]["vault_thread_heap_allocs"] == 0,
        "no_elliptic_curve_crate": not ec,
        "all_crates_from_crates_io_with_checksum": not no_source and all(
            "checksum" in p for p in pk if p.get("name") != "zvault"),
    }
    rep.update({"result": "PASS" if all(checks.values()) else "FAIL", "checks": checks, "child": c,
                "crates": [{"name": p.get("name"), "version": p.get("version")} for p in pk],
                "ec_crates": ec, "non_registry_crates": no_source})
    json.dump(rep, open(out, "w"), indent=2)
    print(rep["result"], sum(checks.values()), "/", len(checks))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
