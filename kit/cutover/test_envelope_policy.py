#!/usr/bin/env python3
"""Envelope policy and anchor tests (T-ENV-01..20): baseline, indeterminate, activation, G5 rollback, G5 abort.

Run by kit/cutover/run_cutover_qualification.py:
    python3 -I -B test_envelope_policy.py <repo_root> <results.json>
with ZPQC_VAULT_LIB set to a vault built from the cutover build (used only to make test keys and signatures),
ZERVAN_CUTOVER_PKG set to a verified copy of the cutover build and ZERVAN_SRC_ROOT set to a copy of the policy, module,
wired tools and anchor checker (the runner sets all three). Tests run in one temporary repository copy, reset before
every test, so nothing in the repository changes. The copy is a full (non-shallow) Git repository with the baseline
committed, so the baseline is verifiable. The G5 key here is a fresh TEST key, never the Human Gate's.
"""
import base64
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

REPO = os.path.realpath(sys.argv[1]) if __name__ == "__main__" and len(sys.argv) > 2 else os.environ.get("ZERVAN_REPO", "")
PKG_REL = "candidates/pqc-r8-cutover"
SRC_ROOT = os.environ.get("ZERVAN_SRC_ROOT") or REPO
PKG_SRC = os.environ.get("ZERVAN_CUTOVER_PKG") or os.path.join(REPO, PKG_REL)
COPY = ("ENVELOPE_POLICY.json", "layer1/envelope/envelope_policy.py", "layer1/compiler/zervan_compiler.py",
        "kit/layer1/tools/validate_envelope.py", "kit/cutover/verify_envelope_state.py")
BASELINE = b'{"active":"P-256","disabled":[],"policy":"ZERVAN-ENVELOPE-POLICY-v1"}\n'
ABORT = {"ABORT.json": "abort_record", "ABORT.sig": "abort_signature"}
ANCHOR = {"AR.json": "anchor_record", "TBR.json": "trust_bootstrap_record", "CR.json": "cutover_record",
          "CR.sig": "cutover_signature", "EVIDENCE.json": "evidence", "EVIDENCE.sig": "evidence_signature"}
_n = [0]


def load_module(path):
    _n[0] += 1
    name = f"envmod_{_n[0]}"
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


class Env:
    """One temporary repository copy per process (the cutover build's zpqc can be imported from one place only), reset
    before every test: baseline policy fixture, no cutover/ records, no .git, code and cutover build restored."""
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
            src = {rel: open(os.path.join(root, rel), "rb").read() for rel in COPY if rel != "ENVELOPE_POLICY.json"}
            Env._shared = (root, os.path.join(pristine, "pkg"), src)
        self.root, self.pristine, src = Env._shared
        for rel, b in src.items():
            open(os.path.join(self.root, rel), "wb").write(b)
        pkg = os.path.join(self.root, PKG_REL)
        if os.path.isdir(pkg):
            shutil.rmtree(pkg)
        shutil.copytree(self.pristine, pkg)
        shutil.rmtree(os.path.join(self.root, "cutover"), ignore_errors=True)
        shutil.rmtree(os.path.join(self.root, ".git"), ignore_errors=True)
        pol = os.path.join(self.root, "ENVELOPE_POLICY.json")
        if os.path.islink(pol):
            os.remove(pol)
        open(pol, "wb").write(BASELINE)  # the baseline fixture, whatever the committed state is (F-03)
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git("commit", "-qm", "baseline fixture")
        self.E = load_module(os.path.join(self.root, "layer1", "envelope", "envelope_policy.py"))
        self.S = load_module(os.path.join(self.root, "kit", "cutover", "verify_envelope_state.py"))
        self.baseline = BASELINE
        self.releases, self.blobs = [], {}

    def git(self, *a, root=None):
        return subprocess.run(["git", "-C", root or self.root, "-c", "user.name=t", "-c", "user.email=t@t",
                               "-c", "commit.gpgsign=false", *a], capture_output=True, text=True, check=True).stdout

    def g5(self):
        """The cutover build's own crypto (test key generation and signing only)."""
        root = os.path.join(self.root, PKG_REL)
        if "zpqc" not in sys.modules:
            sys.path.insert(0, root)
        from zpqc import g5, crypto  # noqa: E402
        if sys.path and sys.path[0] == root:
            sys.path.pop(0)
        return g5, crypto

    def put(self, name, b):
        os.makedirs(os.path.join(self.root, "cutover"), exist_ok=True)
        open(os.path.join(self.root, "cutover", name), "wb").write(b)

    def chain(self, window=(1000, 2000), at=None, sign_with=None, rollback="ab" * 32, ev=None, ev_ctx=None):
        """A complete, valid activation: G5 test key, TBR, AR, CR, evidence, and the anchor release (fake)."""
        g5, crypto = self.g5()
        sk, pk = crypto.dsa_generate()
        self.sk, self.pk = sk, pk
        pkg = open(os.path.join(self.root, PKG_REL, "SHA256SUMS.txt"), "rb").read()
        ver = open(os.path.join(self.root, PKG_REL, "zpqc", "g5.py"), "rb").read()
        tbr = g5.make_tbr(pk, "2026-12-20T00:00:00Z")
        ar = g5.make_ar(tbr, crypto.kid_of(pk), pkg, ver, rollback, "2026-12-20T00:00:00Z")
        cr = g5.make_record("activate", ar, hashlib.sha256(pkg).hexdigest(), rollback, window[0], window[1])
        sig = g5.sign_record(sign_with or sk, cr, g5.CTX_CUTOVER)
        files = {rel: hashlib.sha256(open(os.path.join(self.root, rel), "rb").read()).hexdigest()
                 for rel in self.E.BOUND_FILES}
        evd = ev if ev is not None else {"purpose": "ZERVAN-PQC cutover evidence", "freeze_tag": "test",
                                          "pqc_package_sha256": hashlib.sha256(pkg).hexdigest(), "files": files}
        evb = self.E.jcs(evd)
        evs = crypto.dsa_sign(sk, evb, ev_ctx or "ZERVAN-PQC-R3 G5 evidence")
        for n, b in (("AR.json", ar), ("TBR.json", tbr), ("CR.json", cr), ("CR.sig", sig), ("EVIDENCE.json", evb),
                     ("EVIDENCE.sig", evs)):
            self.put(n, b)
        self.ar_sha = hashlib.sha256(ar).hexdigest()
        when = at if at is not None else (window[0] + window[1]) // 2
        self.releases, self.blobs = [], {}
        self.release("cutover-anchor-1", ANCHOR, when)
        return self.policy(activated=when)

    def stuck(self, publish_at=2500):
        """Published but unfinished: the six files staged, the anchor release published (here outside the signed
        window, so the activation can never verify), the policy still the baseline."""
        self.chain(at=publish_at)
        self.write(BASELINE)

    def abort(self, window=(3000, 4000), at=3500, ctx=None, sign_with=None, action="abort", anchor_at=2500,
              offline=None):
        g5, crypto = self.g5()
        ar = open(os.path.join(self.root, "cutover", "AR.json"), "rb").read()
        a = json.loads(ar)
        rec = g5.make_record(action, ar, a["pqc_package_sha256"], a["rollback_package_sha256"], window[0], window[1])
        self.put("ABORT.json", rec)
        self.put("ABORT.sig", g5.sign_record(sign_with or self.sk, rec, ctx or "ZERVAN-PQC-R3 G5 abort"))
        self.release("abort-1", ABORT, at)
        ab = {"anchor_record": "cutover/AR.json", "trust_bootstrap_record": "cutover/TBR.json",
              "abort_record": "cutover/ABORT.json", "abort_signature": "cutover/ABORT.sig",
              "offline_ar_sha256": offline or self.ar_sha, "anchor_release": "cutover-anchor-1",
              "anchor_published_utc": anchor_at, "abort_release": "abort-1", "aborted_utc": at}
        self.write(self.E.canonical({"active": "P-256", "disabled": [], "policy": "ZERVAN-ENVELOPE-POLICY-v1",
                                     "package": PKG_REL, "abort": ab}))

    def release(self, tag, names, when, immutable=True, draft=False):
        assets = []
        for n in names:
            b = open(os.path.join(self.root, "cutover", n), "rb").read()
            key = f"{tag}/{n}"
            self.blobs[key] = b
            assets.append({"name": n, "digest": "sha256:" + hashlib.sha256(b).hexdigest(), "url": key})
        self.releases = [r for r in self.releases if r["tag_name"] != tag]
        self.releases.append({"tag_name": tag, "draft": draft, "immutable": immutable, "published_at": iso(when),
                              "assets": assets})

    def download(self, asset):
        return self.blobs[asset["url"]]

    def policy(self, activated, **over):
        c = {k: "cutover/" + n for n, k in ANCHOR.items()}
        c.update(offline_ar_sha256=self.ar_sha, anchor_release="cutover-anchor-1", activated_utc=activated)
        p = {"active": "PQC-R8", "disabled": ["ECDSA-SHA512", "P-256", "RSA-PSS-SHA512"],
             "policy": "ZERVAN-ENVELOPE-POLICY-v1", "package": PKG_REL, "cutover": c}
        for k, v in over.items():
            if k in c:
                c[k] = v
            else:
                p[k] = v
        self.write(self.E.canonical(p))
        return p

    def rollback(self, window=(3000, 4000), at=3500, ctx=None, sign_with=None, action="rollback"):
        g5, crypto = self.g5()
        ar = open(os.path.join(self.root, "cutover", "AR.json"), "rb").read()
        a = json.loads(ar)
        rr = g5.make_record(action, ar, a["pqc_package_sha256"], a["rollback_package_sha256"], window[0], window[1])
        sig = g5.sign_record(sign_with or self.sk, rr, ctx or g5.CTX_ROLLBACK)
        self.put("RR.json", rr)
        self.put("RR.sig", sig)
        self.release("rollback-1", ("RR.json", "RR.sig"), at)
        p = json.loads(open(os.path.join(self.root, "ENVELOPE_POLICY.json"), "rb").read())
        p.update(active="P-256", disabled=[], rollback={"rollback_record": "cutover/RR.json",
                                                         "rollback_signature": "cutover/RR.sig",
                                                         "rollback_release": "rollback-1", "rolled_back_utc": at})
        self.write(self.E.canonical(p))

    def write(self, raw: bytes):
        open(os.path.join(self.root, "ENVELOPE_POLICY.json"), "wb").write(raw)

    def anchor_check(self):
        return self.S.check(self.root, self.releases, self.download)

    def tools(self):
        return (load_module(os.path.join(self.root, "layer1", "compiler", "zervan_compiler.py")),
                load_module(os.path.join(self.root, "kit", "layer1", "tools", "validate_envelope.py")))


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

    def refused_everywhere(self, why):
        R = self.env.root
        with self.assertRaises(self.E.PolicyError, msg=why):
            self.E.load(R)
        for alg in self.E.CLASSICAL:
            with self.assertRaises(self.E.PolicyError, msg=why + " (no fallback to " + alg + ")"):
                self.E.require_classical(alg, R)
        with self.assertRaises(self.E.PolicyError, msg=why + " (no PQC either)"):
            self.E.require_pqc(R)

    def anchor_fails(self, why):
        res = self.env.anchor_check()
        self.assertFalse(all(ok for _, ok in res), msg=f"anchor check passed: {why}: {res}")

    def anchor_passes(self):
        res = self.env.anchor_check()
        self.assertTrue(all(ok for _, ok in res), msg=str([c for c, ok in res if not ok]))

    def test_T_ENV_01_baseline_is_p256(self):
        """The baseline is P-256: classical allowed, ML-DSA envelopes refused."""
        self.assertEqual(self.E.load(self.env.root)["state"], "baseline")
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

    def test_T_ENV_04_verified_activation_switches_to_pqc_only(self):
        self.env.chain()
        R = self.env.root
        self.assertEqual(self.E.load(R)["state"], "activated")
        for alg in self.E.CLASSICAL:
            with self.assertRaises(self.E.PolicyError):
                self.E.require_classical(alg, R)
        body, sigobj = self.E.pqc_sign_manifest({"a": 1, "b": "x"}, self.env.sk, self.env.pk, R)
        self.assertTrue(self.E.pqc_verify_manifest(self.env.pk, body, sigobj, R))
        with self.assertRaises(Exception):
            self.E.pqc_verify_manifest(self.env.pk, body.replace(b'"x"', b'"y"'), sigobj, R)

    def test_T_ENV_05_broken_chain_refuses_everything(self):
        """Every way the activation chain can fail refuses all envelope operations; none falls back to P-256."""
        cases = []

        def case(why, fn):
            self.env = Env()  # each case starts from a clean copy, so it is refused for its own reason only
            self.E = self.env.E
            self.env.chain()
            self.assertEqual(self.E.load(self.env.root)["state"], "activated", f"{why}: chain not valid before the change")
            fn()
            cases.append(why)
            self.refused_everywhere(why)

        cut = lambda n: os.path.join(self.env.root, "cutover", n)  # noqa: E731
        case("offline AR hash differs", lambda: self.env.policy(1500, offline_ar_sha256="00" * 32))
        case("AR altered", lambda: open(cut("AR.json"), "ab").write(b" "))
        case("TBR altered", lambda: open(cut("TBR.json"), "ab").write(b" "))
        case("CR altered", lambda: open(cut("CR.json"), "ab").write(b" "))
        case("signature altered", lambda: open(cut("CR.sig"), "r+b").write(b"\x00\x01"))
        case("activation time before the window", lambda: self.env.policy(999))
        case("activation time after the window", lambda: self.env.policy(2001))
        case("cutover build file changed", lambda: open(os.path.join(self.env.root, PKG_REL, "zpqc", "session.py"),
                                                       "a").write("\n"))
        case("cutover build G5 verifier changed", lambda: open(os.path.join(self.env.root, PKG_REL, "zpqc", "g5.py"),
                                                              "a").write("\n"))
        def swap_package():
            pk = os.path.join(self.env.root, PKG_REL)
            f = os.path.join(pk, "zpqc", "session.py")
            open(f, "a").write("\n")
            new = hashlib.sha256(open(f, "rb").read()).hexdigest()
            sums = os.path.join(pk, "SHA256SUMS.txt")
            lines = [(new + "  zpqc/session.py") if ln.endswith("  zpqc/session.py") else ln
                     for ln in open(sums, encoding="utf-8").read().splitlines()]
            open(sums, "w", encoding="utf-8").write("\n".join(lines) + "\n")

        case("cutover build replaced consistently (file and its SHA256SUMS line)", swap_package)
        case("P-256 not listed as disabled", lambda: self.env.policy(1500, disabled=["ECDSA-SHA512", "RSA-PSS-SHA512"]))
        case("other package named", lambda: self.env.policy(1500, package="candidates/pqc-r8"))
        case("extra policy field", lambda: self.env.policy(1500, note="x"))
        case("record path outside the repository", lambda: self.env.policy(1500, cutover_signature="../CR.sig"))
        case("anchor release name not an anchor", lambda: self.env.policy(1500, anchor_release="v52.0.0"))
        case("policy not canonical", lambda: self.env.write(open(os.path.join(self.env.root, "ENVELOPE_POLICY.json"),
                                                                 "rb").read().replace(b",", b", ")))
        self.assertEqual(len(cases), 16)

    def test_T_ENV_06_signed_by_another_key(self):
        g5, crypto = self.env.g5()
        other, _ = crypto.dsa_generate()
        self.env.chain(sign_with=other)
        self.refused_everywhere("CR signed by a key that is not the anchored G5 key")

    def test_T_ENV_07_wired_tools_follow_the_policy(self):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        k, priv, pub = ec_key()
        comp, val = self.env.tools()
        digest = hashlib.sha512(b"payload").digest()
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
        self.env.chain()
        self.env.write(self.env.baseline)
        self.refused_everywhere("baseline restored while cutover/ exists")

    def test_T_ENV_10_signed_rollback_restores_p256(self):
        R = self.env.root
        self.env.chain()
        self.env.rollback()
        self.assertEqual(self.E.load(R)["state"], "rolled_back")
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
            self.assertEqual(self.E.load(R)["state"], "activated")
            self.env.rollback(**kw)
            self.refused_everywhere("rollback " + why)

    def test_T_ENV_11_history_remembers_a_cutover(self):
        R, g = self.env.root, self.env.git
        self.assertEqual(self.E.load(R)["active"], "P-256")
        self.env.chain()
        g("add", "-A")
        g("commit", "-qm", "cutover")
        shutil.rmtree(os.path.join(R, "cutover"))
        self.env.write(self.env.baseline)
        g("add", "-A")
        g("commit", "-qm", "quiet revert")
        self.refused_everywhere("baseline restored and cutover/ deleted, but the cutover is in history")

    def test_T_ENV_12_verification_never_runs_cutover_code(self):
        """V0 before execution (F-01): load() verifies an activation, and refuses a tampered verifier, without ever
        importing the cutover build's code (checked in a fresh interpreter)."""
        self.env.chain()
        probe = ("import importlib.util,sys\n"
                 "s=importlib.util.spec_from_file_location('e',sys.argv[1]);m=importlib.util.module_from_spec(s)\n"
                 "s.loader.exec_module(m)\n"
                 "try:\n r=m.load(sys.argv[2])['state']\nexcept Exception as e:\n r='REFUSED'\n"
                 "print(r, any(k=='zpqc' or k.startswith('zpqc.') for k in sys.modules))\n")
        run = lambda: subprocess.run([sys.executable, "-I", "-B", "-c", probe,  # noqa: E731
                                      os.path.join(self.env.root, "layer1", "envelope", "envelope_policy.py"),
                                      self.env.root], capture_output=True, text=True).stdout.split()
        self.assertEqual(run(), ["activated", "False"])
        open(os.path.join(self.env.root, PKG_REL, "zpqc", "g5.py"), "a").write("\nraise SystemExit('executed')\n")
        self.assertEqual(run(), ["REFUSED", "False"])

    def test_T_ENV_13_signing_uses_only_the_authenticated_package(self):
        """Loaded-module provenance (F-01): signing refuses if any loaded zpqc module is not from the cutover build."""
        self.env.chain()
        fake = tempfile.mkdtemp(prefix="fakezpqc_")
        os.makedirs(os.path.join(fake, "zpqc"))
        open(os.path.join(fake, "zpqc", "__init__.py"), "w").write("")
        try:
            sys.modules["zpqc.intruder"] = load_module(os.path.join(fake, "zpqc", "__init__.py"))
            with self.assertRaises(self.E.PolicyError):
                self.E.pqc_sign_manifest({"a": 1}, self.env.sk, self.env.pk, self.env.root)
        finally:
            sys.modules.pop("zpqc.intruder", None)
            shutil.rmtree(fake, ignore_errors=True)
        body, sigobj = self.E.pqc_sign_manifest({"a": 1}, self.env.sk, self.env.pk, self.env.root)
        self.assertTrue(self.E.pqc_verify_manifest(self.env.pk, body, sigobj, self.env.root))

    def test_T_ENV_14_evidence_binds_the_qualified_code(self):
        """Evidence (F-05): the signed evidence must name the cutover build and match the policy module, the wired
        tools and the anchor checker; otherwise nothing is allowed."""
        for rel in self.E.BOUND_FILES:
            self.env.chain()
            self.assertEqual(self.E.load(self.env.root)["state"], "activated")
            open(os.path.join(self.env.root, rel), "a").write("\n# changed\n")
            self.refused_everywhere(f"{rel} changed after the evidence was signed")
            Env()  # restore the files
        self.env.chain(ev={"purpose": "ZERVAN-PQC cutover evidence", "freeze_tag": "t", "pqc_package_sha256": "00" * 32,
                           "files": {}})
        self.refused_everywhere("evidence for another package")
        self.env.chain(ev_ctx="ZERVAN-PQC-R3 G5 cutover")
        self.refused_everywhere("evidence signed under the cutover context")
        self.env.chain()
        os.remove(os.path.join(self.env.root, "cutover", "EVIDENCE.sig"))
        self.refused_everywhere("evidence signature missing")

    def test_T_ENV_15_anchor_check_against_immutable_releases(self):
        """Independent anchor (F-02, F-06): the committed state must match published immutable releases."""
        self.anchor_passes()  # baseline, no releases
        self.env.chain()
        self.anchor_passes()

        def mutate(why, fn):
            self.env.chain()
            self.anchor_passes()  # valid before the change
            fn(self.env.releases[0])
            self.anchor_fails(why)

        mutate("release missing", lambda r: self.env.releases.clear())
        mutate("release not immutable", lambda r: r.update(immutable=False))
        mutate("release is a draft", lambda r: r.update(draft=True))
        mutate("asset digest differs", lambda r: r["assets"][0].update(digest="sha256:" + "0" * 64))
        mutate("downloaded bytes differ", lambda r: self.env.blobs.update({r["assets"][1]["url"]: b"x"}))
        mutate("asset missing", lambda r: r["assets"].pop())
        mutate("extra asset", lambda r: r["assets"].append({"name": "x", "digest": "sha256:" + "0" * 64, "url": "x"}))
        mutate("publish time differs from the recorded time", lambda r: r.update(published_at=iso(1600)))
        mutate("a later rollback release exists", lambda r: self.env.releases.append(
            dict(r, tag_name="rollback-9", published_at=iso(1900), assets=[])))
        self.env.chain()
        self.env.write(self.env.baseline)
        shutil.rmtree(os.path.join(self.env.root, "cutover"))
        self.anchor_fails("baseline committed while an anchor release exists")
        self.env.chain()
        self.env.rollback()
        self.anchor_passes()
        self.env.releases = [r for r in self.env.releases if r["tag_name"] != "rollback-1"]
        self.anchor_fails("rollback release missing")
        self.env.chain()
        self.env.rollback()
        self.env.release("cutover-anchor-2", ANCHOR, 3600)
        self.anchor_fails("rollback is not the latest transition")

    def test_T_ENV_16_parity_with_the_cutover_build(self):
        """The existing environment's canonical form and key id equal R8's, and its verdicts agree with R8's own
        g5.verify_activation on valid and broken chains."""
        g5, crypto = self.env.g5()
        from zpqc import enc  # noqa: E402
        for obj in ({"b": 1, "a": "x", "é": [1, "y", None, True]}, {"z": {"y": [], "x": 0}}):
            self.assertEqual(self.E.jcs(obj), enc.canonical_json(obj))
        for _ in range(3):
            _, pk = crypto.dsa_generate()
            self.assertEqual(self.E.kid_of(pk), crypto.kid_of(pk))
        R = self.env.root
        cut = lambda n: open(os.path.join(R, "cutover", n), "rb").read()  # noqa: E731

        def r8(at):
            pkg = open(os.path.join(R, PKG_REL, "SHA256SUMS.txt"), "rb").read()
            ver = open(os.path.join(R, PKG_REL, "zpqc", "g5.py"), "rb").read()
            try:
                g5.verify_activation(offline_ar_sha256=self.env.ar_sha, ar=cut("AR.json"), tbr=cut("TBR.json"),
                                     pkg=pkg, verifier=ver, record=cut("CR.json"), sig=cut("CR.sig"), now=at)
                return True
            except Exception:
                return False

        def ours():
            try:
                self.E.load(R)
                return True
            except self.E.PolicyError:
                return False

        for at in (1500, 999, 2001):
            self.env.chain(at=at)
            self.assertEqual(ours(), r8(at), f"verdicts differ at {at}")
        self.env.chain()
        open(os.path.join(R, "cutover", "CR.sig"), "r+b").write(b"\x00\x01")
        self.assertEqual((ours(), r8(1500)), (False, False))


    def refused_at(self, root, why):
        with self.assertRaises(self.E.PolicyError, msg=why) as cm:
            self.E.load(root)
        self.assertIn("indeterminate", str(cm.exception), msg=why)
        for alg in self.E.CLASSICAL:
            with self.assertRaises(self.E.PolicyError, msg=why):
                self.E.require_classical(alg, root)
        with self.assertRaises(self.E.PolicyError, msg=why):
            self.E.require_pqc(root)

    def test_T_ENV_17_baseline_without_established_history_is_indeterminate(self):
        """F-06: an unavailable history is not an established absence of history. The baseline is refused (every
        envelope operation) with no Git, outside a repository, in a nested copy, in a shallow clone, and when Git
        cannot run; it is accepted only with complete local history."""
        R = self.env.root
        self.assertEqual(self.E.load(R)["state"], "baseline")
        shutil.rmtree(os.path.join(R, ".git"))
        self.refused_at(R, "no Git repository")
        outer = tempfile.mkdtemp(prefix="outer_")
        try:
            nested = os.path.join(outer, "zz")
            shutil.copytree(R, nested)
            self.env.git("init", "-q", root=outer)
            self.env.git("commit", "-q", "--allow-empty", "-m", "outer", root=outer)
            self.refused_at(nested, "copy nested inside another repository")
        finally:
            shutil.rmtree(outer, ignore_errors=True)
        Env()
        self.env.git("commit", "-q", "--allow-empty", "-m", "second")
        shallow = tempfile.mkdtemp(prefix="shallow_")
        try:
            subprocess.run(["git", "clone", "-q", "--depth", "1", "file://" + R, os.path.join(shallow, "c")],
                           check=True, capture_output=True)
            self.refused_at(os.path.join(shallow, "c"), "shallow clone")
        finally:
            shutil.rmtree(shallow, ignore_errors=True)
        old = os.environ.get("PATH", "")
        os.environ["PATH"] = ""
        try:
            self.refused_at(R, "Git cannot run")
        finally:
            os.environ["PATH"] = old
        self.assertEqual(self.E.load(R)["state"], "baseline")

    def test_T_ENV_18_signed_abort_recovers_an_unfinished_activation(self):
        """F-05: published but unfinished (here: published outside the signed window, so it can never activate). The
        baseline is refused and the anchor check fails; a G5-signed Abort Record in its own immutable release restores
        P-256 and passes the anchor check; every way the abort can be wrong refuses everything."""
        R = self.env.root
        self.env.stuck()
        self.refused_everywhere("published but unfinished, baseline kept")
        self.anchor_fails("baseline while an anchor release exists")
        self.env.abort()
        st = self.E.load(R)
        self.assertEqual(st["state"], "aborted")
        for alg in self.E.CLASSICAL:
            self.E.require_classical(alg, R)
        with self.assertRaises(self.E.PolicyError):
            self.E.require_pqc(R)
        self.anchor_passes()
        g5, crypto = self.env.g5()
        other, _ = crypto.dsa_generate()
        for why, kw in (("signed under the rollback context", {"ctx": g5.CTX_ROLLBACK}),
                        ("signed by another key", {"sign_with": other}),
                        ("record says rollback", {"action": "rollback"}),
                        ("time before the window", {"at": 2999}),
                        ("time after the window", {"at": 4001}),
                        ("offline AR reference differs", {"offline": "00" * 32}),
                        ("abort not after the anchor", {"anchor_at": 3500})):
            self.env.stuck()
            self.env.abort(**kw)
            self.refused_everywhere("abort " + why)
        self.env.stuck()
        self.env.abort()
        open(os.path.join(R, "cutover", "ABORT.sig"), "r+b").write(b"\x00\x01")
        self.refused_everywhere("abort signature altered")

        def mutate(why, fn):
            self.env.stuck()
            self.env.abort()
            self.anchor_passes()  # valid before the change
            fn()
            self.anchor_fails(why)

        rel = lambda tag: next(r for r in self.env.releases if r["tag_name"] == tag)  # noqa: E731
        mutate("abort release missing", lambda: self.env.releases.remove(rel("abort-1")))
        mutate("abort release not immutable", lambda: rel("abort-1").update(immutable=False))
        mutate("abort publish time differs", lambda: rel("abort-1").update(published_at=iso(3600)))
        mutate("anchor publish time differs", lambda: rel("cutover-anchor-1").update(published_at=iso(2400)))
        mutate("a later anchor release exists", lambda: self.env.release("cutover-anchor-2", ANCHOR, 3700))
        mutate("staged anchor file missing", lambda: os.remove(os.path.join(R, "cutover", "EVIDENCE.json")))


    def test_T_ENV_19_completed_activation_needs_rollback_not_abort(self):
        """F-07: once an activation is committed (PQC-R8 active in any commit of HEAD's history, merges included), an
        abort is refused even with a valid G5 signature and releases, and only a V4 rollback restores P-256. Without
        complete history the abort is indeterminate."""
        R, g = self.env.root, self.env.git
        self.env.chain()
        g("checkout", "-q", "-b", "cutover")
        g("add", "-A")
        g("commit", "-qm", "activation")
        g("checkout", "-q", "main")
        g("merge", "-q", "--no-ff", "-m", "merge cutover", "cutover")
        self.assertEqual(self.E.load(R)["state"], "activated")
        self.env.abort(anchor_at=1500)
        with self.assertRaises(self.E.PolicyError) as cm:
            self.E.load(R)
        self.assertIn("signed rollback", str(cm.exception))
        self.refused_everywhere("abort after a committed activation")
        self.anchor_fails("abort after a committed activation")
        g("checkout", "-q", "--", "ENVELOPE_POLICY.json")
        for n in ABORT:
            os.remove(os.path.join(R, "cutover", n))
        self.env.releases = [r for r in self.env.releases if r["tag_name"] != "abort-1"]
        self.env.rollback()
        self.assertEqual(self.E.load(R)["state"], "rolled_back")
        self.anchor_passes()
        Env()  # an abort in a repository whose history cannot be established
        self.env.stuck()
        self.env.abort()
        self.assertEqual(self.E.load(R)["state"], "aborted")
        shutil.rmtree(os.path.join(R, ".git"))
        with self.assertRaises(self.E.PolicyError) as cm:
            self.E.load(R)
        self.assertIn("indeterminate", str(cm.exception))
        self.refused_everywhere("abort without established history")


    def test_T_ENV_20_unreadable_policy_history_is_indeterminate(self):
        """F-07: a commit where the policy is confirmed absent (deleted) counts as no activation; a commit where the
        policy exists but its object cannot be read makes the abort indeterminate, never "no activation"."""
        R, g = self.env.root, self.env.git
        os.remove(os.path.join(R, "ENVELOPE_POLICY.json"))
        g("commit", "-qam", "policy deleted")
        self.env.write(self.env.baseline)
        g("add", "ENVELOPE_POLICY.json")
        g("commit", "-qm", "policy restored")
        self.env.stuck()
        self.env.abort()
        self.assertEqual(self.E.load(R)["state"], "aborted", "a deleted policy in history is confirmed absence")
        Env()
        self.env.chain()
        g("add", "ENVELOPE_POLICY.json")
        g("commit", "-qm", "activation (policy only)")
        blob = g("rev-parse", "HEAD:ENVELOPE_POLICY.json").strip()
        obj = os.path.join(R, ".git", "objects", blob[:2], blob[2:])
        self.assertTrue(os.path.isfile(obj), "policy blob is a loose object")
        os.chmod(obj, 0o644)
        os.remove(obj)
        self.env.abort(anchor_at=1500)
        with self.assertRaises(self.E.PolicyError) as cm:
            self.E.load(R)
        self.assertIn("exists but cannot be read", str(cm.exception))
        self.refused_everywhere("abort with an unreadable historical policy")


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
