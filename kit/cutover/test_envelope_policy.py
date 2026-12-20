#!/usr/bin/env python3
"""Envelope policy tests (T-ENV-01..11): P-256 baseline, PQC-R8 after a verified cutover chain, fail closed, no fallback.

Run by kit/cutover/run_cutover_qualification.py:
    python3 -I -B test_envelope_policy.py <repo_root> <results.json>
with ZPQC_VAULT_LIB set to a vault built from the cutover build, ZERVAN_CUTOVER_PKG to a verified copy of the cutover
build and ZERVAN_SRC_ROOT to a copy of the policy, module and wired tools (the runner sets all three). Each test runs in its own temporary copy of the parts
of the repository the policy reads (layer1/envelope, the two wired tools, ENVELOPE_POLICY.json and the cutover
build), so nothing in the repository is changed. The G5 key used here is generated fresh per run: a TEST key, never the
Human Gate's.
"""
import base64
import hashlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest

REPO = os.path.realpath(sys.argv[1]) if __name__ == "__main__" and len(sys.argv) > 2 else os.environ.get("ZERVAN_REPO", "")
PKG_REL = "candidates/pqc-r8-cutover"
SRC_ROOT = os.environ.get("ZERVAN_SRC_ROOT") or REPO  # where the policy, module and wired tools are copied from
PKG_SRC = os.environ.get("ZERVAN_CUTOVER_PKG") or os.path.join(REPO, PKG_REL)  # the cutover build (verified copy)
COPY = ("ENVELOPE_POLICY.json", "layer1/envelope/envelope_policy.py", "layer1/compiler/zervan_compiler.py",
        "kit/layer1/tools/validate_envelope.py")
_n = [0]


def load_module(path):
    _n[0] += 1
    name = f"envmod_{_n[0]}"
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


class Env:
    """One temporary repository copy per process (the cutover build's zpqc can be imported from one place only), reset
    before every test: baseline policy, no cutover/ records, cutover build restored from a pristine copy."""
    _shared = None

    def __init__(self):
        if Env._shared is None:
            root = tempfile.mkdtemp(prefix="envpol_")
            for rel in COPY:
                os.makedirs(os.path.dirname(os.path.join(root, rel)) or root, exist_ok=True)
                shutil.copy2(os.path.join(SRC_ROOT, rel), os.path.join(root, rel))
            pristine = tempfile.mkdtemp(prefix="envpkg_")
            shutil.copytree(PKG_SRC, os.path.join(pristine, "pkg"),
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "target"))
            Env._shared = (root, os.path.join(pristine, "pkg"))
        self.root, self.pristine = Env._shared
        pkg = os.path.join(self.root, PKG_REL)
        if os.path.isdir(pkg):
            shutil.rmtree(pkg)
        shutil.copytree(self.pristine, pkg)
        shutil.rmtree(os.path.join(self.root, "cutover"), ignore_errors=True)
        shutil.copy2(os.path.join(SRC_ROOT, "ENVELOPE_POLICY.json"), os.path.join(self.root, "ENVELOPE_POLICY.json"))
        self.E = load_module(os.path.join(self.root, "layer1", "envelope", "envelope_policy.py"))
        self.baseline = open(os.path.join(self.root, "ENVELOPE_POLICY.json"), "rb").read()

    def g5(self):
        self.E._g5(os.path.join(self.root, PKG_REL))
        from zpqc import g5, crypto  # noqa: E402  (the cutover build's, loaded by _g5)
        return g5, crypto

    def chain(self, window=(1000, 2000), sign_with=None, rollback="ab" * 32):
        g5, crypto = self.g5()
        sk, pk = crypto.dsa_generate()
        self.sk, self.pk = sk, pk
        pkg = open(os.path.join(self.root, PKG_REL, "SHA256SUMS.txt"), "rb").read()
        ver = open(os.path.join(self.root, PKG_REL, "zpqc", "g5.py"), "rb").read()
        tbr = g5.make_tbr(pk, "2026-12-20T00:00:00Z")
        ar = g5.make_ar(tbr, crypto.kid_of(pk), pkg, ver, rollback, "2026-12-20T00:00:00Z")
        cr = g5.make_record("activate", ar, hashlib.sha256(pkg).hexdigest(), rollback, window[0], window[1])
        sig = g5.sign_record(sign_with or sk, cr, g5.CTX_CUTOVER)
        os.makedirs(os.path.join(self.root, "cutover"), exist_ok=True)
        for n, b in (("AR.json", ar), ("TBR.json", tbr), ("CR.json", cr), ("CR.sig", sig)):
            open(os.path.join(self.root, "cutover", n), "wb").write(b)
        self.ar_sha = hashlib.sha256(ar).hexdigest()
        return self.policy(activated=(window[0] + window[1]) // 2)

    def rollback(self, window=(3000, 4000), at=3500, ctx=None, sign_with=None, action="rollback"):
        """Write a Rollback Record for the current chain, sign it and switch the policy to the P-256 rollback form."""
        g5, crypto = self.g5()
        ar = open(os.path.join(self.root, "cutover", "AR.json"), "rb").read()
        a = json.loads(ar)
        rr = g5.make_record(action, ar, a["pqc_package_sha256"], a["rollback_package_sha256"], window[0], window[1])
        sig = g5.sign_record(sign_with or self.sk, rr, ctx or g5.CTX_ROLLBACK)
        open(os.path.join(self.root, "cutover", "RR.json"), "wb").write(rr)
        open(os.path.join(self.root, "cutover", "RR.sig"), "wb").write(sig)
        p = json.loads(open(os.path.join(self.root, "ENVELOPE_POLICY.json"), "rb").read())
        p.update(active="P-256", disabled=[], rollback={"rollback_record": "cutover/RR.json",
                                                         "rollback_signature": "cutover/RR.sig", "rolled_back_utc": at})
        self.write(self.E.canonical(p))

    def policy(self, activated, **over):
        p = {"active": "PQC-R8", "disabled": ["ECDSA-SHA512", "P-256", "RSA-PSS-SHA512"],
             "policy": "ZERVAN-ENVELOPE-POLICY-v1", "package": PKG_REL,
             "cutover": {"anchor_record": "cutover/AR.json", "trust_bootstrap_record": "cutover/TBR.json",
                         "cutover_record": "cutover/CR.json", "cutover_signature": "cutover/CR.sig",
                         "offline_ar_sha256": self.ar_sha, "activated_utc": activated}}
        for k, v in over.items():
            if k in p["cutover"]:
                p["cutover"][k] = v
            else:
                p[k] = v
        self.write(self.E.canonical(p))
        return p

    def write(self, raw: bytes):
        open(os.path.join(self.root, "ENVELOPE_POLICY.json"), "wb").write(raw)

    def tools(self):
        return (load_module(os.path.join(self.root, "layer1", "compiler", "zervan_compiler.py")),
                load_module(os.path.join(self.root, "kit", "layer1", "tools", "validate_envelope.py")))

    def close(self):
        pol = os.path.join(self.root, "ENVELOPE_POLICY.json")
        if os.path.islink(pol):
            os.remove(pol)


def ec_key():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    k = ec.generate_private_key(ec.SECP256R1())
    priv = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    pub = k.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    return k, priv, pub


class EnvelopePolicy(unittest.TestCase):
    def setUp(self):
        self.env = Env()
        self.E = self.env.E

    def tearDown(self):
        self.env.close()

    def refused_everywhere(self, why):
        R = self.env.root
        with self.assertRaises(self.E.PolicyError, msg=why):
            self.E.load(R)
        for alg in self.E.CLASSICAL:
            with self.assertRaises(self.E.PolicyError, msg=why + " (no fallback to " + alg + ")"):
                self.E.require_classical(alg, R)
        with self.assertRaises(self.E.PolicyError, msg=why + " (no PQC either)"):
            self.E.require_pqc(R)

    def test_T_ENV_01_baseline_is_p256(self):
        """The committed policy is the P-256 baseline: classical allowed, ML-DSA envelopes refused."""
        self.assertEqual(self.E.load(self.env.root)["active"], "P-256")
        for alg in self.E.CLASSICAL:
            self.E.require_classical(alg, self.env.root)
        with self.assertRaises(self.E.PolicyError):
            self.E.require_pqc(self.env.root)

    def test_T_ENV_02_missing_or_linked_policy_refuses_everything(self):
        os.remove(os.path.join(self.env.root, "ENVELOPE_POLICY.json"))
        self.refused_everywhere("missing policy")
        other = os.path.join(self.env.root, "elsewhere.json")
        open(other, "wb").write(self.env.baseline)
        os.symlink(other, os.path.join(self.env.root, "ENVELOPE_POLICY.json"))
        self.refused_everywhere("policy that is a link")

    def test_T_ENV_03_baseline_only_byte_for_byte(self):
        for raw in (self.env.baseline.rstrip(b"\n"), self.env.baseline.replace(b":", b": "),
                    b'{"policy":"ZERVAN-ENVELOPE-POLICY-v1","active":"P-256","disabled":[]}\n',
                    b'{"active":"P-256","disabled":[],"extra":1,"policy":"ZERVAN-ENVELOPE-POLICY-v1"}\n',
                    b'{"active":"P-256","disabled":["RSA-PSS-SHA512"],"policy":"ZERVAN-ENVELOPE-POLICY-v1"}\n',
                    b"not json\n", b""):
            self.env.write(raw)
            self.refused_everywhere(f"altered baseline {raw[:40]!r}")

    def test_T_ENV_04_verified_cutover_switches_to_pqc_and_disables_classical(self):
        self.env.chain()
        R = self.env.root
        self.assertEqual(self.E.load(R)["active"], "PQC-R8")
        for alg in self.E.CLASSICAL:
            with self.assertRaises(self.E.PolicyError):
                self.E.require_classical(alg, R)
        body, sigobj = self.E.pqc_sign_manifest({"a": 1, "b": "x"}, self.env.sk, self.env.pk, R)
        self.assertTrue(self.E.pqc_verify_manifest(self.env.pk, body, sigobj, R))
        with self.assertRaises(Exception):
            self.E.pqc_verify_manifest(self.env.pk, body.replace(b'"x"', b'"y"'), sigobj, R)

    def test_T_ENV_05_broken_chain_refuses_everything(self):
        """Every way the cutover chain can fail refuses all envelope operations; none falls back to P-256."""
        g5, crypto = self.env.g5()
        cases = []
        self.env.chain()
        good = self.env.ar_sha

        def case(why, fn):
            self.env.chain()
            fn()
            cases.append(why)
            self.refused_everywhere(why)

        case("offline AR hash differs", lambda: self.env.policy(1500, offline_ar_sha256="00" * 32))
        case("AR altered", lambda: open(os.path.join(self.env.root, "cutover", "AR.json"), "ab").write(b" "))
        case("TBR altered", lambda: open(os.path.join(self.env.root, "cutover", "TBR.json"), "ab").write(b" "))
        case("CR altered", lambda: open(os.path.join(self.env.root, "cutover", "CR.json"), "ab").write(b" "))
        case("signature altered", lambda: open(os.path.join(self.env.root, "cutover", "CR.sig"), "r+b").write(b"\x00\x01"))
        case("activation time before the window", lambda: self.env.policy(999))
        case("activation time after the window", lambda: self.env.policy(2001))
        case("cutover build file changed", lambda: open(os.path.join(self.env.root, PKG_REL, "zpqc", "session.py"),
                                                       "a").write("\n"))
        case("cutover build G5 verifier changed", lambda: open(os.path.join(self.env.root, PKG_REL, "zpqc", "g5.py"),
                                                              "a").write("\n"))
        case("P-256 not listed as disabled",
             lambda: self.env.policy(1500, disabled=["ECDSA-SHA512", "RSA-PSS-SHA512"]))
        case("other package named", lambda: self.env.policy(1500, package="candidates/pqc-r8"))
        case("extra policy field", lambda: self.env.policy(1500, note="x"))
        case("record path outside the repository", lambda: self.env.policy(1500, cutover_signature="../CR.sig"))
        case("policy not canonical", lambda: self.env.write(open(os.path.join(self.env.root, "ENVELOPE_POLICY.json"),
                                                                 "rb").read().replace(b",", b", ")))
        self.assertEqual(len(cases), 14)
        self.assertTrue(good)

    def test_T_ENV_06_signed_by_another_key(self):
        """A CR signed by any key other than the one in the anchored TBR is refused."""
        g5, crypto = self.env.g5()
        other, _ = crypto.dsa_generate()
        self.env.chain(sign_with=other)
        self.refused_everywhere("CR signed by a key that is not the anchored G5 key")

    def test_T_ENV_07_wired_tools_follow_the_policy(self):
        """The manifest signer (layer1 compiler) and the envelope validator (kit) work under P-256 and refuse after cutover."""
        import hashlib as h
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        k, priv, pub = ec_key()
        comp, val = self.env.tools()
        digest = h.sha512(b"payload").digest()
        res, _ = comp.sign_sha512_digest(digest, "ECDSA-SHA512", priv)
        self.assertEqual(res.alg, "ECDSA-SHA512")
        sig = k.sign(b"payload", ec.ECDSA(hashes.SHA512()))
        val.verify_signature(pub, b"payload", base64.b64encode(sig).decode())
        self.env.chain()
        comp, val = self.env.tools()
        with self.assertRaises(Exception) as e1:
            comp.sign_sha512_digest(digest, "ECDSA-SHA512", priv)
        self.assertIn("refused", str(e1.exception))
        with self.assertRaises(Exception) as e2:
            val.verify_signature(pub, b"payload", base64.b64encode(sig).decode())
        self.assertIn("refused", str(e2.exception))

    def test_T_ENV_08_rsa_refused_after_cutover(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        k = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        priv = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                               serialization.NoEncryption())
        comp, _ = self.env.tools()
        comp.sign_sha512_digest(hashlib.sha512(b"x").digest(), "RSA-PSS-SHA512", priv)
        self.env.chain()
        comp, _ = self.env.tools()
        with self.assertRaises(Exception):
            comp.sign_sha512_digest(hashlib.sha512(b"x").digest(), "RSA-PSS-SHA512", priv)

    def test_T_ENV_09_cutover_cannot_be_undone_by_restoring_the_baseline(self):
        """After a cutover, the baseline bytes are refused, with or without the cutover/ folder still present."""
        self.env.chain()
        self.env.write(self.env.baseline)
        self.refused_everywhere("baseline restored while cutover/ exists")

    def test_T_ENV_10_signed_rollback_restores_p256(self):
        """A Rollback Record signed with the G5 key under the rollback context, inside its window, brings P-256 back;
        PQC is then refused. Wrong context, wrong key, wrong action or a time outside the window: refused everywhere."""
        R = self.env.root
        self.env.chain()
        self.env.rollback()
        pol = self.E.load(R)
        self.assertEqual((pol["active"], pol.get("rolled_back")), ("P-256", True))
        for alg in self.E.CLASSICAL:
            self.E.require_classical(alg, R)
        with self.assertRaises(self.E.PolicyError):
            self.E.require_pqc(R)
        g5, crypto = self.env.g5()
        other, _ = crypto.dsa_generate()
        for why, kw in (("signed under the cutover context", {"ctx": g5.CTX_CUTOVER}),
                        ("signed by another key", {"sign_with": other}),
                        ("record says activate", {"action": "activate"}),
                        ("time before the window", {"at": 2999}),
                        ("time after the window", {"at": 4001})):
            self.env.chain()
            self.env.rollback(**kw)
            self.refused_everywhere("rollback " + why)

    def test_T_ENV_11_history_remembers_a_cutover(self):
        """In a Git work tree, deleting cutover/ and restoring the baseline does not undo a cutover: cutover/CR.json in
        HEAD's history is enough to refuse the baseline."""
        import subprocess
        R = self.env.root
        g = lambda *a: subprocess.run(["git", "-C", R, "-c", "user.name=t", "-c", "user.email=t@t", *a],  # noqa: E731
                                      capture_output=True, text=True, check=True)
        try:
            g("init", "-q", "-b", "main")
            g("add", "-A")
            g("commit", "-qm", "baseline")
            self.assertEqual(self.E.load(R)["active"], "P-256")
            self.env.chain()
            g("add", "-A")
            g("commit", "-qm", "cutover")
            shutil.rmtree(os.path.join(R, "cutover"))
            self.env.write(self.env.baseline)
            g("add", "-A")
            g("commit", "-qm", "quiet revert")
            self.refused_everywhere("baseline restored and cutover/ deleted, but the cutover is in history")
        finally:
            shutil.rmtree(os.path.join(R, ".git"), ignore_errors=True)


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        return 64
    results = []

    class Res(unittest.TextTestResult):
        def addSuccess(self, t):
            super().addSuccess(t)
            results.append({"test": t.id().split(".")[-1], "result": "PASS", "detail": ""})

        def addFailure(self, t, err):
            super().addFailure(t, err)
            results.append({"test": t.id().split(".")[-1], "result": "FAIL", "detail": str(err[1])[:300]})

        def addError(self, t, err):
            super().addError(t, err)
            results.append({"test": t.id().split(".")[-1], "result": "FAIL", "detail": repr(err[1])[:300]})

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(EnvelopePolicy)
    unittest.TextTestRunner(resultclass=Res, verbosity=2, stream=sys.stdout).run(suite)
    with open(sys.argv[2], "w", encoding="utf-8") as f:
        json.dump({"tests": results, "total": len(results),
                   "passed": sum(1 for r in results if r["result"] == "PASS")}, f, indent=1)
    return 0 if results and all(r["result"] == "PASS" for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
