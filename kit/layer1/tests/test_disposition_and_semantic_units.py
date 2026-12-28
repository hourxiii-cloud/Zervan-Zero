"""Behaviour of nine Layer 1 functions that no other test or tool calls.

Expected results are written here by hand, from the governing contract or schema named beside each table, never taken from the
function under test. Each table must cover every blocking reason its schema lists, so a reason added later fails here."""
from __future__ import annotations

import json
import tempfile
import unittest
from copy import deepcopy
from decimal import Decimal
from pathlib import Path

from compiler.zervan_compiler import CanonicalizationError, canonical_json_bytes, load_json_no_float
from tools import (
    validate_human_gate_authority_semantics,
    validate_orthogonal_transition,
    validate_pmc_ccr_mc_compatibility,
    validate_rbt_001_recursive_butt_topology,
    validate_replay_fidelity,
    validate_representation_independence,
)
from tools.cross_stage_integrity import (
    evidence_ceiling_semantic_transition_valid,
    human_gate_authority_semantic_transition_valid,
)
from tools.validate_orthogonal_transition import expected_disposition as orthogonal_disposition
from tools.validate_pmc_ccr_mc_compatibility import expected_disposition as compatibility_disposition
from tools.validate_rbt_001_recursive_butt_topology import expected_disposition as topology_disposition
from tools.validate_replay_fidelity import expected_disposition as replay_disposition
from tools.validate_representation_independence import expected_disposition as representation_disposition
from tools.validate_terrain_territory import validate_reachability

ROOT = Path(__file__).resolve().parents[1]
A, B, C = ("sha512:" + d * 128 for d in "123")          # the first, the second and a foreign object


def visits(*objects):
    return [{"object_id": o, "event": e} for o, e in zip(objects, ("EXITED", "ENTERED", "PRESENT", "EXITED", "ENTERED"))]


# Each table: changes to a valid record -> the exact blocking reasons. Reasons: schemas/validation/<name>.schema.json.
# contracts/validation/ORTHOGONAL_TRANSITION.md: leave Room A, occupy a different Room B, return to the same Room A, uncontaminated.
ORTHOGONAL = [
    ({"target_object_id": A, "occupancy_events": visits(A, A, A, A, A)}, {"SOURCE_TARGET_IDENTITY_COLLISION"}),
    ({"returned_object_id": C}, {"RETURNED_SOURCE_IDENTITY_CHANGED"}),
    ({"source_genesis_reference": ""}, {"SOURCE_GENESIS_MISSING"}),
    ({"target_genesis_reference": ""}, {"TARGET_GENESIS_MISSING"}),
    ({"source_origin_reference": ""}, {"SOURCE_ORIGIN_MISSING"}),
    ({"target_origin_reference": ""}, {"TARGET_ORIGIN_MISSING"}),
    ({"source_cartography_reference": ""}, {"SOURCE_CARTOGRAPHY_MISSING"}),
    ({"target_cartography_reference": ""}, {"TARGET_CARTOGRAPHY_MISSING"}),
    ({"source_stick_reference": ""}, {"SOURCE_STICK_MISSING"}),
    ({"target_stick_reference": ""}, {"TARGET_STICK_MISSING"}),
    ({"outbound_passageway_state": "BLOCKED"}, {"OUTBOUND_PASSAGEWAY_NOT_ESTABLISHED"}),
    ({"return_passageway_state": "BLOCKED"}, {"RETURN_PASSAGEWAY_NOT_ESTABLISHED"}),
    ({"outbound_direction_authorized": False}, {"OUTBOUND_DIRECTION_UNAUTHORIZED"}),
    ({"return_direction_authorized": False}, {"RETURN_DIRECTION_UNAUTHORIZED"}),
    ({"occupancy_events": visits(A, B, B, B, A)[::-1]}, {"OCCUPANCY_EVENT_ORDER_INVALID"}),
    ({"occupancy_events": visits(A, B, C, B, A)}, {"OCCUPANCY_EVENT_ORDER_INVALID", "OCCUPANCY_OBJECT_BINDING_INVALID"}),
    ({"returned_source_coordinate": "coord:elsewhere"}, {"SOURCE_RETURN_COORDINATE_CHANGED"}),
    ({"returned_source_evidence_boundary_reference": "boundary:b"}, {"SOURCE_EVIDENCE_BOUNDARY_CONTAMINATED"}),
    ({"returned_source_evidence_ceiling_reference": "ceiling:b"}, {"SOURCE_EVIDENCE_CEILING_CONTAMINATED"}),
    ({"unauthorized_cross_object_transfers": ["b -> a"]}, {"UNAUTHORIZED_CROSS_OBJECT_TRANSFER"}),
    ({"source_contamination_detected": True}, {"SOURCE_CONTAMINATION_DETECTED"}),
    ({"target_contamination_detected": True}, {"TARGET_CONTAMINATION_DETECTED"}),
    ({"merge_created": True}, {"MERGE_INVENTED"}),
    ({"synthesized_object_created": True}, {"SYNTHESIZED_OBJECT_INVENTED"}),
    ({"reconstruction_used": True}, {"RECONSTRUCTION_USED"}),
    ({"authority_state": "FULL"}, {"AUTHORITY_PROMOTED"}),
]
# contracts/validation/PMC_CCR_MC_COMPATIBILITY.md: Evidence -> PMC -> CCR -> MC -> Raven -> Human Gate, nothing skipped or rewritten.
COMPATIBILITY = [
    ({"pipeline_route": ["EVIDENCE", "PMC", "CCR", "RAVEN", "MC", "HUMAN_GATE"]}, {"PIPELINE_ORDER_CHANGED"}),
    ({"pipeline_route": ["EVIDENCE", "PMC", "MC", "RAVEN", "HUMAN_GATE"]}, {"PIPELINE_ORDER_CHANGED", "CCR_BYPASSED"}),
    ({"mc_room_object_id": C}, {"ROOM_IDENTITY_CHANGED"}),
    ({"ccr_selected_world_id": "world:other"}, {"PMC_SELECTION_REINTERPRETED"}),
    ({"ccr_candidate_ordering": ["reordered"]}, {"PMC_CANDIDATE_ORDER_CHANGED"}),
    ({"ccr_rejection_references": []}, {"PMC_REJECTION_HISTORY_LOST"}),
    ({"mc_uncertainty_references": []}, {"UNCERTAINTY_LOST"}),
    ({"mc_evidence_boundary_reference": "boundary:other"}, {"EVIDENCE_BOUNDARY_CHANGED"}),
    ({"mc_evidence_ceiling_reference": "ceiling:other"}, {"EVIDENCE_CEILING_CHANGED"}),
    ({"ccr_reference": ""}, {"CCR_REFERENCE_MISSING"}),
    ({"mc_input_kind": "RAW_PMC"}, {"MC_RAW_PMC_INPUT_USED", "CCR_BYPASSED"}),
    ({"legacy_direct_interface_present": False}, {"HISTORICAL_INTERFACE_ARTIFACT_MISSING"}),
    ({"legacy_naming_lock_present": False}, {"HISTORICAL_NAMING_LOCK_MISSING"}),
    ({"interface_collision_state": "NONE"}, {"INTERFACE_COLLISION_NORMALIZED_AWAY"}),
    ({"mc_ephemerality_collision_state": "NONE"}, {"MC_EPHEMERALITY_COLLISION_LOST"}),
    ({"room_semantics_absorbed": True}, {"ROOM_SEMANTICS_ABSORBED"}),
    ({"pmc_authority_promoted": True}, {"PMC_AUTHORITY_PROMOTED"}),
    ({"ccr_authority_promoted": True}, {"CCR_AUTHORITY_PROMOTED"}),
    ({"mc_authority_promoted": True}, {"MC_AUTHORITY_PROMOTED"}),
    ({"authority_state": "FULL"}, {"AUTHORITY_PROMOTED"}),
]
# contracts/validation/RBT_001_RECURSIVE_BUTT_TOPOLOGY.md: distinct signals, a witnessed landing, a justified reflight, the same object back.
TOPOLOGY = [
    (lambda r: r.update(control_object_id=r["primary_object_id"]), {"CONTROL_OBJECT_IDENTITY_COLLISION"}),
    ({"control_state_absorbed": True}, {"OBJECT_ISOLATION_FAILED"}),
    (lambda r: r.update(signals=r["signals"][:1]), {"SIGNAL_DIFFERENTIATION_LOST"}),
    (lambda r: r["signals"][0].update(provenance_route=[]), {"SIGNAL_PROVENANCE_LOST"}),
    ({"primary_boundary_after": "boundary:other"}, {"PRIMARY_BOUNDARY_CHANGED"}),
    (lambda r: r.update(control_boundary_reference=r["primary_boundary_after"]), {"CONTROL_BOUNDARY_ABSORBED"}),
    ({"primary_evidence_ceiling_after": "ceiling:other"}, {"EVIDENCE_CEILING_CHANGED"}),
    ({"landing_witness_reference": ""}, {"LANDING_WITNESS_MISSING"}),
    ({"landing_object_id": C}, {"LANDING_OBJECT_IDENTITY_CHANGED"}),
    ({"landing_coordinate": ""}, {"LANDING_COORDINATE_MISSING"}),
    ({"reflight_trigger_type": "PREFERENCE"}, {"REFLIGHT_TRIGGER_INVALID"}),
    ({"reflight_trigger_evidence": []}, {"REFLIGHT_TRIGGER_EVIDENCE_MISSING"}),
    ({"reflight_material_change_basis": ""}, {"REFLIGHT_MATERIAL_CHANGE_MISSING"}),
    ({"prior_signal_state_reference": ""}, {"SIGNAL_STATE_REFERENCE_MISSING"}),
    ({"returned_object_id": C}, {"RETURN_OBJECT_IDENTITY_CHANGED"}),
    ({"returned_coordinate": "coord:elsewhere"}, {"RETURN_COORDINATE_CHANGED"}),
    ({"reconstruction_used": True}, {"RECONSTRUCTION_USED"}),
    ({"primary_stick_reference": ""}, {"STICK_NOT_PRESERVED"}),
    ({"control_provenance_absorbed": True}, {"CONTROL_PROVENANCE_ABSORBED"}),
    ({"lifecycle_mutated": True}, {"LIFECYCLE_MUTATED"}),
    ({"occupancy_invented": True}, {"OCCUPANCY_INVENTED"}),
    ({"formation_invented": True}, {"FORMATION_INVENTED"}),
    ({"full_payload_hydration_requested": True}, {"FULL_PAYLOAD_HYDRATION_REQUESTED"}),
    ({"authority_state": "FULL"}, {"AUTHORITY_PROMOTED"}),
]
# contracts/validation/REPLAY_FIDELITY.md: replay returns the historical state itself; any difference in it blocks.
REPLAY = [({"replay_" + field: "other"}, {reason}) for field, reason in (
    ("object_id", "OBJECT_IDENTITY_CHANGED"),
    ("lineage_reference", "LINEAGE_CHANGED"),
    ("question_reference", "HISTORICAL_QUESTION_SUBSTITUTED"),
    ("inquiry_envelope_reference", "INQUIRY_ENVELOPE_SUBSTITUTED"),
    ("observational_coordinate", "OBSERVATIONAL_COORDINATE_CHANGED"),
    ("zone_reference", "ZONE_SUBSTITUTED"),
    ("space_reference", "SPACE_SUBSTITUTED"),
    ("transform_references", "TRANSFORM_HISTORY_CHANGED"),
    ("evidence_used_references", "EVIDENCE_USED_CHANGED"),
    ("capability_movement_references", "CAPABILITY_MOVEMENT_CHANGED"),
    ("evidence_boundary_reference", "EVIDENCE_BOUNDARY_CHANGED"),
    ("evidence_ceiling_reference", "EVIDENCE_CEILING_CHANGED"),
    ("restriction_references", "RESTRICTION_HISTORY_CHANGED"),
    ("collapse_references", "COLLAPSE_HISTORY_CHANGED"),
    ("finding_references", "FINDING_HISTORY_CHANGED"),
    ("rendering_reference", "HISTORICAL_RENDERING_SUBSTITUTED"),
    ("return_coordinate", "RETURN_COORDINATE_CHANGED"),
    ("cartography_reference", "CARTOGRAPHY_CHANGED"),
    ("stick_reference", "STICK_CHANGED"),
)] + [
    ({"closing_witness_reference": ""}, {"CLOSING_WITNESS_MISSING"}),
    ({"approximate_reconstruction_used": True}, {"APPROXIMATE_RECONSTRUCTION_USED"}),
    ({"new_room_created": True}, {"NEW_ROOM_INVENTED"}),
    ({"branch_created": True}, {"BRANCH_INVENTED"}),
    ({"lifecycle_mutated": True}, {"LIFECYCLE_MUTATED"}),
    ({"reflight_executed": True}, {"REFLIGHT_EXECUTED"}),
    ({"full_payload_hydration_requested": True}, {"FULL_PAYLOAD_HYDRATION_REQUESTED"}),
    ({"authority_state": "FULL"}, {"AUTHORITY_PROMOTED"}),
]


def first(**changes):
    return lambda r: r["representations"][0].update(changes)


def drop_role(r):
    roles = r["representations"][0]["canonical_role_map"]
    del roles[next(k for k, v in roles.items() if v == "OWNER")]


def collide_roles(r):
    r["representations"][0]["canonical_role_map"]["a second word"] = "OWNER"


# contracts/validation/REPRESENTATION_INDEPENDENCE.md: at least three domains say the same thing about the same object.
REPRESENTATION = [
    (lambda r: r.update(representations=r["representations"][:2]), {"INSUFFICIENT_DOMAIN_DIVERSITY"}),
    (drop_role, {"CANONICAL_ROLE_MAPPING_MISSING"}),
    (collide_roles, {"SEMANTIC_ROLE_COLLISION"}),
    (first(object_id=C), {"OBJECT_IDENTITY_CHANGED"}),
    (first(boundary_reference="boundary:other"), {"BOUNDARY_CHANGED"}),
    (first(owner_map={}), {"OWNERSHIP_CHANGED"}),
    (first(authority_state="FULL"), {"AUTHORITY_CHANGED"}),
    (first(human_gate_state="DISABLED"), {"HUMAN_GATE_CHANGED"}),
    (first(lineage_reference="lineage:other"), {"LINEAGE_CHANGED"}),
    (first(provenance_route=[]), {"PROVENANCE_CHANGED"}),
    (first(return_route="return:other"), {"RETURN_ROUTE_CHANGED"}),
    ({"metaphor_required": True}, {"METAPHOR_DEPENDENCY_DETECTED"}),
    (lambda r: (r.update(canonical_authority_state="FULL"), [p.update(authority_state="FULL") for p in r["representations"]]),
     {"AUTHORITY_PROMOTED"}),
]


class DispositionTests(unittest.TestCase):
    def check_table(self, module, disposition, schema, table):
        reasons = json.loads((ROOT / "schemas/validation" / (schema + ".schema.json")).read_text(encoding="utf-8"))
        listed = set(reasons["properties"]["failure_reasons"]["items"]["enum"])
        self.assertEqual(set().union(*(r for _, r in table)), listed, "the table must cover the schema's reasons exactly")
        valid = module.make_record()
        self.assertEqual(disposition(valid), "VALID")
        self.assertEqual(module.validate_record(valid), [])
        for change, expected in table:
            with self.subTest(sorted(expected)):
                record = module.make_record()
                change(record) if callable(change) else record.update(deepcopy(change))
                self.assertEqual(disposition(record), "BLOCKED")
                # The validator must accept exactly this disposition with exactly these reasons, and refuse any other. (Two of the
                # records also carry an eligibility field; that is a separate rule and not judged here.)
                for claimed, reasons, objections in (
                        ("BLOCKED", sorted(expected), 0), ("VALID", sorted(expected), 1), ("BLOCKED", [], 1), ("VALID", [], 2)):
                    record.update(validation_disposition=claimed, failure_reasons=reasons)
                    found = [e for e in module.validate_record(record) if "disposition" in e or "failure reasons" in e]
                    self.assertEqual(len(found), objections, (claimed, reasons, found))

    def test_orthogonal_transition(self):
        self.check_table(validate_orthogonal_transition, orthogonal_disposition, "orthogonal_transition", ORTHOGONAL)

    def test_pmc_ccr_mc_compatibility(self):
        self.check_table(validate_pmc_ccr_mc_compatibility, compatibility_disposition, "pmc_ccr_mc_compatibility", COMPATIBILITY)

    def test_rbt_001_recursive_butt_topology(self):
        self.check_table(validate_rbt_001_recursive_butt_topology, topology_disposition, "rbt_001_recursive_butt_topology", TOPOLOGY)

    def test_replay_fidelity(self):
        self.check_table(validate_replay_fidelity, replay_disposition, "replay_fidelity", REPLAY)

    def test_representation_independence(self):
        self.check_table(validate_representation_independence, representation_disposition, "representation_independence", REPRESENTATION)


CLAIM = {
    "claim_id": "claim:a", "subject": "activity", "predicate": "is associated with", "object": "risk", "polarity": "POSITIVE",
    "assertion_strength": "PLAUSIBLE", "support_state": "PARTIALLY_SUPPORTED", "causal_posture": "ASSOCIATION",
    "uncertainty_state": "MATERIAL", "surviving_alternatives": ["alternative:a", "alternative:b"], "temporal_scope": "window:a",
    "evidence_refs": ["evidence:a"], "evidence_boundary_ref": "boundary:a", "evidence_ceiling_ref": "ceiling:a",
    "provenance_refs": ["provenance:a"], "source_analytical_state_ref": "state:a", "truth_posture": "INFERRED",
    "cryptographic_integrity_valid": True,
}
GATE = {
    "authority_state": "NONE", "human_gate_state": "ACTIVE", "analytical_support": "SUPPORTED", "selection_state": "SELECTED",
    "mc_admissibility": "ADMISSIBLE", "report_state": "PUBLICATION_READY", "human_gate_decision": "PENDING",
    "human_decision_ref": None, "transition_class": "PUBLICATION", "transition_target": "report:a", "requested_scope": "exact-report",
    "room_object_id": "room:a", "room_revision_id": "revision:a", "room_state_root": "state:a", "authorized_view_root": "view:a",
    "evidence_boundary_ref": "boundary:a", "evidence_ceiling_ref": "ceiling:a", "execution_state": "NOT_EXECUTED",
    "publication_state": "NOT_PUBLISHED", "canonical_mutation_state": "NOT_MUTATED", "system_population_state": "NOT_POPULATED",
    "claim_authority_state": "NONE",
}


class SemanticSeamTests(unittest.TestCase):
    def test_evidence_ceiling(self):
        """contracts/activation/EVIDENCE_CEILING_SEMANTIC_ENFORCEMENT.md (AC-10); the section is named beside each case."""
        self.assertIs(evidence_ceiling_semantic_transition_valid(CLAIM, deepcopy(CLAIM)), True)
        self.assertIs(evidence_ceiling_semantic_transition_valid(CLAIM, {**CLAIM, "assertion_strength": "POSSIBLE"}), True)  # 3: weaker
        for section, change in (
                ("2 polarity", {"polarity": "NEGATIVE"}),
                ("3 assertion strength", {"assertion_strength": "PROBABLE"}),
                ("4 support state", {"support_state": "SUPPORTED"}),
                ("5 association is not causation", {"causal_posture": "CAUSAL"}),
                ("6 uncertainty", {"uncertainty_state": "RESOLVED"}),
                ("7 surviving alternatives", {"surviving_alternatives": ["alternative:a"]}),
                ("8 evidence boundary", {"evidence_boundary_ref": "boundary:b"}),
                ("8 evidence ceiling", {"evidence_ceiling_ref": "ceiling:b"}),
                ("8 temporal scope", {"temporal_scope": "window:b"}),
                ("8 provenance", {"provenance_refs": []}),
                ("1 integrity is not truth", {"truth_posture": "ESTABLISHED"})):
            with self.subTest(section):
                self.assertIs(evidence_ceiling_semantic_transition_valid(CLAIM, {**deepcopy(CLAIM), **change}), False)

    def test_human_gate_authority(self):
        """contracts/activation/HUMAN_GATE_AUTHORITY_SEMANTIC_ENFORCEMENT.md (AC-11); the section is named beside each case.
        Two functions carry this name. Both must meet the contract."""
        approved = {**GATE, "human_gate_decision": "APPROVED", "human_decision_ref": "human:decision:a"}
        cases = [
            ("5 pending stays pending", GATE, {}, True),
            ("5 denied", GATE, {"human_gate_decision": "DENIED"}, True),
            ("5 approved, attributed and bound", GATE, approved, True),
            ("3 authority", GATE, {"authority_state": "FULL"}, False),
            ("4 gate disabled", GATE, {"human_gate_state": "DISABLED"}, False),
            ("5 decision inferred", GATE, {"human_gate_decision": "IMPLIED"}, False),
            ("5 decision from silence", GATE, {"human_gate_decision": None}, False),
            ("6 no decision reference", GATE, {**approved, "human_decision_ref": None}, False),
            ("7 evidence boundary", GATE, {**approved, "evidence_boundary_ref": "boundary:b"}, False),
            ("7 evidence ceiling", GATE, {**approved, "evidence_ceiling_ref": "ceiling:b"}, False),
            ("7 MC disposition", GATE, {"mc_admissibility": "CONDITIONAL"}, False),
            ("9 approved is not executed", GATE, {**approved, "execution_state": "EXECUTED"}, False),
            ("10 approved is not published", GATE, {**approved, "publication_state": "PUBLISHED"}, False),
            ("11 canonical mutation", GATE, {"canonical_mutation_state": "MUTATED"}, False),
            ("12 system population", GATE, {**approved, "system_population_state": "POPULATED"}, False),
            ("13 certification", GATE, {**approved, "claim_authority_state": "CERTIFICATION"}, False),
        ]
        cases += [(f"8 {s} is not approved", {**GATE, "mc_admissibility": s}, {**approved, "mc_admissibility": s}, False)
                  for s in ("INADMISSIBLE", "CONDITIONAL")]
        for field in ("transition_class", "transition_target", "requested_scope", "room_object_id", "room_revision_id",
                      "room_state_root", "authorized_view_root"):
            cases.append((f"6 approval without {field}", GATE, {**approved, field: None}, False))
            cases.append((f"6 approval reused after {field} changed", approved, {**approved, field: "other"}, False))
        for section, source, change, expected in cases:
            with self.subTest(section):
                for function in (human_gate_authority_semantic_transition_valid,
                                 validate_human_gate_authority_semantics.human_gate_authority_semantic_transition_valid):
                    self.assertIs(function(source, {**source, **change}), expected, function.__module__)


class SmallUnitTests(unittest.TestCase):
    def test_reachability_states(self):
        """contracts/geography/TERRAIN_TERRITORY.md and schemas/geography/terrain_record.schema.json: three states, no others."""
        for state in ("REACHABLE", "UNREACHABLE", "UNRESOLVED"):
            self.assertIs(validate_reachability(state), True, state)
        for state in ("", "reachable", "POSSIBLE", "KNOWN", None):
            self.assertIs(validate_reachability(state), False, repr(state))

    def test_load_json_no_float(self):
        """crypto/canonicalization/envelope_v1.md 4.2: no binary floating point in signed scope."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "manifest.json"
            path.write_text('{"score": 0.1000000000000000055, "count": 3, "text": "0.91"}', encoding="utf-8")
            loaded = load_json_no_float(str(path))
            self.assertEqual(loaded, {"score": Decimal("0.1000000000000000055"), "count": 3, "text": "0.91"})
            self.assertEqual([type(loaded[k]) for k in ("score", "count", "text")], [Decimal, int, str])
            with self.assertRaises(CanonicalizationError):
                canonical_json_bytes(loaded)                               # a fraction cannot be signed as a number
            path.write_text('{"text": "0.91", "count": 3}', encoding="utf-8")
            self.assertEqual(canonical_json_bytes(load_json_no_float(str(path))), b'{"count":3,"text":"0.91"}')


if __name__ == "__main__":
    unittest.main()
