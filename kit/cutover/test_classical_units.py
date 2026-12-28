#!/usr/bin/env python3
"""Classical (pre-cutover) signing: refused on the live envelope, correct in the historical one.

    python3 -I -B kit/cutover/test_classical_units.py          needs the cryptography package

Run by kit/deploy/test_deployment.py, and so by the envelope-state job. Two contexts, never mixed:
  live        this repository as it stands: ENVELOPE_POLICY.json says PQC-R8. Nothing is stubbed or overridden. Classical signing
              and classical verification must be refused for exactly that reason, and a refused manifest must be left as it was.
  historical  a temporary repository with the real policy module, compiler and validator, and the policy file Zero had before its
              cutover (commit 4ed8cc7, byte for byte). Only there is the correctness of the classical code tested.
Every key is made in memory for one test. None is written, printed or reused. The live policy file is compared before and after.
"""
import base64
import copy
import hashlib
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
sys.path.insert(0, os.path.join(REPO, "layer1"))
from compiler.zervan_compiler import sign_manifest  # noqa: E402  the live compiler
from tools.keygen import gen_ecdsa_p384, gen_rsa_3072  # noqa: E402

POLICY = "ENVELOPE_POLICY.json"
BEFORE_CUTOVER = b'{"active":"P-256","disabled":[],"policy":"ZERVAN-ENVELOPE-POLICY-v1"}\n'
FILES = ("layer1/envelope/envelope_policy.py", "layer1/compiler/zervan_compiler.py", "kit/layer1/tools/validate_envelope.py")
MANIFEST = {"b": 2, "a": "x", "list": [3, 1], "none": None}
CANONICAL = b'{"a":"x","b":2,"list":[3,1],"none":null}'       # written by hand from crypto/canonicalization/envelope_v1.md
_loaded = [0]


def load(root, rel):
    _loaded[0] += 1
    spec = importlib.util.spec_from_file_location(f"classical_unit_{_loaded[0]}", os.path.join(root, rel))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def live_policy():
    with open(os.path.join(REPO, POLICY), "rb") as f:
        return f.read()


class ClassicalUnits(unittest.TestCase):
    ran = {}

    def __getattribute__(self, name):
        """Counts the assertions that each test really makes."""
        if name.startswith("assert"):
            test = object.__getattribute__(self, "_testMethodName")
            ClassicalUnits.ran[test] = ClassicalUnits.ran.get(test, 0) + 1
        return object.__getattribute__(self, name)

    def setUp(self):
        self.policy = live_policy()

    def tearDown(self):
        self.assertEqual(live_policy(), self.policy, "the live policy file changed")

    def historical(self):
        root = tempfile.mkdtemp(prefix="classical_")
        self.addCleanup(shutil.rmtree, root, True)
        for rel in FILES:
            os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
            shutil.copyfile(os.path.join(REPO, rel), os.path.join(root, rel))
        with open(os.path.join(root, POLICY), "wb") as f:
            f.write(BEFORE_CUTOVER)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        for a in (("init", "-q"), ("add", "-A"), ("commit", "-qm", "before the cutover")):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *a], cwd=root, check=True,
                           env=dict(env, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1"), capture_output=True)
        self.assertEqual(load(root, FILES[0]).load(root), {"active": "P-256", "state": "baseline", "disabled": []})
        return load(root, FILES[1]), load(root, FILES[2])

    def refused(self, call, alg):
        try:
            call()
        except Exception as e:
            self.assertEqual((type(e).__name__, str(e)), (
                "PolicyError", f"{alg} refused: the active envelope is PQC-R8 and classical signatures are disabled"))
        else:
            self.fail(f"{alg} was not refused on the live envelope")

    def test_generated_keys(self):
        from cryptography.hazmat.primitives.asymmetric import ec, rsa
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_pem_private_key
        for generate in (gen_ecdsa_p384, gen_rsa_3072):
            private, public = generate()
            key = load_pem_private_key(private, None)
            self.assertEqual(key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo), public)
            if generate is gen_ecdsa_p384:
                self.assertIsInstance(key.curve, ec.SECP384R1)
            else:
                self.assertIsInstance(key, rsa.RSAPrivateKey)
                self.assertEqual((key.key_size, key.public_key().public_numbers().e), (3072, 65537))
            self.assertNotEqual(generate()[1], public, "the same key twice")

    def test_live_signing_is_refused(self):
        self.assertIn(b'"active":"PQC-R8"', self.policy)
        for alg, generate in (("ECDSA-SHA512", gen_ecdsa_p384), ("RSA-PSS-SHA512", gen_rsa_3072)):
            manifest = copy.deepcopy(MANIFEST)
            private = generate()[0]
            self.refused(lambda: sign_manifest(manifest, private, alg), alg)
            self.assertEqual(manifest, MANIFEST, "a refused manifest was changed")

    def test_live_verification_is_refused(self):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.serialization import load_pem_private_key
        private, public = gen_ecdsa_p384()
        signature = base64.b64encode(load_pem_private_key(private, None).sign(CANONICAL, ec.ECDSA(hashes.SHA512()))).decode()
        validator = load(REPO, FILES[2])
        self.refused(lambda: validator.verify_signature(public, CANONICAL, signature), "ECDSA-SHA512")

    def test_historical_signing_is_correct(self):
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec, padding
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_pem_public_key
        compiler, _ = self.historical()
        pss = padding.PSS(mgf=padding.MGF1(hashes.SHA512()), salt_length=64)
        for alg, generate, scheme in (("ECDSA-SHA512", gen_ecdsa_p384, (ec.ECDSA(hashes.SHA512()),)),
                                      ("RSA-PSS-SHA512", gen_rsa_3072, (pss, hashes.SHA512()))):
            private, public = generate()
            key = load_pem_public_key(public)
            spki = key.public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
            signed = compiler.sign_manifest(copy.deepcopy(MANIFEST), private, alg)
            entry, = signed["crypto"]["signatures"]
            signature = base64.b64decode(entry.pop("signature_b64"), validate=True)
            self.assertEqual(signed, {**MANIFEST, "crypto": {
                "signed_hash": "sha512:" + hashlib.sha512(CANONICAL).hexdigest(),
                "signatures": [{"role": "engine", "alg": alg, "signer_key_id": "sha512:" + hashlib.sha512(spki).hexdigest()}]}})
            for data, good in ((CANONICAL, True), (CANONICAL.replace(b"2", b"3"), False)):
                try:
                    key.verify(signature, data, *scheme)            # the cryptography package, not Zero's code
                    result = True
                except InvalidSignature:
                    result = False
                self.assertIs(result, good, (alg, data))

    def test_historical_verification_is_correct(self):
        compiler, validator = self.historical()
        private, public = gen_ecdsa_p384()
        entry, = compiler.sign_manifest(copy.deepcopy(MANIFEST), private)["crypto"]["signatures"]
        self.assertIsNone(validator.verify_signature(public, CANONICAL, entry["signature_b64"]))
        with self.assertRaisesRegex(ValueError, "^signature verification failed$"):
            validator.verify_signature(public, CANONICAL + b" ", entry["signature_b64"])


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(ClassicalUnits)
    result = unittest.TextTestRunner(stream=sys.stderr, verbosity=0).run(suite)
    bad = {t.id().rsplit(".", 1)[-1] for t, _ in (*result.failures, *result.errors, *result.skipped)}
    for name, count in sorted(ClassicalUnits.ran.items()):
        print(f"{'FAIL' if name in bad else 'PASS'}  {name}: {count} assertions made")
    print(f"{result.testsRun - len(bad)}/{result.testsRun} classical tests passed")
    sys.exit(0 if result.wasSuccessful() and not result.skipped else 1)
