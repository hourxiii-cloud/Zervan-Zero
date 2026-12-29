"""Separate evidence for the 24 claims that the original v41 release tests state but cannot prove (see EVIDENCE.json).

Each test names an expected value, reads the same fact from the record or the Git history of that moment, and then asks the old
checker (build_result) for its answer. Both must equal the expected value. The expected value is never taken from the checker.
Started only by kit/tools/release_moments.py, beside the old tree of the moment: Candidate at 2d101330, Promoted at e4ce2601."""
import hashlib
import importlib.util
import json
import subprocess
import unittest
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
TREE = HERE.parent / "zervan"
CANDIDATE = "2d1013304c6c13efd08fc3a9d7aed7804642cde2"
CANDIDATE_TREE = "e0c04a16a3490ebfd1eb9c3b55c0aeaaba05fd82"
BINDING = ("a10866f56d588ba1e6cab70fc71d44cc895dd6e26ce0d5e3e276690d2f19c983"
           "3b7c61c95eb19003c5587ae17ab0e2e83e9813de652f7dfda0719f27b7f96f2a")
MAIN_BEFORE = "6348e34117d0186a16298b5a00b20479bb15ffc8"
TRANSITION = "62bd3c9f54d46034181c9d94a443757a857423c1"      # the next commit: it added the authorization receipt
RECEIPT = "receipts/promotion/R8_E_HUMAN_GATE_AUTHORIZATION_RECEIPT.json"
PROMOTION = "receipts/promotion/R7_L_PROMOTION_RECEIPT.json"
RING7 = "contracts/validation/RING7_AGGREGATE_DOCUMENTATION_PROMOTION_READINESS_CLOSURE.md"
BOUNDARY = "contracts/promotion/RING8_HUMAN_GATE_PROMOTION_BOUNDARY.md"
DECISION = "contracts/promotion/PROMOTION_DECISION_CONTRACT.md"


def git(*args):
    return subprocess.run(["git", *args], cwd=TREE, text=True, capture_output=True, check=True).stdout.strip()


def record(path):
    return json.loads((TREE / path).read_text(encoding="utf-8"))


def lines(path):
    return [l.strip() for l in (TREE / path).read_text(encoding="utf-8").splitlines()]


def checker(name):
    spec = importlib.util.spec_from_file_location(name, TREE / "tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Claim(unittest.TestCase):
    CHECKER = ""

    def claim(self, key, expected, **records):
        self.assertTrue(records)
        for source, value in records.items():
            self.assertEqual(value, expected, f"record: {source}")
        self.assertEqual(checker(self.CHECKER).build_result()[key], expected, "the old checker's answer")


class Candidate(Claim):
    """2d101330 on candidate/v41-complete: the commit that the recorded authorization receipt names."""
    CHECKER = "validate_pre_promotion_verification"

    def test_candidate_branch(self):
        self.claim("candidate_branch", "candidate/v41-complete", promotion_receipt=record(PROMOTION)["source_branch"],
                   version=record("VERSION.json")["development_branch"], git=git("branch", "--show-current"))

    def later(self):
        """The recorded authorization receipt. The next commit holds it; this moment's tree does not."""
        return json.loads(git("show", f"{TRANSITION}:{RECEIPT}"))

    def test_candidate_commit(self):
        self.claim("candidate_commit", CANDIDATE, git=git("rev-parse", "HEAD"), receipt=self.later()["candidate_commit"])

    def test_candidate_tree(self):
        self.claim("candidate_tree", CANDIDATE_TREE, git=git("rev-parse", "HEAD^{tree}"), receipt=self.later()["candidate_tree"])

    def test_binding_sha512(self):
        blob = lambda path: git("rev-parse", f"HEAD:{path}")
        payload = {
            "schema_version": "1.0", "record_type": "PROMOTION_CANDIDATE_BINDING", "ring": "R8-C",
            "native_version": "vTemporal.41.0", "implementation_identity": "v41 Complete", "repository": "hourxiii-cloud/Zervan-Central",
            "candidate_branch": "candidate/v41-complete", "candidate_commit": git("rev-parse", "HEAD"),
            "candidate_tree": git("rev-parse", "HEAD^{tree}"), "target_branch": "main",
            "ring7_closure_path": RING7, "ring7_closure_blob": blob(RING7), "r8a_boundary_path": BOUNDARY, "r8a_boundary_blob": blob(BOUNDARY),
            "r8b_decision_contract_path": DECISION, "r8b_decision_contract_blob": blob(DECISION),
            "binding_serialization": "JSON_SORTED_KEYS_COMPACT_UTF8", "authority_state": "NONE", "human_gate_state": "ACTIVE"}
        recomputed = hashlib.sha512(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
        self.claim("binding_sha512", BINDING, recomputed=recomputed, receipt=self.later()["binding_sha512"])

    def test_target_branch(self):
        self.claim("target_branch", "main", promotion_receipt=record(PROMOTION)["target_branch"],
                   version=record("VERSION.json")["canonical_branch"], receipt=self.later()["target_branch"])

    def test_target_commit(self):
        """GitHub's log, not Git history, says where main was. Two entries bound the time, and this moment lies between them."""
        seen = json.loads((HERE / "MAIN_BEFORE_V41_PROMOTION.json").read_text(encoding="utf-8"))
        first, then = seen["moved_to"], seen["moved_away"]
        self.assertEqual((first["ref"], then["ref"], then["after"]), ("refs/heads/main", "refs/heads/main", CANDIDATE))
        start, end = (datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00")) for e in (first, then))
        self.assertTrue(start < datetime.fromisoformat(git("show", "-s", "--format=%cI", "HEAD")) < end, "outside the recorded time")
        self.claim("target_commit", MAIN_BEFORE, moved_to=first["after"], moved_away=then["before"])

    def valid(self, key, name, *stated, **how):
        """A ring is valid when its own checker, not the one under test, finds nothing wrong and its record says so."""
        for path, line in stated:
            self.assertIn(line, lines(path))
        self.claim(key, True, own_checker=checker(name).validate(**how) == [])

    def test_ring7_ready(self):
        self.valid("ring7_ready", "validate_ring7_aggregate_closure", (RING7, "RING 7 RESULT: PASS"),
                   (RING7, "PROMOTION READINESS READY_FOR_HUMAN_GATE"), run_dependency=False)

    def test_r8a(self):
        self.valid("r8a_valid", "validate_ring8_human_gate_boundary", (BOUNDARY, "R8-A INSTANTIATED."))

    def test_r8b(self):
        self.valid("r8b_valid", "validate_promotion_decision_contract", (DECISION, "R8-B PROMOTION DECISION CONTRACT COMPLETE."))

    def test_r8c(self):
        self.valid("r8c_valid", "validate_promotion_candidate_binding",
                   ("contracts/promotion/PROMOTION_CANDIDATE_BINDING.md", "R8-C PROMOTION CANDIDATE BINDING COMPLETE."))

    def test_no_decision(self):
        """Shows that this tree holds no recorded decision. It says nothing about decisions outside the examined tree."""
        self.assertEqual(self.later()["decision"], "APPROVE")        # the next commit holds the recorded authorization receipt
        self.assertIn("Decision instance = NONE.", lines("contracts/promotion/PRE_PROMOTION_VERIFICATION.md"))
        self.claim("decision_instance", "NONE", receipt=record(RECEIPT)["decision"] if (TREE / RECEIPT).exists() else "NONE")

    def state(self, key, expected, line, **records):
        for path in (RING7, BOUNDARY):
            self.assertIn(line, lines(path))
        self.claim(key, expected, promotion_receipt=record(PROMOTION)[key], **records)

    def test_not_authorized(self):
        self.state("human_gate_authorization", "NOT_GRANTED", "Human Gate Authorization: NOT_GRANTED")

    def test_authority_none(self):
        self.state("authority_state", "NONE", "Authority: NONE")

    def test_human_gate_active(self):
        self.state("human_gate_state", "ACTIVE", "Human Gate: ACTIVE")

    def test_candidate_state(self):
        self.state("promotion_state", "CANDIDATE", "Promotion State: CANDIDATE", version=record("VERSION.json")["promotion_state"])

    def test_not_canonical(self):
        self.state("canonical", False, "Canonical: FALSE", version=record("VERSION.json")["canonical"])

    def test_not_promoted(self):
        self.state("promoted", False, "Promoted: FALSE")

    def test_not_merged(self):
        self.state("merged", False, "Merged: FALSE", git=git("rev-parse", "origin/main") == git("rev-parse", "HEAD"))

    def test_disposition(self):
        self.assertEqual(checker(self.CHECKER).validate(), [])
        text = lines("contracts/promotion/PRE_PROMOTION_VERIFICATION.md")
        start = text.index("Successful bounded verification produces:")
        self.claim("disposition", "PRE_PROMOTION_VERIFIED", contract=next(l for l in text[start + 1:] if l))


class Promoted(Claim):
    """e4ce2601 on main: the integrity check after the promotion."""
    CHECKER = "validate_post_promotion_integrity"
    CHANGE = "contracts/promotion/CANONICAL_VERSION_AUTHORITY_TRANSITION.md"

    def test_human_gate_granted(self):
        receipt = record(RECEIPT)
        self.assertEqual((receipt["decision"], receipt["decision_actor"], receipt["candidate_commit"]), ("APPROVE", "human", CANDIDATE))
        self.assertIn("Human Gate Authorization = GRANTED.", lines(self.CHANGE))
        self.claim("human_gate_authorization", "GRANTED", receipt=receipt["authorization_state"])

    def test_canonical(self):
        self.assertIn("Canonical = TRUE.", lines(self.CHANGE))
        version = record("VERSION.json")
        self.assertEqual(version["promotion_state"], "CANONICAL")
        self.claim("canonical", True, version=version["canonical"])

    def test_authority_none(self):
        self.assertIn("Authority remains NONE.", lines(self.CHANGE))
        self.claim("authority_state", "NONE", receipt=record(RECEIPT)["authority_state"])

    def test_human_gate_active(self):
        self.assertIn("Human Gate remains ACTIVE.", lines(self.CHANGE))
        self.claim("human_gate_state", "ACTIVE", receipt=record(RECEIPT)["human_gate_state"])

    def test_disposition(self):
        self.assertEqual(checker(self.CHECKER).validate(), [])
        text = lines("contracts/promotion/POST_PROMOTION_INTEGRITY_VERIFICATION.md")
        start = text.index("Successful R8-I verification produces:")
        self.claim("disposition", "POST_PROMOTION_INTEGRITY_VERIFIED", contract=next(l for l in text[start + 1:] if l))
