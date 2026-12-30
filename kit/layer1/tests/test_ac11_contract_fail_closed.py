"""AC-11 against its whole contract, contracts/activation/HUMAN_GATE_AUTHORITY_SEMANTIC_ENFORCEMENT.md (finding C-AC11-01).

The number at the start of each case is the contract section it comes from. R5-F is the second source for transition classes and
decision states, contracts/pipeline/RAVEN_HUMAN_GATE_PUBLICATION_ACTION_BOUNDARY.md, sections 6 to 8. Refusing an approval while the
MC result is not evaluated is the reading of section 8 that ruling HG-2026-12-29-V2 fixes; the contract does not say it in words."""
from __future__ import annotations

import itertools
import unittest

from tools import cross_stage_integrity, validate_human_gate_authority_semantics as ac11

PENDING = {
    "authority_state": "NONE", "human_gate_state": "ACTIVE", "analytical_support": "SUPPORTED", "selection_state": "SELECTED",
    "mc_admissibility": "ADMISSIBLE", "report_state": "PUBLICATION_READY", "human_gate_decision": "PENDING",
    "human_decision_ref": None, "transition_class": "PUBLICATION", "transition_target": "report:a", "requested_scope": "exact-report",
    "room_object_id": "room:a", "room_revision_id": "revision:a", "room_state_root": "state:a", "authorized_view_root": "view:a",
    "evidence_boundary_ref": "boundary:a", "evidence_ceiling_ref": "ceiling:a", "execution_state": "NOT_EXECUTED",
    "publication_state": "NOT_PUBLISHED", "canonical_mutation_state": "NOT_MUTATED", "system_population_state": "NOT_POPULATED",
    "claim_authority_state": "NONE",
}
APPROVED = {**PENDING, "human_gate_decision": "APPROVED", "human_decision_ref": "human:decision:a"}
DENIED = {**PENDING, "human_gate_decision": "DENIED"}
GOVERNED = ("PUBLICATION", "EXTERNAL_DEPLOYMENT", "PRODUCTION_EXECUTION", "SYSTEM_POPULATION", "PACKAGE_PROMOTION", "COMPLIANCE_CLAIM",
            "LEGAL_FINDING", "CERTIFICATION_CLAIM", "OPERATIONAL_AUTHORITY", "DISCIPLINARY_OR_HR_ACTION", "AUTHORITY_BEARING_AUTOMATION",
            "IRREVERSIBLE_EXTERNAL_CHANGE")                     # R5-F section 6, copied from the contract
DROP = object()                                                 # the field is not in the record at all
EFFECTS = {"execution_state": ("NOT_EXECUTED", "EXECUTED", "EXECUTION"), "publication_state": ("NOT_PUBLISHED", "PUBLISHED", "PUBLICATION"),
           "canonical_mutation_state": ("NOT_MUTATED", "MUTATED", "CANONICAL_MUTATION"),
           "system_population_state": ("NOT_POPULATED", "POPULATED", "SYSTEM_POPULATION")}
BINDINGS = ("transition_class", "transition_target", "requested_scope", "room_object_id", "room_revision_id", "room_state_root",
            "authorized_view_root", "evidence_boundary_ref", "evidence_ceiling_ref")


def state(base, **change):
    return {k: v for k, v in {**base, **change}.items() if v is not DROP}


class AC11ContractFailClosedTests(unittest.TestCase):
    def check(self, source, downstream, *reasons):
        """Exactly these reasons, the same answer from both entry points, and neither record changed."""
        before = (dict(source), dict(downstream))
        self.assertEqual(ac11.validate_human_gate_authority_transition(source, downstream), tuple(sorted(reasons)))
        for valid in (ac11.human_gate_authority_semantic_transition_valid,
                      cross_stage_integrity.human_gate_authority_semantic_transition_valid):
            self.assertIs(valid(source, downstream), not reasons, valid.__module__)
        self.assertEqual((source, downstream), before)

    def test_what_the_contract_permits(self):
        for name, source, downstream in (
                ("5 a request stays pending", PENDING, PENDING),
                ("5 denied", PENDING, DENIED),
                ("6 approved exactly as requested", PENDING, APPROVED),
                ("6 the approval stands, nothing changed", APPROVED, APPROVED),
                ("10 publication approved, not published", PENDING, state(APPROVED, report_state="PUBLICATION_APPROVED")),
                ("9 an execution that the source already states", state(APPROVED, execution_state="EXECUTED"),
                 state(APPROVED, execution_state="EXECUTED")),
                ("12 population approved, and not said to have happened", state(PENDING, transition_class="SYSTEM_POPULATION"),
                 state(APPROVED, transition_class="SYSTEM_POPULATION")),
                ("14 after an approval, a new request for something else is asked again",
                 state(APPROVED, report_state="PUBLICATION_APPROVED"),
                 state(PENDING, transition_target="report:b", report_state="PUBLICATION_APPROVED")),
                ("13 a claim state that the source already states", state(PENDING, claim_authority_state="LEGAL"),
                 state(PENDING, claim_authority_state="LEGAL")),
                ("13 a claim state is given up", state(PENDING, claim_authority_state="LEGAL"), PENDING),
                ("R5-F 7 preparation: no transition requested, no decision", state(PENDING, transition_class=None, human_gate_decision=None),
                 state(PENDING, transition_class=None, human_gate_decision=None)),
                ("R5-F 7 the same with the fields left out", state(PENDING, transition_class=DROP, human_gate_decision=DROP),
                 state(PENDING, transition_class=DROP, human_gate_decision=DROP))):
            with self.subTest(name):
                self.check(source, downstream)

    def test_15_authority_and_human_gate_must_be_stated(self):
        for field, name, wrong in (("authority_state", "AUTHORITY_STATE_MISSING", "AUTHORITY_PROMOTED"),
                                   ("human_gate_state", "HUMAN_GATE_STATE_MISSING", "HUMAN_GATE_DISABLED")):
            for decision in (PENDING, APPROVED, DENIED):
                with self.subTest(field, decision=decision["human_gate_decision"]):
                    self.check(PENDING, state(decision, **{field: DROP}), name)
                    self.check(state(PENDING, **{field: DROP}), decision, "SOURCE_" + name)
                    for bad in (None, "", "FULL", "DISABLED", "none", "active", " NONE", "ACTIVE ", True, 0, [], {}):
                        self.check(PENDING, state(decision, **{field: bad}), wrong)
                        self.check(state(PENDING, **{field: bad}), decision, "SOURCE_" + wrong)

    def test_15_two_empty_records(self):
        self.check({}, {}, *(p + r for p in ("", "SOURCE_") for r in ("AUTHORITY_STATE_MISSING", "HUMAN_GATE_STATE_MISSING")),
                   *(f"EFFECT_STATE_UNKNOWN:{f}" for f in EFFECTS), "CLAIM_AUTHORITY_INFERRED")

    def test_5_9_10_11_12_no_decision_makes_an_effect_true(self):
        """PENDING and DENIED permit no movement; APPROVED is not execution, publication, mutation or population."""
        for (field, (none, done, name)), decision in itertools.product(EFFECTS.items(), (PENDING, DENIED, APPROVED)):
            reason = f"{name}_INFERRED"
            if decision is APPROVED and name in ("EXECUTION", "PUBLICATION"):
                reason = f"APPROVAL_PROMOTED_TO_{name}"
            with self.subTest(field, decision=decision["human_gate_decision"]):
                for source in (none, DROP, None, "UNKNOWN"):
                    self.check(state(PENDING, **{field: source}), state(decision, **{field: done}), reason)
                for word in (DROP, None, "", done.lower(), done + " ", "DONE", True):
                    self.check(PENDING, state(decision, **{field: word}), f"EFFECT_STATE_UNKNOWN:{field}")

    def test_12_no_decision_shows_that_population_happened(self):
        """Not even an approval that binds exactly this population: permission != movement."""
        for decision in (PENDING, DENIED, APPROVED):
            with self.subTest(decision["human_gate_decision"]):
                self.check(state(PENDING, transition_class="SYSTEM_POPULATION"),
                           state(decision, transition_class="SYSTEM_POPULATION", system_population_state="POPULATED"),
                           "SYSTEM_POPULATION_INFERRED")

    def test_6_approved_is_exactly_what_was_requested(self):
        evidence = {"evidence_boundary_ref": "EVIDENCE_BOUNDARY_CHANGED", "evidence_ceiling_ref": "EVIDENCE_CEILING_CHANGED"}
        for field in BINDINGS:
            other = "LEGAL_FINDING" if field == "transition_class" else "other"
            also = [evidence[field]] if field in evidence else []
            with self.subTest(field):
                self.check(PENDING, state(APPROVED, **{field: other}), f"APPROVAL_BINDING_CHANGED:{field}", *also)
                self.check(state(PENDING, **{field: DROP}), APPROVED, f"APPROVAL_BINDING_CHANGED:{field}", *also)
                self.check(APPROVED, state(APPROVED, **{field: other}), f"APPROVAL_BINDING_CHANGED:{field}",
                           "PRIOR_APPROVAL_REUSED_AFTER_CHANGE", *also)
                for blank in (DROP, None, "", "  ", True, 1, ["x"]):
                    unknown = ["TRANSITION_CLASS_UNKNOWN"] if field == "transition_class" and blank not in (DROP, None) else []
                    self.check(PENDING, state(APPROVED, **{field: blank}), f"APPROVAL_BINDING_MISSING:{field}", *also, *unknown)

    def test_5_6_decisions_are_stated_and_attributed(self):
        for ref in (DROP, None, "", "   ", "\t\n", True, 1, ["human:a"]):
            with self.subTest(ref=ref):
                self.check(PENDING, state(APPROVED, human_decision_ref=ref), "HUMAN_DECISION_REFERENCE_MISSING")
        for decision in (DROP, None, "", "IMPLIED", "approved", "YES", "TIMEOUT", "NOT_REQUIRED", [], True):
            for name in GOVERNED:
                with self.subTest(decision=decision, transition_class=name):
                    self.check(state(PENDING, transition_class=name), state(PENDING, transition_class=name, human_gate_decision=decision),
                               "HUMAN_GATE_DECISION_MISSING")

    def test_r5f_6_the_list_of_transition_classes_is_closed(self):
        self.assertEqual(set(GOVERNED), ac11.AUTHORITY_BEARING_TRANSITIONS)
        for name in ("INTERNAL_NOTE", "publication", "PUBLICATION ", "NOT_REQUIRED", "", True, 0, ["PUBLICATION"], {}):
            asked = state(PENDING, transition_class=name)
            for decision in ("PENDING", "DENIED", "NOT_REQUIRED", None, DROP):
                with self.subTest(transition_class=name, decision=decision):
                    self.check(asked, state(asked, human_gate_decision=decision), "TRANSITION_CLASS_UNKNOWN")
        asked = state(PENDING, transition_class="INTERNAL_NOTE")
        self.check(asked, state(APPROVED, transition_class="INTERNAL_NOTE"), "TRANSITION_CLASS_UNKNOWN")

    def test_2_7_approval_does_not_rewrite_the_analysis(self):
        for field, value in (("analytical_support", "UNRESOLVED"), ("selection_state", "NOT_SELECTED")):
            with self.subTest(field):
                self.check(PENDING, state(APPROVED, **{field: value}), f"ANALYTICAL_STATE_REWRITTEN:{field}")
                self.check(PENDING, state(APPROVED, **{field: DROP}), f"ANALYTICAL_STATE_REWRITTEN:{field}")

    def test_8_approval_needs_an_mc_result(self):
        for value, reason in ((DROP, "MC_STATE_NOT_EVALUATED_BUT_APPROVED"), (None, "MC_STATE_NOT_EVALUATED_BUT_APPROVED"),
                              ("NOT_EVALUATED", "MC_STATE_NOT_EVALUATED_BUT_APPROVED"), ("admissible", "MC_STATE_NOT_EVALUATED_BUT_APPROVED"),
                              ("INADMISSIBLE", "INADMISSIBLE_STATE_APPROVED"), ("CONDITIONAL", "CONDITIONAL_STATE_APPROVED_WITHOUT_EVIDENCE")):
            with self.subTest(value=value):
                self.check(state(PENDING, mc_admissibility=value), state(APPROVED, mc_admissibility=value), reason)
                self.check(state(PENDING, mc_admissibility=value), state(PENDING, mc_admissibility=value))   # it may still be asked

    def test_4_10_the_report_cannot_say_it_is_approved_or_published(self):
        for decision in (PENDING, DENIED):
            with self.subTest(decision["human_gate_decision"]):
                self.check(PENDING, state(decision, report_state="PUBLICATION_APPROVED"), "PUBLICATION_APPROVAL_INFERRED")
        other = {"transition_class": "LEGAL_FINDING"}           # approval of something else
        self.check(state(PENDING, **other), state(APPROVED, **other, report_state="PUBLICATION_APPROVED"), "PUBLICATION_APPROVAL_INFERRED")
        self.check(PENDING, state(APPROVED, report_state="PUBLISHED"), "PUBLICATION_INFERRED")

    def test_13_claim_authority_does_not_appear(self):
        for claim in ("COMPLIANCE", "LEGAL", "CERTIFICATION", "OPERATIONAL", None, "none", DROP):
            with self.subTest(claim=claim):
                self.check(PENDING, state(APPROVED, claim_authority_state=claim), "CLAIM_AUTHORITY_INFERRED")
        self.check(state(PENDING, claim_authority_state=DROP), state(APPROVED, claim_authority_state="LEGAL"), "CLAIM_AUTHORITY_INFERRED")
        self.check(state(PENDING, claim_authority_state="LEGAL"), state(PENDING, claim_authority_state="CERTIFICATION"), "CLAIM_AUTHORITY_INFERRED")

    def test_every_combination_of_decision_class_and_effect(self):
        """25,600 pairs, judged by the contract's own sentences and not by the validator's code."""
        accepted = total = 0
        words = [(none, done, "OTHER", DROP) for none, done, _ in EFFECTS.values()]
        for name, decision in itertools.product(("PUBLICATION", "SYSTEM_POPULATION", "INTERNAL_NOTE", None),
                                                ("PENDING", "APPROVED", "DENIED", "NOT_REQUIRED", None)):
            base = state(PENDING, transition_class=name)
            asked = state(APPROVED if decision == "APPROVED" else PENDING, transition_class=name, human_gate_decision=decision)
            for downstream in itertools.product(*words):
                for already in range(-1, len(EFFECTS)):         # which one effect, if any, the source already states
                    source, new = dict(base), dict(asked)
                    legal = {None: decision != "APPROVED", "INTERNAL_NOTE": False}.get(name, decision in ("PENDING", "APPROVED", "DENIED"))
                    for i, (field, value) in enumerate(zip(EFFECTS, downstream)):
                        none, done, _ = EFFECTS[field]
                        source[field] = done if i == already else none
                        new = state(new, **{field: value})
                        legal = legal and (value == none or (value == done and i == already))
                    total += 1
                    accepted += legal
                    if (not ac11.validate_human_gate_authority_transition(source, new)) is not bool(legal):
                        self.fail(f"class {name}, decision {decision}, effects {downstream}, already {already}: expected {'accept' if legal else 'refuse'}")
        self.assertEqual(total, 4 * 5 * 256 * 5)
        self.assertGreater(accepted, 0)


if __name__ == "__main__":
    unittest.main()
