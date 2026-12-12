"""R5 native vault: opaque typed handles, label-bound derivation, lifecycle, locked memory (Z3), fork wipe."""
import ctypes
import gc
import os
import re
import unittest

from helpers import Pair, crypto, V, import_secret  # noqa
from zpqc.vault import K_SS, K_PRK, K_KEY, K_PFX


def smaps_for(lo, length):
    """Merged /proc/self/smaps entries overlapping [lo, lo+length): size, locked kB and the union of VmFlags."""
    size = locked = 0
    flags = set()
    cur = None
    with open("/proc/self/smaps") as f:
        for line in f:
            m = re.match(r"([0-9a-f]+)-([0-9a-f]+) ", line)
            if m:
                a, b = int(m.group(1), 16), int(m.group(2), 16)
                cur = a < lo + length and b > lo
                continue
            if not cur:
                continue
            if line.startswith("Size:"):
                size += int(line.split()[1])
            elif line.startswith("Locked:"):
                locked += int(line.split()[1])
            elif line.startswith("VmFlags:"):
                flags |= set(line.split()[1:])
    return size, locked, flags


class Vault(unittest.TestCase):
    def test_T_VLT_01_handles_opaque_and_typed(self):
        k = import_secret(K_KEY, bytes(range(32)))
        self.assertFalse(hasattr(k, "get"))
        out = ctypes.create_string_buffer(48)
        fin = crypto.label("finished R") + b"x"
        # a traffic key is not a PRK: the vault itself refuses (not only the Python wrapper)
        self.assertEqual(V.lib().zv_finmac(k.h, fin, len(fin), b"d", 1, out, 48), V.E_KIND)
        h = k.h
        k.zeroize()
        self.assertEqual(V.lib().zv_kind(h), V.E_HANDLE)  # use after zeroize
        k2 = import_secret(K_KEY, bytes(32))
        self.assertNotEqual(k2.h, h)  # generation counter: an old handle never names a new secret
        self.assertEqual(V.lib().zv_kind(h), V.E_HANDLE)
        with self.assertRaises(V.VaultError):
            crypto.aead_seal(k, import_secret(K_PFX, bytes(4)), 0, b"", b"")

    def test_T_VLT_02_derivations_bound_to_labels(self):
        prk = import_secret(K_PRK, bytes(48))
        h = ctypes.c_uint64(0)
        out = ctypes.create_string_buffer(48)
        fin = crypto.label("finished R") + b"x"
        key = crypto.label("key i2r") + b"x"
        self.assertEqual(V.lib().zv_expand(prk.h, fin, len(fin), K_KEY, ctypes.byref(h)), V.E_ARG)
        self.assertEqual(V.lib().zv_expand(prk.h, key, len(key), K_PFX, ctypes.byref(h)), V.E_ARG)
        self.assertEqual(V.lib().zv_expand(prk.h, key, len(key), K_SS, ctypes.byref(h)), V.E_KIND)
        self.assertEqual(V.lib().zv_sid(prk.h, key, len(key), out, 16), V.E_ARG)  # no public output of a key
        self.assertEqual(V.lib().zv_finmac(prk.h, key, len(key), b"d", 1, out, 48), V.E_ARG)
        self.assertEqual(V.lib().zv_expand(prk.h, key, len(key), K_KEY, ctypes.byref(h)), V.OK)
        V.Secret(h.value, K_KEY).zeroize()

    def test_T_VLT_03_lifecycle_no_leak_no_heap(self):
        gc.collect()
        before = V.stats()
        for _ in range(2):
            p = Pair()
            self.assertTrue(p.establish())
            p.I.send_app(1, b"x")
            p.I.start_rekey()
            p.run(200)
            self.assertEqual(p.I.send.epoch, 1)
            p.I.terminate("t")
            p.R.terminate("t")
            del p
        gc.collect()
        after = V.stats()
        self.assertEqual(after["init_rc"], 0)
        self.assertEqual(after["slots_in_use"], before["slots_in_use"], "secrets left in the vault after teardown")
        self.assertEqual(after["vault_thread_heap_allocs"], 0, "the vault thread allocated on the heap")
        self.assertGreater(after["ops"], before["ops"])

    def test_T_VLT_04_vault_memory_locked_and_not_dumped(self):
        st = V.stats()
        # the stack is deliberately not wipe-on-fork: glibc keeps the thread descriptor there (see lib.rs)
        for lo, n, need in ((st["arena_addr"], st["arena_len"], ("lo", "dd", "wf")),
                            (st["stack_addr"], st["stack_len"], ("lo", "dd"))):
            size, locked, flags = smaps_for(lo, n)
            self.assertGreaterEqual(size * 1024, n)
            self.assertGreaterEqual(locked * 1024, n, "not fully locked: %d of %d kB" % (locked, n // 1024))
            for f in need:
                self.assertIn(f, flags, "VmFlags missing %s" % f)

    def test_T_VLT_05_fork_child_sees_wiped_vault(self):
        """Forks while another thread keeps the vault busy (R5 correction 1: a fork child crashed on glibc 2.43).
        Every child must exit normally, see an all-zero arena and get a refusal from the vault."""
        import threading
        import warnings
        live = import_secret(K_KEY, b"\xa5" * 32)
        pfx = import_secret(K_PFX, bytes(4))
        st = V.stats()
        stop = threading.Event()

        def busy():
            while not stop.is_set():
                crypto.aead_seal(live, pfx, 1, b"x" * 64, b"a")
        t = threading.Thread(target=busy)
        t.start()
        codes = []
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", DeprecationWarning)  # fork() with threads: intended here
                for _ in range(20):
                    pid = os.fork()
                    if pid == 0:
                        try:
                            b = ctypes.string_at(st["arena_addr"], st["arena_len"])
                            refused = V.lib().zv_kind(live.h) == V.E_INIT
                            os._exit(0 if b.count(0) == len(b) and refused else 1)
                        except BaseException:  # noqa: BLE001
                            os._exit(2)
                    _, status = os.waitpid(pid, 0)
                    codes.append(os.waitstatus_to_exitcode(status))
        finally:
            stop.set()
            t.join()
        self.assertEqual(codes, [0] * 20)
        self.assertTrue(live.alive)
        self.assertEqual(V.lib().zv_kind(live.h), K_KEY)  # parent vault still works after the forks


if __name__ == "__main__":
    unittest.main()
