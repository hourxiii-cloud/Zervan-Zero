"""T-FS-02 / E1-E3, Z2, Z3: does secret material survive zeroization anywhere in process memory, and is the vault's
memory locked and excluded from core dumps?

A child process (test-export vault build) runs a full session: handshake, data both ways, rekey to epoch 1, data
under epoch 1, drain, terminate. As each secret comes into existence the child obtains it from the vault only
XOR-masked with a random mask (the unmasked value never exists in the child's own memory). Targets: the handshake
KEM decapsulation seed, the epoch-0 KEM shared secret and PRK_hs, both epoch-0 traffic keys and rekey secret, the rekey
KEM shared secret and PRK_rk, both epoch-1 traffic keys and rekey secret. After teardown a second, live session is
created as a positive control. The parent unmasks each value in its OWN memory and scans every readable region of the
child through /proc/<pid>/mem: any hit is a surviving copy. The parent also reads the child's /proc/<pid>/smaps for
the vault arena and vault stack: Z3 needs Locked == Size and VmFlags lo (locked) and dd (no core dump) on both, and
wf (wipe on fork) on the arena.

Usage: memscan.py <out.json> [--control]   (--control: run against the scrub-disabled control library given in
ZPQC_VAULT_CONTROL_LIB and report whether stack residue is detected; this is the negative control for Z2.)"""
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CHILD = r'''
import gc, os, sys, time, resource
sys.path.insert(0, %(tests)r); sys.path.insert(0, %(root)r)
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))  # E3: core dumps disabled for this process
import ctypes
from helpers import Pair, V, _tl
from zpqc import handshake as H, session as S
L = _tl()
targets = {}
def m(name, sec):
    if name in targets:
        return
    n = {V.K_SS: 32, V.K_PRK: 48, V.K_KEY: 32, V.K_REKEY: 48, V.K_KEMSEED: 64}[sec.kind]
    mask = os.urandom(n); out = ctypes.create_string_buffer(n)
    V.check(L.zv_test_export_masked(sec.h, mask, n, out, n), "export")
    targets[name] = (mask.hex(), out.raw.hex())
phase = ["epoch0"]
o_hs, o_rk, o_dec = H.prk_hs, H.prk_rk, S.kem_decaps
def hs(ss, a, b):
    m("kem_shared_secret_" + phase[0], ss); out = o_hs(ss, a, b); m("prk_hs_" + phase[0], out); return out
def rk(ss, r, a, b):
    m("kem_shared_secret_" + phase[0], ss); out = o_rk(ss, r, a, b); m("prk_rk_" + phase[0], out); return out
def dec(dk, ct):
    m("kem_dk_seed_" + phase[0], dk); return o_dec(dk, ct)
H.prk_hs, H.prk_rk, S.kem_decaps = hs, rk, dec
p = Pair(); assert p.establish()
for k in (0,):
    e = p.I.epoch_keys[k]
    m("epoch0_key_i2r", e.key_i2r); m("epoch0_key_r2i", e.key_r2i); m("epoch0_rekey_secret", e.rekey_secret)
    del e
for i in range(20):
    p.I.send_app(1, b"a"); p.R.send_app(2, b"b")
p.run(40)
phase[0] = "epoch1"
p.I.start_rekey(); p.run(200)
assert p.I.send.epoch == 1 and p.R.send.epoch == 1 and 0 not in p.I.epoch_keys and 0 not in p.R.epoch_keys
e = p.I.epoch_keys[1]
m("epoch1_key_i2r", e.key_i2r); m("epoch1_key_r2i", e.key_r2i); m("epoch1_rekey_secret", e.rekey_secret)
del e
for i in range(20):
    p.I.send_app(1, b"c"); p.R.send_app(2, b"d")
p.run(40)
H.prk_hs, H.prk_rk, S.kem_decaps = o_hs, o_rk, o_dec
p.I.terminate("test teardown"); p.R.terminate("test teardown")
del p
gc.collect()
q = Pair(); assert q.establish()  # positive control: a live session whose key must be found
mask = os.urandom(32); out = ctypes.create_string_buffer(32)
V.check(L.zv_test_export_masked(q.I.send.key.h, mask, 32, out, 32), "export")
ctl = (mask.hex(), out.raw.hex())
gc.collect()
st = V.stats()
sys.stdout.write(json.dumps({"targets": targets, "ctl": ctl, "stats": st,
                             "core": resource.getrlimit(resource.RLIMIT_CORE)[1]}) + "\n") if True else None
sys.stdout.flush()
time.sleep(60)
'''.replace("json.dumps", "__import__('json').dumps")


def scan(pid, needle):
    """Returns (hit addresses, regions scanned)."""
    addrs, regions = [], 0
    with open("/proc/%d/maps" % pid) as maps, open("/proc/%d/mem" % pid, "rb", 0) as mem:
        for line in maps:
            m = re.match(r"([0-9a-f]+)-([0-9a-f]+) (\S+)", line)
            lo, hi, perms = int(m.group(1), 16), int(m.group(2), 16), m.group(3)
            if not perms.startswith("r") or "[vvar]" in line or "[vsyscall]" in line:
                continue
            regions += 1
            pos, step = lo, 1 << 22
            while pos < hi:
                try:
                    mem.seek(pos)
                    chunk = mem.read(min(step + len(needle) - 1, hi - pos))
                except OSError:
                    break
                i = chunk.find(needle)
                while i != -1:
                    addrs.append(pos + i)
                    i = chunk.find(needle, i + 1)
                pos += step
    return addrs, regions


def where(addrs, st):
    out = {"vault_arena": 0, "vault_stack": 0, "elsewhere": 0}
    for a in addrs:
        if st["arena_addr"] <= a < st["arena_addr"] + st["arena_len"]:
            out["vault_arena"] += 1
        elif st["stack_addr"] <= a < st["stack_addr"] + st["stack_len"]:
            out["vault_stack"] += 1
        else:
            out["elsewhere"] += 1
    return out


def smaps(pid, lo, length, need):
    size = locked = 0
    flags, cur = set(), False
    with open("/proc/%d/smaps" % pid) as f:
        for line in f:
            m = re.match(r"([0-9a-f]+)-([0-9a-f]+) ", line)
            if m:
                a, b = int(m.group(1), 16), int(m.group(2), 16)
                cur = a < lo + length and b > lo
            elif cur and line.startswith("Size:"):
                size += int(line.split()[1])
            elif cur and line.startswith("Locked:"):
                locked += int(line.split()[1])
            elif cur and line.startswith("VmFlags:"):
                flags |= set(line.split()[1:])
    ok = size * 1024 >= length and locked * 1024 >= length and set(need) <= flags
    return {"size_kb": size, "locked_kb": locked, "vmflags": sorted(flags), "required_vmflags": sorted(need),
            "locked_and_not_dumped": ok}


def main(out, control=False):
    env = dict(os.environ)
    if control:
        env["ZPQC_VAULT_LIB"] = os.environ.get("ZPQC_VAULT_CONTROL_LIB", "")
    code = CHILD % {"root": ROOT, "tests": os.path.join(ROOT, "tests")}
    child = subprocess.Popen([sys.executable, "-I", "-B", "-c", code], stdout=subprocess.PIPE, env=env)
    line = child.stdout.readline().decode()
    rep = {"test": "T-FS-02 (E2 memory inspection, E3 core dumps, Z3 locked vault memory)" +
           (" NEGATIVE CONTROL: stack scrub disabled" if control else ""), "library": env.get("ZPQC_VAULT_LIB")}
    if not line:
        child.kill()
        child.wait()
        rep.update(result="FAIL", error="child produced no report (rc %s)" % child.poll())
        json.dump(rep, open(out, "w"), indent=2)
        print("FAIL child")
        return
    info = json.loads(line)
    per, loc = {}, {}
    err = None
    st = info["stats"]
    try:
        for name, (mask_h, val_h) in info["targets"].items():
            k = bytearray(a ^ b for a, b in zip(bytes.fromhex(mask_h), bytes.fromhex(val_h)))
            addrs, regions = scan(child.pid, bytes(k))
            per[name], loc[name] = len(addrs), where(addrs, st)
            for i in range(len(k)):
                k[i] = 0
        k = bytearray(a ^ b for a, b in zip(bytes.fromhex(info["ctl"][0]), bytes.fromhex(info["ctl"][1])))
        caddrs, _ = scan(child.pid, bytes(k))
        ctl_hits, ctl_loc = len(caddrs), where(caddrs, st)
        for i in range(len(k)):
            k[i] = 0
        arena = smaps(child.pid, st["arena_addr"], st["arena_len"], ("lo", "dd", "wf"))
        stack = smaps(child.pid, st["stack_addr"], st["stack_len"], ("lo", "dd"))
        hits = sum(per.values())
    except PermissionError as e:
        hits, regions, ctl_hits, ctl_loc, arena, stack, err = None, 0, None, {}, None, None, \
            "ptrace permission denied: %s" % e
    finally:
        child.kill()
        child.wait()
    stack_residue = (hits or 0) + (ctl_loc.get("vault_stack", 0) if ctl_loc else 0)
    if hits is None:
        result = "NOT RUN"
    elif not ctl_loc.get("vault_arena"):
        result = "INVALID (positive control not found in the vault arena)"
    elif control:
        result = "DETECTS RESIDUE" if stack_residue > 0 else "NO RESIDUE OBSERVED"
    else:
        result = "PASS" if (hits == 0 and ctl_loc["vault_stack"] == 0 and ctl_loc["elsewhere"] == 0
                            and arena["locked_and_not_dumped"] and stack["locked_and_not_dumped"]
                            and st["vault_thread_heap_allocs"] == 0) else "FAIL"
    rep.update({"result": result, "targets_checked": sorted(per), "copies_found_in_child_memory": hits,
                "per_secret": per, "where_found": {k: v for k, v in loc.items() if sum(v.values())},
                "positive_control_copies_found": ctl_hits, "positive_control_where": ctl_loc,
                "positive_control_rule": "the live key must be found in the vault arena (both endpoints of the control "
                                         "session live in this process: expect 2) and nowhere else; a copy on the "
                                         "vault stack would mean the post-operation scrub did not run",
                "regions_scanned": regions, "error": err, "core_dump_hard_limit_in_child": info["core"],
                "vault_arena": arena, "vault_stack": stack,
                "vault_thread_heap_allocs": st["vault_thread_heap_allocs"], "vault_ops": st["ops"],
                "interpretation": "Observation of one process at one moment, after the protocol has finished with the "
                                  "targets. Zero copies means no surviving copy anywhere in readable memory (Python heap, "
                                  "native heap, vault arena, vault stack, other stacks); the positive control proves the "
                                  "scan finds a live key. The guarantee itself is structural: secrets exist only in the "
                                  "locked vault arena and the locked vault stack, slots are zeroized on release and the "
                                  "vault stack is overwritten after every operation."})
    json.dump(rep, open(out, "w"), indent=2)
    print(result, "copies=%s control=%s" % (hits, ctl_hits))


if __name__ == "__main__":
    main(sys.argv[1], "--control" in sys.argv[2:])
