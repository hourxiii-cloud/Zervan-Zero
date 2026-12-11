"""T-FS-02 / E2: does secret material survive zeroization in process memory?
A child process runs a session (handshake + rekey to epoch 1 + drain), sends the parent its epoch-0 traffic key
XOR-masked, zeroizes, runs gc, then waits. The parent unmasks the key in its OWN memory and scans the child's
readable memory through /proc/<pid>/mem. Any hit means a live copy survived zeroization.
Writes JSON to argv[1]."""
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CHILD = r'''
import gc, os, sys, time, resource
sys.path.insert(0, %(tests)r); sys.path.insert(0, %(root)r)
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))  # E3: core dumps disabled for this process
from helpers import Pair
from zpqc import handshake as H, session as S
mask = os.urandom(48)
def m(b): return bytes(a ^ c for a, c in zip(b, mask)).hex()
targets = {}
_orig = H.prk_hs
def spy(ss, ni, nr):
    out = _orig(ss, ni, nr)
    targets.setdefault("kem_shared_secret_epoch0", m(ss)); targets.setdefault("prk_hs_epoch0", m(out))
    return out
H.prk_hs = spy; S.H.prk_hs = spy
p = Pair(); p.establish()
H.prk_hs = _orig; S.H.prk_hs = _orig
e0 = p.I.epoch_keys[0]
targets["epoch0_key_i2r"] = m(e0.key_i2r.get()); targets["epoch0_key_r2i"] = m(e0.key_r2i.get())
targets["epoch0_rekey_secret"] = m(e0.rekey_secret.get())
del e0
p.I.start_rekey(); p.run(200)
assert p.I.send.epoch == 1 and 0 not in p.I.epoch_keys and 0 not in p.R.epoch_keys
p.I.terminate("test teardown"); p.R.terminate("test teardown")
del p
q = Pair(); q.establish()  # positive control: a live session whose key must be found
kq = q.I.send.key.get()
ctl = bytes(a ^ b for a, b in zip(kq, mask)).hex()
del kq
gc.collect()
import json as _j
sys.stdout.write(_j.dumps({"mask": mask.hex(), "targets": targets, "core": resource.getrlimit(resource.RLIMIT_CORE)[1], "ctl": ctl}) + "\n")
sys.stdout.flush()
time.sleep(30)
'''


def scan(pid, needle):
    hits = 0
    regions = 0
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
                    chunk = mem.read(min(step + 31, hi - pos))
                except OSError:
                    break
                hits += chunk.count(needle) if pos + step >= hi else chunk[:step + 31].count(needle)
                pos += step
    return hits, regions


def main(out):
    code = CHILD % {"root": ROOT, "tests": os.path.join(ROOT, "tests")}
    child = subprocess.Popen([sys.executable, "-I", "-B", "-c", code], stdout=subprocess.PIPE)
    info = json.loads(child.stdout.readline().decode())
    mask, core = bytes.fromhex(info["mask"]), info["core"]
    def unmask(h):
        b = bytes.fromhex(h)
        return bytearray(a ^ c for a, c in zip(b, mask))
    per = {}
    try:
        for name, h in info["targets"].items():
            k = unmask(h)
            per[name], regions = scan(child.pid, bytes(k))
            for i in range(len(k)):
                k[i] = 0
        key = unmask(info["ctl"])
        ctl_hits, _ = scan(child.pid, bytes(key))
        hits = sum(per.values())
        err = None
    except PermissionError as e:
        hits, regions, ctl_hits, err = None, 0, None, "ptrace permission denied: %s" % e
    finally:
        for i in range(len(key)):
            key[i] = 0
        child.kill()
        child.wait()
    if hits is None or not ctl_hits:
        result = "NOT RUN" if hits is None else "INVALID (positive control not found)"
    else:
        result = "PASS" if hits == 0 else "FAIL"
    rep = {"test": "T-FS-02 (E2 memory inspection, E3 core dumps)", "result": result,
           "secrets": "epoch-0 KEM shared secret, PRK_hs, both traffic keys and rekey_secret(0); checked after rekey to epoch 1, drain, terminate and gc",
           "copies_found_in_child_memory": hits,
           "per_secret": per,
           "positive_control_copies_found": ctl_hits, "regions_scanned": regions, "error": err,
           "core_dump_hard_limit_in_child": core,
           "page_locking": "NOT IMPLEMENTED in this candidate (Z3 not met)",
           "interpretation": "Observation of one process at one moment. Zero copies means no live copy was found in "
                             "readable memory in this run; the positive control proves the scan finds live keys. "
                             "It is NOT a guarantee: Python cannot force-wipe immutable bytes or library-internal "
                             "buffers, so criterion Z2 (guaranteed cleansing) remains unmet by design in this "
                             "Python candidate."}
    json.dump(rep, open(out, "w"), indent=2)
    print(result, "copies=%s" % hits)


if __name__ == "__main__":
    main(sys.argv[1])
