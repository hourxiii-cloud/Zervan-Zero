"""R7/R8 O-6 key custody (REV 3; Human Gate rulings H-1..H-5). T-O6-01..30."""
import unittest

from helpers import Pair, crypto, C, S, import_secret
import testpki as T
from zpqc import custody as O, trust_root as TR, vault as V, handshake as H
from zpqc.crypto import CryptoFailure, kid_of, sha384

DAY = O.DAY
PASS = b"correct horse battery staple zervan"


def gate_and_store():
    g = T.Gate()
    sk, pk = crypto.dsa_generate()
    sk2, pk2 = crypto.dsa_generate()
    link_id, w = g.link(kid_of(pk), kid_of(pk2))
    st = g.store(sk)
    return g, st, link_id, w, (sk, pk), (sk2, pk2)


class Custody(unittest.TestCase):
    # ---------------- handshake binding (O6-B-04) ----------------
    def test_T_O6_01_link_admitted_and_bound_in_handshake(self):
        p = Pair(start=False)
        p.I.start(p.ops)
        issue = O.parse(p.issue)
        self.assertEqual(H.parse_m1(p.I.hs["m1w"]).link_bind, O.binding(issue))  # signed by I inside M1
        self.assertTrue(p.establish())
        self.assertEqual(p.R.link_id, p.link_id)
        self.assertEqual(p.tsR.admit(p.link_id, p.kR, p.kI, T.T0 + 5), O.binding(issue))

    def test_T_O6_12_m1_binding_tamper_and_unknown_link_rejected(self):
        p = Pair(start=False)
        p.I.start(p.ops)
        w = bytearray(p.I.hs["m1w"])
        m1 = H.parse_m1(bytes(w))
        off = len(m1.body) - C.MLKEM768_EK - C.LINK_BIND
        w[off] ^= 1  # flip one bit of the signed link binding
        p.I.ctl_car = S.Carousel("M1", S.ctl_fragments(C.M1, p.I.hs["hs_id"], bytes(w)), C.T_MSG)
        p.run(100)
        self.assertEqual(p.R.state, "PRE")
        self.assertIn("signature invalid", p.R.reason)
        # a link the responder holds no certificate for
        q = Pair(start=False)
        lid, wi = q.gate.link(q.kI, q.kR)
        q.tsI.accept_issue(wi, T.T0)
        q.I.link_id = lid
        q.I.start(q.ops)
        q.run(100)
        self.assertNotEqual(q.R.state, "ADMITTED")
        self.assertIn("O-6: link binding unknown", q.R.reason)

    def test_T_O6_18_endpoint_requires_custody(self):
        p = Pair(start=False)
        with self.assertRaises(ValueError):
            S.Endpoint("x", "R", p.skR, p.pkR, p.ink, p.bouncer, p.clock)
        with self.assertRaises(ValueError):
            S.Endpoint("x", "I", p.skI, p.pkI, p.ink, p.bouncer, p.clock, peer_kid=p.kR, custody=p.tsI)

    # ---------------- ZGK1 (H-1) ----------------
    def test_T_O6_02_zgk1_two_copies_roundtrip(self):
        sk, pk = crypto.dsa_generate()
        c1 = crypto.zgk1_seal(sk, PASS, 1, 2, "test")
        c2 = crypto.zgk1_seal(sk, PASS, 2, 2, "test")
        self.assertEqual((len(c1), c1[:4], c1[4], c1[5]), (161, b"ZGK1", 1, 1))
        self.assertEqual((int.from_bytes(c1[6:10], "big"), int.from_bytes(c1[10:14], "big"),
                          int.from_bytes(c1[14:18], "big")), (262144, 3, 4))
        self.assertEqual((c1[62], c1[63], c2[62], c2[63], c1[64]), (1, 2, 2, 2, 2))
        self.assertEqual(c1[65:113], sha384(pk))
        self.assertNotEqual(c1[18:62], c2[18:62])  # independent salt and nonce per copy
        for c in (c1, c2):
            h, pk2 = crypto.zgk1_open(c, PASS)
            self.assertEqual(pk2, pk)
            crypto.dsa_verify(pk, crypto.dsa_sign(h, b"m", "ctx"), b"m", "ctx")
            h.zeroize()

    def test_T_O6_03_zgk1_refusals(self):
        sk, pk = crypto.dsa_generate()
        c = crypto.zgk1_seal(sk, PASS, 1, 2, "test")
        with self.assertRaises(CryptoFailure):
            crypto.zgk1_open(c, PASS + b"!")
        for i in (63, 70, 120, 160):  # header (AAD) and sealed seed: any change fails cleanly
            b = bytearray(c)
            b[i] ^= 1
            with self.assertRaises((CryptoFailure, V.VaultError)):
                crypto.zgk1_open(bytes(b), PASS)
        weak = bytearray(c)
        weak[6:10] = (65536).to_bytes(4, "big")  # an attacker lowers Argon2 memory: refused before deriving
        with self.assertRaises(V.VaultError):
            crypto.zgk1_open(bytes(weak), PASS)
        with self.assertRaises(V.VaultError):
            crypto.zgk1_seal(sk, b"short", 1, 2, "test")
        with self.assertRaises(V.VaultError):
            crypto.zgk1_seal(sk, PASS, 3, 2, "test")
        self.assertEqual(crypto.V.stats()["vault_thread_heap_allocs"], 0)  # Argon2 never ran on the vault thread

    # ---------------- H-4a: what each key may sign ----------------
    def test_T_O6_04_operational_signer_cannot_create_or_change(self):
        g, st, link_id, w, (sk, pk), (sk2, pk2) = gate_and_store()
        for bad in (g.op.issue(O.new_link_id(set()), 0, kid_of(pk), kid_of(pk2), T.T0, T.T0 + DAY),
                    g.op.issue(link_id, 1, kid_of(pk), kid_of(pk2), T.T0, T.T0 + DAY)):
            with self.assertRaisesRegex(O.TrustError, "must be signed by the gate root"):
                st.accept_issue(bad, T.T0)
        with self.assertRaisesRegex(O.TrustError, "must be signed by the gate root"):
            st.accept_delegation(g.op.delegate(g.op.pk, O.S_RENEW, 9, T.T0, T.T0 + DAY), T.T0)
        with self.assertRaisesRegex(O.TrustError, "must be signed by the gate root"):
            st.accept_base_list(g.op.base_list(2, T.T0, T.T0 + DAY), T.T0)

    def test_T_O6_05_renewal_extends_only_the_k3_issued_link(self):
        g = T.Gate()
        sk, pk = crypto.dsa_generate()
        sk2, pk2 = crypto.dsa_generate()
        a, b = kid_of(pk), kid_of(pk2)
        link_id, w = g.link(a, b, nb=T.T0 - 60, na=T.T0 + DAY)
        st = g.store(sk)
        t = T.T0 + 2 * DAY
        st.accept_addition(g.next_addition(t), t)
        with self.assertRaisesRegex(O.TrustError, "expired"):
            st.admit(link_id, a, b, t)
        st.accept_renew(g.op.renew(g.delegation, w, t - 60, t + 20 * DAY), t)
        self.assertEqual(st.admit(link_id, a, b, t), O.binding(O.parse(w)))
        with self.assertRaisesRegex(O.TrustError, "does not reference a held K3 ISSUE"):
            st.accept_renew(g.op.renew(g.delegation, b"not an issue", t, t + DAY), t)
        st.accept_renew(g.root.renew(g.delegation, w, t, t + 25 * DAY), t)  # K3 may renew
        with self.assertRaisesRegex(O.TrustError, "another node"):
            st.admit(link_id, b, a, t)
        with self.assertRaisesRegex(O.TrustError, "outlives its delegation"):
            st.accept_renew(g.op.renew(g.delegation, w, T.T0 + 80 * DAY, T.T0 + 95 * DAY), t)

    def test_T_O6_06_type_and_context_are_signed(self):
        g, st, link_id, w, *_ = gate_and_store()
        rec = O.parse(g.op.renew(g.delegation, w, T.T0, T.T0 + DAY))
        tbs = bytearray(rec.tbs)
        tbs[5] = O.ISSUE  # relabel the type byte
        with self.assertRaises(CryptoFailure):
            crypto.dsa_verify(g.op.pk, rec.sig, bytes(tbs), "ZERVAN-O6 RENEW")
        with self.assertRaises(CryptoFailure):  # same bytes, other type's context
            crypto.dsa_verify(g.op.pk, rec.sig, rec.tbs, "ZERVAN-O6 ISSUE")

    # ---------------- B-05.3 delegation validation ----------------
    def test_T_O6_07_delegation_validation(self):
        g, st, link_id, w, *_ = gate_and_store()
        # a second operational key delegated for ADDITION only cannot renew
        op2_sk, op2_pk = crypto.dsa_generate()
        op2 = O.Signer(op2_sk, "test")
        d2 = g.root.delegate(op2.pk, O.S_ADDITION, 1, T.T0, T.T0 + DAY)
        st.accept_delegation(d2, T.T0)
        with self.assertRaisesRegex(O.TrustError, "not delegated for RENEW"):
            st.accept_renew(op2.renew(d2, w, T.T0, T.T0 + DAY), T.T0)
        with self.assertRaisesRegex(O.TrustError, "reference the signer's delegation"):
            st.accept_renew(g.op.renew(d2, w, T.T0, T.T0 + DAY), T.T0)  # K3-op naming someone else's delegation
        with self.assertRaisesRegex(O.TrustError, "longer than 90 days"):
            st.accept_delegation(g.root.delegate(op2.pk, O.S_RENEW, 2, T.T0, T.T0 + 91 * DAY), T.T0)
        with self.assertRaisesRegex(O.TrustError, "delegation outside its validity window"):
            st.accept_addition(op2.addition(d2, 1, st.add_seq + 1, st.add_hash, T.T0 + DAY, T.T0 + 2 * DAY),
                               T.T0 + DAY)
        # revoked in a new base list: every signature by that key is refused
        st2 = g.store(crypto.dsa_generate()[0])
        st2.accept_base_list(g.root.base_list(2, T.T0, T.T0 + 10 * DAY, revoked=[g.op.fp]), T.T0)
        with self.assertRaisesRegex(O.TrustError, "revoked"):
            st2.accept_renew(g.op.renew(g.delegation, w, T.T0, T.T0 + DAY), T.T0)

    # ---------------- B-05.1 addition chain ----------------
    def test_T_O6_08_addition_chain(self):
        g, st, *_ = gate_and_store()
        t = T.T0 + 60
        prev = st.add_hash
        with self.assertRaisesRegex(O.TrustError, "gap"):
            st.accept_addition(g.op.addition(g.delegation, 1, st.add_seq + 2, prev, t, t + DAY), t)
        with self.assertRaisesRegex(O.TrustError, "chain broken"):
            st.accept_addition(g.op.addition(g.delegation, 1, st.add_seq + 1, bytes(48), t, t + DAY), t)
        with self.assertRaisesRegex(O.TrustError, "different base"):
            st.accept_addition(g.op.addition(g.delegation, 9, st.add_seq + 1, prev, t, t + DAY), t)
        with self.assertRaisesRegex(O.TrustError, "longer than 7 days"):
            st.accept_addition(g.op.addition(g.delegation, 1, st.add_seq + 1, prev, t, t + 8 * DAY), t)
        a = g.op.addition(g.delegation, 1, st.add_seq + 1, prev, t, t + DAY)
        fork = g.op.addition(g.delegation, 1, st.add_seq + 1, prev, t, t + 2 * DAY)
        st.accept_addition(a, t)
        with self.assertRaisesRegex(O.TrustError, "gap or replay"):
            st.accept_addition(fork, t)

    # ---------------- B-05.2 freshness ----------------
    def test_T_O6_09_freshness_blocks_new_links(self):
        g, st, link_id, w, (sk, pk), (sk2, pk2) = gate_and_store()
        a, b = kid_of(pk), kid_of(pk2)
        t8 = T.T0 + 8 * DAY
        with self.assertRaisesRegex(O.TrustError, "not fresh"):
            st.admit(link_id, a, b, t8)  # no heartbeat for 8 days
        st.accept_addition(g.next_addition(t8 - 60), t8)
        st.admit(link_id, a, b, t8)
        t31 = T.T0 + 31 * DAY
        g.issues.clear()
        with self.assertRaisesRegex(O.TrustError, "not fresh"):
            st.admit(link_id, a, b, t31)  # base list expired at 30 days

    # ---------------- revocation, retirement, rollback ----------------
    def test_T_O6_10_revocation_is_deny_only_and_monotonic(self):
        g, st, link_id, w, (sk, pk), (sk2, pk2) = gate_and_store()
        a, b = kid_of(pk), kid_of(pk2)
        t = T.T0 + 60
        st.accept_addition(g.next_addition(t, blocked=[link_id]), t)
        with self.assertRaisesRegex(O.TrustError, "blocked"):
            st.admit(link_id, a, b, t)
        st.accept_addition(g.next_addition(t + 1), t + 1)  # a later addition cannot lift the block
        with self.assertRaisesRegex(O.TrustError, "blocked"):
            st.admit(link_id, a, b, t + 1)
        g2, st2, l2, w2, (s1, p1), (s2, p2) = gate_and_store()
        st2.accept_addition(g2.next_addition(t, revoked=[kid_of(p2)]), t)
        with self.assertRaisesRegex(O.TrustError, "endpoint key revoked"):
            st2.admit(l2, kid_of(p1), kid_of(p2), t)
        # rollback and conflicts of the base list
        rv = [kid_of(p2)]  # carried forward: revocation is monotonic (O6-R7-01)
        st2.accept_base_list(g2.root.base_list(5, t, t + DAY, revoked=rv, retired=[l2]), t)
        with self.assertRaisesRegex(O.TrustError, "rollback"):
            st2.accept_base_list(g2.root.base_list(4, t, t + DAY, revoked=rv), t)
        with self.assertRaisesRegex(O.TrustError, "same sequence"):
            st2.accept_base_list(g2.root.base_list(5, t, t + 2 * DAY, revoked=rv), t)
        with self.assertRaisesRegex(O.TrustError, "un-retired"):
            st2.accept_base_list(g2.root.base_list(6, t, t + DAY, revoked=rv), t)
        with self.assertRaisesRegex(O.TrustError, "retired"):
            st2.accept_issue(g2.root.issue(l2, 7, kid_of(p1), kid_of(p2), t, t + DAY), t)

    # ---------------- epochs (equal-epoch rule, H-2, H-3) ----------------
    def test_T_O6_11_epochs_and_reprovision_keep_link_id(self):
        g, st, link_id, w, (sk, pk), (sk2, pk2) = gate_and_store()
        a, b = kid_of(pk), kid_of(pk2)
        st.accept_issue(w, T.T0)  # equal epoch, same certificate: accepted again
        with self.assertRaisesRegex(O.TrustError, "strictly higher epoch"):
            st.accept_issue(g.root.issue(link_id, 0, a, b, T.T0, T.T0 + 2 * DAY), T.T0)
        # H-3: node B is lost and re-provisioned with a brand-new K1; same link id, next epoch, old key revoked
        sk3, pk3 = crypto.dsa_generate()
        w1 = g.root.issue(link_id, 1, a, kid_of(pk3), T.T0, T.T0 + 20 * DAY)
        st.accept_issue(w1, T.T0)
        with self.assertRaisesRegex(O.TrustError, "lower than current"):
            st.accept_issue(w, T.T0)
        st.accept_base_list(g.root.base_list(2, T.T0, T.T0 + 20 * DAY, revoked=[b]), T.T0)
        st.accept_addition(g.op.addition(g.delegation, 2, 1, st.add_hash, T.T0, T.T0 + DAY), T.T0)
        with self.assertRaises(O.TrustError):
            st.admit(link_id, a, b, T.T0)  # the old key is out
        bind = st.admit(link_id, a, kid_of(pk3), T.T0)
        self.assertEqual(bind, O.binding(O.parse(w1)))
        self.assertNotEqual(bind, O.binding(O.parse(w)))  # the epoch is inside the binding
        # end to end: the replacement node completes a handshake on the same link id
        p = Pair(start=False)
        g3 = p.gate
        sk4, pk4 = crypto.dsa_generate()
        w2 = g3.root.issue(p.link_id, 1, p.kI, kid_of(pk4), T.T0, T.T0 + 20 * DAY)
        for s in (p.tsI,):
            s.accept_issue(w2, T.T0)
        ts4 = g3.store(sk4)
        ts4.accept_issue(w2, T.T0)
        p.ink.register(kid_of(pk4), pk4)
        p.R = S.Endpoint("R", "R", sk4, pk4, p.ink, p.bouncer, p.clock, custody=ts4)
        p.L.b = p.R
        p.I.peer_kid = kid_of(pk4)
        p.I.start(p.ops)
        self.assertTrue(p.establish())
        self.assertEqual(p.R.link_id, p.link_id)

    # ---------------- environments and pins (O6-B-06, B-LC.5) ----------------
    def test_T_O6_13_environment_isolation(self):
        g, st, link_id, w, (sk, pk), (sk2, pk2) = gate_and_store()
        prod_signed = O.Signer(g.root.sk, "prod").issue(O.new_link_id(set()), 0, kid_of(pk), kid_of(pk2), T.T0,
                                                         T.T0 + DAY)
        with self.assertRaisesRegex(O.TrustError, "environment mismatch"):
            st.accept_issue(prod_signed, T.T0)
        saved = TR.PROD_ROOT_FP
        try:
            TR.PROD_ROOT_FP = None
            with self.assertRaisesRegex(O.TrustError, "no prod root pinned"):
                O.TrustStore("prod", g.root.pk, sk, T.T0)
            TR.PROD_ROOT_FP = g.root.fp  # misconfiguration: the test root pinned in production
            with self.assertRaisesRegex(O.TrustError, "test root refused in production"):
                O.TrustStore("prod", g.root.pk, sk, T.T0)
            prod_sk, prod_pk = crypto.dsa_generate()
            TR.PROD_ROOT_FP = O.fingerprint(prod_pk)
            pst = O.TrustStore("prod", prod_pk, sk, T.T0)
            prod_root = O.Signer(prod_sk, "prod")
            with self.assertRaisesRegex(O.TrustError, "environment mismatch"):
                pst.accept_issue(O.Signer(prod_sk, "test").issue(link_id, 0, kid_of(pk), kid_of(pk2), T.T0,
                                                                 T.T0 + DAY), T.T0)
            with self.assertRaisesRegex(O.TrustError, "test key refused in production"):
                pst.accept_delegation(prod_root.delegate(g.op.pk, O.S_RENEW, 1, T.T0, T.T0 + DAY), T.T0)
        finally:
            TR.PROD_ROOT_FP = saved

    def test_T_O6_19_no_in_band_root_change(self):
        g, st, link_id, w, (sk, pk), (sk2, pk2) = gate_and_store()
        other_sk, other_pk = crypto.dsa_generate()
        other = O.Signer(other_sk, "test")
        with self.assertRaisesRegex(O.TrustError, "must be signed by the gate root"):
            st.accept_issue(other.issue(link_id, 5, kid_of(pk), kid_of(pk2), T.T0, T.T0 + DAY), T.T0)
        with self.assertRaisesRegex(O.TrustError, "does not match the build-time pin"):
            O.TrustStore("test", other_pk, sk, T.T0)

    def test_T_O6_17_pins_match_test_keys(self):
        r = O.fingerprint(crypto.dsa_public(import_secret(V.K_DSASEED, T.ROOT_SEED)))
        o = O.fingerprint(crypto.dsa_public(import_secret(V.K_DSASEED, T.OP_SEED)))
        self.assertEqual(r, TR.TEST_ROOT_FP)
        self.assertEqual({r, o}, set(TR.TEST_DENY))
        # cutover build: the pin as built (read from the source, since a production-build harness may reset it)
        self.assertIn('PROD_ROOT_FP = bytes.fromhex("ab1a333dc13f62aab7db3a66266919c9ae8ab394bcb79ba83a8502fe4da7c3cf098ae5f84cd08a30fd698f7ea1b929ec")', open(TR.__file__, encoding="utf-8").read())
        self.assertNotIn(bytes.fromhex("ab1a333dc13f62aab7db3a66266919c9ae8ab394bcb79ba83a8502fe4da7c3cf098ae5f84cd08a30fd698f7ea1b929ec"), TR.TEST_DENY)

    # ---------------- time and durable state ----------------
    def test_T_O6_14_untrusted_time(self):
        g, st, link_id, w, (sk, pk), (sk2, pk2) = gate_and_store()
        st.admit(link_id, kid_of(pk), kid_of(pk2), T.T0 + 100)
        with self.assertRaisesRegex(O.TrustError, "checkpoint"):
            st.admit(link_id, kid_of(pk), kid_of(pk2), T.T0 + 50)

    def test_T_O6_15_persisted_state_mac_and_reprovision(self):
        g, st, link_id, w, (sk, pk), (sk2, pk2) = gate_and_store()
        t = T.T0 + 60
        st.accept_addition(g.next_addition(t, blocked=[]), t)
        blob = st.save()
        st2 = O.TrustStore.load(blob, "test", g.root.pk, sk)
        self.assertEqual(st2.admit(link_id, kid_of(pk), kid_of(pk2), t + 1), st.admit(link_id, kid_of(pk),
                                                                                       kid_of(pk2), t + 1))
        self.assertEqual((st2.add_seq, st2.ckpt, len(st2.log)), (st.add_seq, t + 1, len(st.log)))
        bad = bytearray(blob)
        bad[40] ^= 1
        with self.assertRaises(O.NeedsReprovision):
            O.TrustStore.load(bytes(bad), "test", g.root.pk, sk)
        with self.assertRaises(O.NeedsReprovision):  # another node's key cannot vouch for this state
            O.TrustStore.load(blob, "test", g.root.pk, sk2)
        with self.assertRaises(O.NeedsReprovision):
            O.TrustStore.load(blob[:-1], "test", g.root.pk, sk)

    # ---------------- gate authorizations ----------------
    def test_T_O6_16_authorizations(self):
        g, st, *_ = gate_and_store()
        ph = sha384(b"payload")
        st.verify_authz(g.op.authz(g.delegation, ph, T.T0 + DAY), ph, T.T0)
        st.verify_authz(g.root.authz(None, ph, T.T0 + DAY), ph, T.T0)
        with self.assertRaisesRegex(O.TrustError, "does not cover"):
            st.verify_authz(g.op.authz(g.delegation, ph, T.T0 + DAY), sha384(b"other"), T.T0)
        op2_sk, _ = crypto.dsa_generate()
        op2 = O.Signer(op2_sk, "test")
        d2 = g.root.delegate(op2.pk, O.S_RENEW, 1, T.T0, T.T0 + DAY)
        st.accept_delegation(d2, T.T0)
        with self.assertRaisesRegex(O.TrustError, "not delegated for AUTHZ"):
            st.verify_authz(op2.authz(d2, ph, T.T0 + DAY), ph, T.T0)

    def test_T_O6_21_keytool_text_form_roundtrip(self):
        import os, sys
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
        import gate_keytool as K
        sk, pk = crypto.dsa_generate()
        blob = crypto.zgk1_seal(sk, PASS, 2, 2, "test")
        text = K.armor(blob, "2026-12-11")
        self.assertIn("Copy: 2 of 2", text)
        self.assertLessEqual(len([x for x in text.splitlines() if x and ":" not in x and "-----" not in x]), 4)
        self.assertEqual(K.dearmor(text), blob)
        self.assertEqual(K.header(blob)["fingerprint"], sha384(pk).hex())
        h, pk2 = crypto.zgk1_open(K.dearmor(text), PASS)
        self.assertEqual(pk2, pk)
        bad = text.replace(text.splitlines()[4][:6], "AAAAAA", 1)
        with self.assertRaises((ValueError, CryptoFailure, V.VaultError)):
            crypto.zgk1_open(K.dearmor(bad), PASS)

    def test_T_O6_22_revocation_survives_base_list_rollover(self):
        """O6-R7-01: a new base list cannot drop a key revoked by the previous base list or by any addition, and a
        link blocked by an addition stays blocked under the next base list."""
        g, st, link_id, w, (sk, pk), (sk2, pk2) = gate_and_store()
        a, b = kid_of(pk), kid_of(pk2)
        t = T.T0 + 60
        st.accept_base_list(g.root.base_list(10, t, t + 20 * DAY, revoked=[b]), t)
        with self.assertRaisesRegex(O.TrustError, "drops a revoked key"):
            st.accept_base_list(g.root.base_list(11, t, t + 20 * DAY), t)  # omits b
        x_sk, x_pk = crypto.dsa_generate()
        st.accept_addition(g.op.addition(g.delegation, 10, 1, st.add_hash, t, t + DAY, revoked=[kid_of(x_pk)],
                                         blocked=[link_id]), t)
        with self.assertRaisesRegex(O.TrustError, "drops a revoked key"):
            st.accept_base_list(g.root.base_list(11, t, t + 20 * DAY, revoked=[b]), t)  # omits the addition's key
        st.accept_base_list(g.root.base_list(11, t, t + 20 * DAY, revoked=[b, kid_of(x_pk)]), t)
        st.accept_addition(g.op.addition(g.delegation, 11, 1, st.add_hash, t, t + DAY), t)
        self.assertTrue({b, kid_of(x_pk)} <= st.revoked)
        with self.assertRaisesRegex(O.TrustError, "blocked"):
            st.admit(link_id, a, b, t)  # the block from the earlier addition is still in force
        g2, st2, l2, w2, (s1, p1), (s2, p2) = gate_and_store()
        st2.accept_base_list(g2.root.base_list(2, t, t + 20 * DAY, revoked=[kid_of(p2)]), t)
        st2.accept_addition(g2.op.addition(g2.delegation, 2, 1, st2.add_hash, t, t + DAY), t)
        with self.assertRaisesRegex(O.TrustError, "endpoint key revoked"):
            st2.admit(l2, kid_of(p1), kid_of(p2), t)
        blob = st.save()  # the rule also holds when the state is reloaded
        st3 = O.TrustStore.load(blob, "test", g.root.pk, sk)
        with self.assertRaisesRegex(O.TrustError, "drops a revoked key"):
            st3.accept_base_list(g.root.base_list(12, t, t + 20 * DAY, revoked=[b]), t)

    # ---------------- R8: H-5 lift, record v2, Admission, rekey re-admission ----------------
    def _blocked_store(self):
        g, st, link_id, w, (sk, pk), (sk2, pk2) = gate_and_store()
        t = T.T0 + 60
        st.accept_addition(g.next_addition(t, blocked=[link_id]), t)
        return g, st, link_id, (sk, pk), (sk2, pk2), t

    def test_T_O6_23_root_lift_restores_the_link(self):
        g, st, link_id, (sk, pk), (sk2, pk2), t = self._blocked_store()
        a, b = kid_of(pk), kid_of(pk2)
        with self.assertRaisesRegex(O.TrustError, "blocked"):
            st.admit(link_id, a, b, t)
        ref = sha384(b"Human Gate review record: block on this link was wrong")
        st.accept_base_list(g.root.base_list(2, t, t + 20 * DAY, lifts=[(link_id, ref)]), t)
        st.accept_addition(g.op.addition(g.delegation, 2, 1, st.add_hash, t, t + DAY), t)
        st.admit(link_id, a, b, t)  # the link and its id are back
        self.assertEqual(st.lifts, [(2, link_id, ref)])
        st2 = O.TrustStore.load(st.save(), "test", g.root.pk, sk)  # lift and its decision ref survive reload
        self.assertEqual(st2.lifts, [(2, link_id, ref)])
        st2.admit(link_id, a, b, t + 1)

    def test_T_O6_24_operational_signer_cannot_lift(self):
        g, st, link_id, (sk, pk), (sk2, pk2), t = self._blocked_store()
        with self.assertRaisesRegex(O.TrustError, "must be signed by the gate root"):
            st.accept_base_list(g.op.base_list(2, t, t + DAY, lifts=[(link_id, sha384(b"x"))]), t)
        self.assertIn(link_id, st.blocked)

    def test_T_O6_25_lift_preconditions_and_atomicity(self):
        g, st, link_id, (sk, pk), (sk2, pk2), t = self._blocked_store()
        other = O.new_link_id(g.registry)
        with self.assertRaisesRegex(O.TrustError, "not blocked"):
            st.accept_base_list(g.root.base_list(2, t, t + DAY, lifts=[(other, sha384(b"r"))]), t)
        with self.assertRaisesRegex(O.TrustError, "retired link id cannot be lifted"):
            st.accept_base_list(g.root.base_list(2, t, t + DAY, retired=[link_id],
                                                 lifts=[(link_id, sha384(b"r"))]), t)
        before = (st.base.hash, st.add_seq, st.add_hash, set(st.blocked), st.revoked, list(st.log))
        x_sk, x_pk = crypto.dsa_generate()
        with self.assertRaisesRegex(O.TrustError, "not blocked"):  # one good lift + one bad: nothing changes
            st.accept_base_list(g.root.base_list(2, t, t + DAY, revoked=[kid_of(x_pk)],
                                                 lifts=[(link_id, sha384(b"r")), (other, sha384(b"r"))]), t)
        self.assertEqual(before, (st.base.hash, st.add_seq, st.add_hash, set(st.blocked), st.revoked, list(st.log)))
        self.assertIn(link_id, st.blocked)

    def test_T_O6_26_reblock_after_lift(self):
        g, st, link_id, (sk, pk), (sk2, pk2), t = self._blocked_store()
        st.accept_base_list(g.root.base_list(2, t, t + 20 * DAY, lifts=[(link_id, sha384(b"r"))]), t)
        st.accept_addition(g.op.addition(g.delegation, 2, 1, st.add_hash, t, t + DAY, blocked=[link_id]), t)
        with self.assertRaisesRegex(O.TrustError, "blocked"):
            st.admit(link_id, kid_of(pk), kid_of(pk2), t)

    def test_T_O6_27_record_version_1_refused(self):
        g, st, link_id, w, (sk, pk), (sk2, pk2) = gate_and_store()
        rec = O.parse(w)
        tbs = bytearray(rec.tbs)
        tbs[4] = 1  # an R7 (version 1) record, validly signed by the root
        tbs = bytes(tbs)
        from zpqc.enc import lp
        v1 = lp(tbs) + crypto.dsa_sign(g.root.sk, tbs, "ZERVAN-O6 ISSUE")
        with self.assertRaisesRegex(O.TrustError, "version 2 only"):
            st.accept_issue(v1, T.T0)

    def test_T_O6_28_duplicate_lift_refused(self):
        g, st, link_id, (sk, pk), (sk2, pk2), t = self._blocked_store()
        dup = g.root.base_list(2, t, t + DAY, lifts=[(link_id, sha384(b"1")), (link_id, sha384(b"2"))])
        with self.assertRaisesRegex(O.TrustError, "not canonical"):
            st.accept_base_list(dup, t)

    def test_T_O6_29_admission_is_store_bound_and_reconfirmed(self):
        g, st, link_id, w, (sk, pk), (sk2, pk2) = gate_and_store()
        a, b = kid_of(pk), kid_of(pk2)
        adm = st.admission(link_id, a, b, T.T0)
        self.assertEqual(adm.confirm(st, T.T0), O.binding(O.parse(w)))
        other = g.store(sk)  # same node, same gate, a different store object
        with self.assertRaisesRegex(O.TrustError, "another trust store"):
            adm.confirm(other, T.T0)
        with self.assertRaisesRegex(O.TrustError, "issued only by"):
            O.Admission(object(), st, link_id, 0, adm.issue_hash, a, b, adm.binding)
        sk3, pk3 = crypto.dsa_generate()
        st.accept_issue(g.root.issue(link_id, 1, a, kid_of(pk3), T.T0, T.T0 + DAY), T.T0)
        with self.assertRaises(O.TrustError):  # new epoch: old evidence is stale
            adm.confirm(st, T.T0)
        adm2 = st.admission(link_id, a, kid_of(pk3), T.T0)
        st.accept_addition(g.next_addition(T.T0, blocked=[link_id]), T.T0)
        with self.assertRaisesRegex(O.TrustError, "blocked"):
            adm2.confirm(st, T.T0)

    def test_T_O6_30_rekey_requires_readmission(self):
        p = Pair()
        self.assertTrue(p.establish())
        now = p.clock.now_ms() // 1000
        p.tsI.accept_addition(p.gate.next_addition(now, revoked=[p.kR]), now)
        self.assertFalse(p.I.start_rekey())
        self.assertEqual(p.I.state, "TERMINATED")
        self.assertIn("O-6 re-admission failed at rekey", p.I.reason)
        q = Pair()
        self.assertTrue(q.establish())
        now = q.clock.now_ms() // 1000
        q.tsR.accept_addition(q.gate.next_addition(now, blocked=[q.link_id]), now)  # only R learns of the block
        self.assertTrue(q.I.start_rekey())
        q.run(300)
        self.assertEqual(q.R.state, "TERMINATED")
        self.assertIn("rekey failure: O-6", q.R.reason)

    def test_T_O6_20_link_ids_issued_once(self):
        reg = set()
        ids = {O.new_link_id(reg) for _ in range(500)}
        self.assertEqual(len(ids), 500)
        self.assertEqual(ids, reg)
        self.assertTrue(all(len(x) == 48 for x in ids))


if __name__ == "__main__":
    unittest.main()
