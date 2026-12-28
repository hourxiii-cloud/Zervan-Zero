"""Behaviour of RuntimeControlPlane.audit_pass and report_logic_freeze, which no other test or tool calls.

Both need an active contract, so verify_slim.py runs this class in the bound-history context (HISTORY_TESTS). Expected results:
candidate/v40/specifications/tranche2_control_state_specification.md (LOGIC_FREEZE is a primary stop class; a stopped contract is
terminal) and tranche4_reporting_production_boundary_specification.md (repeated non-progressing returns: LOGIC_FREEZE, Audit stop, Scar)."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from candidate.v40.runtime.control_plane import AuditInterrupted, RuntimeControlPlane, TerminalStateError

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "candidate/v40/contracts/wave1_reporting_production.operational_contract.json"


class ControlPlaneAuditUnits(unittest.TestCase):
    def active_plane(self, folder):
        contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
        plane = RuntimeControlPlane(contract, Path(folder), action_handlers={a: (lambda: None) for a in contract["route"]["permitted_actions"]})
        plane.activate()
        self.assertEqual(plane.state, "ACTIVE")
        return plane

    def refused_after_stop(self, call):
        """Refused as terminal, by the control plane itself: any other exception is a failure, not an error."""
        try:
            call()
        except Exception as e:
            self.assertIs(type(e), TerminalStateError, repr(e))
        else:
            self.fail("allowed on a stopped contract")

    def test_audit_pass_is_recorded_and_changes_nothing_else(self):
        with tempfile.TemporaryDirectory() as folder:
            plane = self.active_plane(folder)
            before = plane.snapshot()
            try:
                event = plane.audit_pass("reviewed", ["evidence:1", "evidence:2"])
            except Exception as e:
                self.fail(f"a valid audit was refused: {e!r}")
            self.assertEqual(
                {k: event[k] for k in ("sequence", "event_class", "audit_result", "from_state", "to_state", "reason", "evidence_refs",
                                       "authorization", "stop_class", "scar_required")},
                {"sequence": 2, "event_class": "AUDIT", "audit_result": "PASS", "from_state": "ACTIVE", "to_state": "ACTIVE",
                 "reason": "reviewed", "evidence_refs": ["evidence:1", "evidence:2"], "authorization": "NOT_APPLICABLE",
                 "stop_class": None, "scar_required": False})
            after = plane.snapshot()
            for key in ("authority_state", "human_gate_latched", "stop_class", "route_lock"):
                self.assertEqual(after[key], before[key], key)
            self.assertEqual(plane.state, "ACTIVE")

    def test_audit_pass_is_refused_after_a_stop(self):
        with tempfile.TemporaryDirectory() as folder:
            plane = self.active_plane(folder)
            with self.assertRaises(AuditInterrupted):
                plane.audit_interrupt("stop")
            self.refused_after_stop(lambda: plane.audit_pass("too late"))

    def test_logic_freeze_stops_the_contract_and_requires_a_scar(self):
        with tempfile.TemporaryDirectory() as folder:
            plane = self.active_plane(folder)
            with self.assertRaises(AuditInterrupted):
                plane.report_logic_freeze("three returns without progress")
            self.assertEqual((plane.state, plane.stop_class), ("STOPPED", "LOGIC_FREEZE"))
            last = json.loads(sorted(Path(folder).glob("*.json"))[-1].read_text(encoding="utf-8"))      # the written ledger
            self.assertEqual(
                {k: last[k] for k in ("sequence", "event_class", "from_state", "to_state", "stop_class", "audit_result", "scar_required", "scar_reason")},
                {"sequence": 2, "event_class": "STOP", "from_state": "ACTIVE", "to_state": "STOPPED", "stop_class": "LOGIC_FREEZE",
                 "audit_result": "FAIL", "scar_required": True, "scar_reason": "three returns without progress"})
            self.refused_after_stop(lambda: plane.report_logic_freeze("again"))
            self.refused_after_stop(lambda: plane.audit_pass("again"))


if __name__ == "__main__":
    unittest.main()
