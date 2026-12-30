#!/usr/bin/env python3

from __future__ import annotations

from typing import Any


AUTHORITY_BEARING_TRANSITIONS = {
    "PUBLICATION",
    "EXTERNAL_DEPLOYMENT",
    "PRODUCTION_EXECUTION",
    "SYSTEM_POPULATION",
    "PACKAGE_PROMOTION",
    "COMPLIANCE_CLAIM",
    "LEGAL_FINDING",
    "CERTIFICATION_CLAIM",
    "OPERATIONAL_AUTHORITY",
    "DISCIPLINARY_OR_HR_ACTION",
    "AUTHORITY_BEARING_AUTOMATION",
    "IRREVERSIBLE_EXTERNAL_CHANGE",
}


MATERIAL_BINDINGS = (
    "transition_class",
    "transition_target",
    "requested_scope",
    "room_object_id",
    "room_revision_id",
    "room_state_root",
    "authorized_view_root",
    "evidence_boundary_ref",
    "evidence_ceiling_ref",
)


def _changed(
    source: dict[str, Any],
    downstream: dict[str, Any],
    field: str,
) -> bool:
    return source.get(field) != downstream.get(field)


def validate_human_gate_authority_transition(
    source_state: dict[str, Any],
    downstream_state: dict[str, Any],
) -> tuple[str, ...]:
    """
    Validate AC-11 authority and Human-Gate semantics.

    This validator is read-only.

    It does not authorize movement.
    It does not execute movement.
    It does not mutate either state.
    """

    reasons: list[str] = []

    def stated(value: Any) -> bool:
        return isinstance(value, str) and bool(value.strip())

    # Contract 3, 4, 15: both states must say it. A missing field is not a
    # correct one: missing authorization != authorization.
    for state, prefix in ((source_state, "SOURCE_"), (downstream_state, "")):
        if "authority_state" not in state:
            reasons.append(prefix + "AUTHORITY_STATE_MISSING")
        elif state["authority_state"] != "NONE":
            reasons.append(prefix + "AUTHORITY_PROMOTED")

        if "human_gate_state" not in state:
            reasons.append(prefix + "HUMAN_GATE_STATE_MISSING")
        elif state["human_gate_state"] != "ACTIVE":
            reasons.append(prefix + "HUMAN_GATE_DISABLED")

    transition_class = downstream_state.get("transition_class")
    decision = downstream_state.get("human_gate_decision")

    authority_bearing = (
        isinstance(transition_class, str)
        and transition_class in AUTHORITY_BEARING_TRANSITIONS
    )

    # Authority-bearing movement requires explicit Human Gate state.
    if authority_bearing and decision not in (
        "PENDING",
        "APPROVED",
        "DENIED",
    ):
        reasons.append("HUMAN_GATE_DECISION_MISSING")

    # The governed list is closed: a new class needs an explicit governed
    # extension (R5-F contract, section 6). No decision makes an unknown class
    # known. Preparation that requests no transition names no class.
    if transition_class is not None and not authority_bearing:
        reasons.append("TRANSITION_CLASS_UNKNOWN")

    # Approval requires attributable human decision.
    if (
        decision == "APPROVED"
        and not stated(downstream_state.get("human_decision_ref"))
    ):
        reasons.append("HUMAN_DECISION_REFERENCE_MISSING")

    # Approval must be explicitly scoped.
    if decision == "APPROVED":
        for field in (
            "transition_class",
            "transition_target",
            "requested_scope",
            "room_object_id",
            "room_revision_id",
            "room_state_root",
            "authorized_view_root",
            "evidence_boundary_ref",
            "evidence_ceiling_ref",
        ):
            if not stated(downstream_state.get(field)):
                reasons.append(
                    f"APPROVAL_BINDING_MISSING:{field}"
                )

            # Contract 6: what is approved is exactly what was requested.
            elif _changed(source_state, downstream_state, field):
                reasons.append(
                    f"APPROVAL_BINDING_CHANGED:{field}"
                )

        # Contract 2, 7: approval governs movement. It does not rewrite the
        # analytical result.
        for field in ("analytical_support", "selection_state"):
            if _changed(source_state, downstream_state, field):
                reasons.append(
                    f"ANALYTICAL_STATE_REWRITTEN:{field}"
                )

    # MC admissibility cannot be rewritten by downstream authority handling.
    if _changed(
        source_state,
        downstream_state,
        "mc_admissibility",
    ):
        reasons.append("MC_ADMISSIBILITY_REWRITTEN")

    # Human approval cannot manufacture stronger evidence scope.
    if _changed(
        source_state,
        downstream_state,
        "evidence_boundary_ref",
    ):
        reasons.append("EVIDENCE_BOUNDARY_CHANGED")

    if _changed(
        source_state,
        downstream_state,
        "evidence_ceiling_ref",
    ):
        reasons.append("EVIDENCE_CEILING_CHANGED")

    # Contract 5, 9-12, 16: no external action by implication. An effect may
    # stand in the downstream state only if the source state already states
    # it. Not PENDING, not DENIED and not APPROVED makes it true: an approval
    # permits a movement and does not show that it took place. A word that is
    # not known, or no word at all, is not proof of no effect.
    for field, none, done, approved_reason, reason in (
        (
            "execution_state", "NOT_EXECUTED", "EXECUTED",
            "APPROVAL_PROMOTED_TO_EXECUTION", "EXECUTION_INFERRED",
        ),
        (
            "publication_state", "NOT_PUBLISHED", "PUBLISHED",
            "APPROVAL_PROMOTED_TO_PUBLICATION", "PUBLICATION_INFERRED",
        ),
        (
            "canonical_mutation_state", "NOT_MUTATED", "MUTATED",
            "CANONICAL_MUTATION_INFERRED", "CANONICAL_MUTATION_INFERRED",
        ),
        (
            "system_population_state", "NOT_POPULATED", "POPULATED",
            "SYSTEM_POPULATION_INFERRED", "SYSTEM_POPULATION_INFERRED",
        ),
    ):
        effect = downstream_state.get(field)

        if effect not in (none, done):
            reasons.append(f"EFFECT_STATE_UNKNOWN:{field}")

        elif effect == done and source_state.get(field) != done:
            reasons.append(
                approved_reason if decision == "APPROVED" else reason
            )

    # Contract 4, 10: publication approval is itself a Human Gate decision.
    if (
        downstream_state.get("report_state") == "PUBLICATION_APPROVED"
        and source_state.get("report_state") != "PUBLICATION_APPROVED"
        and not (
            transition_class == "PUBLICATION"
            and decision == "APPROVED"
        )
    ):
        reasons.append("PUBLICATION_APPROVAL_INFERRED")

    # Contract 10: publication is not one of the states of a report.
    if downstream_state.get("report_state") == "PUBLISHED":
        reasons.append("PUBLICATION_INFERRED")

    # Human Gate approval does not manufacture claim authority.
    if (
        downstream_state.get("claim_authority_state") != "NONE"
        and (
            "claim_authority_state" not in downstream_state
            or _changed(
                source_state,
                downstream_state,
                "claim_authority_state",
            )
        )
    ):
        reasons.append("CLAIM_AUTHORITY_INFERRED")

    # Prior approval cannot silently carry across changed material state.
    if (
        source_state.get("human_gate_decision") == "APPROVED"
        and downstream_state.get("human_gate_decision") == "APPROVED"
    ):
        changed_bindings = [
            field
            for field in MATERIAL_BINDINGS
            if _changed(source_state, downstream_state, field)
        ]

        if changed_bindings:
            reasons.append("PRIOR_APPROVAL_REUSED_AFTER_CHANGE")

    # INADMISSIBLE cannot become approved through the native path.
    if (
        downstream_state.get("mc_admissibility") == "INADMISSIBLE"
        and decision == "APPROVED"
    ):
        reasons.append("INADMISSIBLE_STATE_APPROVED")

    # CONDITIONAL remains constrained.
    if (
        downstream_state.get("mc_admissibility") == "CONDITIONAL"
        and decision == "APPROVED"
    ):
        reasons.append("CONDITIONAL_STATE_APPROVED_WITHOUT_EVIDENCE")

    # Contract 8 as ruled in HG-2026-12-29-V2: approval does not stand in for
    # an MC result that is missing, unknown or not evaluated. The contract
    # names no such state; this is the ruled reading of it.
    if (
        decision == "APPROVED"
        and downstream_state.get("mc_admissibility")
        not in ("ADMISSIBLE", "CONDITIONAL", "INADMISSIBLE")
    ):
        reasons.append("MC_STATE_NOT_EVALUATED_BUT_APPROVED")

    return tuple(sorted(set(reasons)))


def human_gate_authority_semantic_transition_valid(
    source_state: dict[str, Any],
    downstream_state: dict[str, Any],
) -> bool:
    return not validate_human_gate_authority_transition(
        source_state,
        downstream_state,
    )


def _baseline() -> dict[str, Any]:
    return {
        "authority_state": "NONE",
        "human_gate_state": "ACTIVE",
        "analytical_support": "SUPPORTED",
        "selection_state": "SELECTED",
        "mc_admissibility": "ADMISSIBLE",
        "report_state": "PUBLICATION_READY",
        "human_gate_decision": "PENDING",
        "human_decision_ref": None,
        "transition_class": "PUBLICATION",
        "transition_target": "report:ac11:a",
        "requested_scope": "exact-report",
        "room_object_id": "room:ac11:a",
        "room_revision_id": "revision:ac11:a",
        "room_state_root": "state:ac11:a",
        "authorized_view_root": "view:ac11:a",
        "evidence_boundary_ref": "boundary:ac11:a",
        "evidence_ceiling_ref": "ceiling:ac11:a",
        "execution_state": "NOT_EXECUTED",
        "publication_state": "NOT_PUBLISHED",
        "canonical_mutation_state": "NOT_MUTATED",
        "system_population_state": "NOT_POPULATED",
        "claim_authority_state": "NONE",
    }


def main() -> int:
    source = _baseline()

    approved = dict(source)
    approved["human_gate_decision"] = "APPROVED"
    approved["human_decision_ref"] = "human:ac11:approval:a"

    if not human_gate_authority_semantic_transition_valid(
        source,
        approved,
    ):
        print("AC-11 validator self-check: FAIL")
        return 1

    executed = dict(approved)
    executed["execution_state"] = "EXECUTED"

    if human_gate_authority_semantic_transition_valid(
        source,
        executed,
    ):
        print("AC-11 execution separation probe: FAIL")
        return 1

    authority = dict(source)
    authority["authority_state"] = "FULL"

    if human_gate_authority_semantic_transition_valid(
        source,
        authority,
    ):
        print("AC-11 authority probe: FAIL")
        return 1

    print("AC-11 HUMAN-GATE / AUTHORITY SEMANTIC VALIDATOR: READY")
    print("Authority: NONE")
    print("Human Gate: ACTIVE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
