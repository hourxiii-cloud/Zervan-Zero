"""Runs the units of relational_maneuver.py that test_relational_maneuver.py does not reach (Seat B, F7 review, 2026-12-27),
and the refusal rules of the two that it reaches but does not check.

Written by Seat C for Zero; not part of the original package. Each test calls the unit and checks what it does."""
import dataclasses
import unittest

from relational_maneuver import (
    AuditView, BoundaryEvent, Disposition, EarnedRelationship, EvidenceRef, QualifiedDelta, RelationalManeuverEngine,
    RelationalState, Return, Standing, TOCView,
)


def state():
    return RelationalState(state_id="s0", object_ref="object", field_ref="field-0", dimensions={"x": 1})


class AuditViewTests(unittest.TestCase):
    def test_observe_returns_the_same_object(self):
        value = {"x": [1]}
        self.assertIs(AuditView().observe(value), value)

    def test_attribute_binds_value_to_provenance(self):
        self.assertEqual(AuditView().attribute(3, "sensor-1"), {"value": 3, "provenance": "sensor-1"})

    def test_assess_copies_the_attribution_and_keeps_the_consequence(self):
        attributed = {"value": 3, "provenance": "sensor-1"}
        assessed = AuditView().assess(attributed, "hold")
        self.assertEqual(assessed, {"attributed": attributed, "consequence": "hold"})
        assessed["attributed"]["value"] = 4
        self.assertEqual(attributed["value"], 3)
        self.assertIsNone(AuditView().assess(attributed)["consequence"])

    def test_report_is_a_copy_of_the_assessment(self):
        assessment = {"consequence": "hold"}
        report = AuditView().report(assessment)
        self.assertEqual(report, assessment)
        report["consequence"] = "changed"
        self.assertEqual(assessment["consequence"], "hold")


class RecordTests(unittest.TestCase):
    def test_boundary_event_never_fills_in_what_was_not_observed(self):
        event = BoundaryEvent(crossing_ref="c1", crossing_time="t1")
        self.assertEqual(dataclasses.asdict(event), {
            "internal_event_ref": None, "crossing_ref": "c1", "external_consequence_ref": None,
            "internal_time": None, "crossing_time": "t1", "external_time": None})
        with self.assertRaises(dataclasses.FrozenInstanceError):
            event.crossing_ref = "c2"

    def test_disposition_is_the_closed_set_of_movements(self):
        self.assertEqual([d.value for d in Disposition], [
            "HOLD", "OBSERVE", "REPORT", "CONSOLIDATE", "RE-ENGAGE", "REPOSITION", "PRESSURE", "TRAVERSE", "RE-NEST", "CLOSE",
            "OTHER"])
        self.assertIs(Disposition("RE-ENGAGE"), Disposition.REENGAGE)
        with self.assertRaises(ValueError):
            Disposition("EXECUTE")

    def test_return_keeps_its_binding_and_shares_no_default(self):
        evidence = (EvidenceRef("e1", Standing.OBSERVED, "sensor-1"),)
        first = Return("r1", "g1", "o1", "field-0", {"x": 3}, evidence)
        second = Return("r2", "g1", "o1", "field-0", {})
        self.assertEqual((first.return_id, first.engagement_ref, first.opportunity_id, first.field_before, first.telemetry,
                          first.evidence), ("r1", "g1", "o1", "field-0", {"x": 3}, evidence))
        self.assertEqual((second.evidence, second.exposure), ((), {}))
        self.assertIsNot(first.exposure, second.exposure)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            first.telemetry = {}


class QualificationTests(unittest.TestCase):
    def test_delta_is_qualified_only_by_its_qualified_value(self):
        self.assertFalse(QualifiedDelta("d1", "x", expected=3, observed=3).is_qualified)
        self.assertTrue(QualifiedDelta("d1", "x", qualified=0).is_qualified)

    def test_only_a_qualified_relationship_permits_propagation(self):
        delta = QualifiedDelta("d1", "x", qualified=3)
        for standing in Standing:
            relationship = EarnedRelationship("e1", "x", "y", standing)
            self.assertEqual(relationship.permits(delta, state()), standing is Standing.QUALIFIED, standing)
            moved = RelationalManeuverEngine().transition(state(), delta, [relationship], {"y": 9})
            self.assertEqual("y" in moved.next_state.dimensions, standing is Standing.QUALIFIED, standing)

    def test_relationship_does_not_permit_another_source_dimension(self):
        relationship = EarnedRelationship("e1", "x", "y", Standing.QUALIFIED)
        self.assertFalse(relationship.permits(QualifiedDelta("d1", "z", qualified=3), state()))

    def test_relationship_predicate_decides_on_the_delta_and_state(self):
        relationship = EarnedRelationship("e1", "x", "y", Standing.QUALIFIED,
                                          predicate=lambda delta, now: delta.qualified > now.value("x"))
        self.assertTrue(relationship.permits(QualifiedDelta("d1", "x", qualified=3), state()))
        self.assertFalse(relationship.permits(QualifiedDelta("d2", "x", qualified=1), state()))


class StateTests(unittest.TestCase):
    def test_value_reads_a_dimension_and_never_invents_one(self):
        self.assertEqual(state().value("x"), 1)
        self.assertIsNone(state().value("y"))

    def test_toc_view_revises_to_the_next_state_only(self):
        view = TOCView("field-before", "s-before")
        moved = RelationalManeuverEngine().transition(state(), QualifiedDelta("d1", "x", qualified=3))
        revised = view.revise(moved)
        self.assertEqual((revised.field_ref, revised.current_state_id), ("field-0", moved.next_state.state_id))
        self.assertNotEqual(revised.current_state_id, "s0")
        self.assertEqual(view, TOCView("field-before", "s-before"))


if __name__ == "__main__":
    unittest.main()
