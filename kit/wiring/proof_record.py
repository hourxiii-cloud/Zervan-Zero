#!/usr/bin/env python3
"""AC-08: write the Historical Proof Record that the contract requires (contracts/integrity/HISTORICAL_FIDELITY_PROOF.md, section 2).

`tools/historical_fidelity.py` decides whether a history is proven and returns three fields. The contract requires a record of
26. `write` joins the evaluated input and its result into that record and checks it against the restored schema
(schemas/integrity/historical_fidelity_proof.schema.json). Without the schema no record is written.

Nothing is filled in. The caller must state the proof's own provenance route, the authority state and the Human Gate state;
an omitted one is an error, and a wrong one is refused by the schema. The schema wants each witness as text, while the
evaluator holds four facts per witness. Each text is therefore the witness itself as JSON, with all four facts, and
`witnesses` reads them back.

It creates no authority: PROVEN != approved. Nothing in Zero calls it yet."""
import dataclasses
import json

# record field -> field of HistoricalFidelityInput. The names are the same on both sides.
FROM_INPUT = (
    "object_id", "historical_room_revision_id", "historical_state_root", "historical_coordinate",
    "historical_question_reference", "historical_inquiry_envelope_reference", "historical_evidence_used_references",
    "historical_evidence_boundary_reference", "historical_evidence_ceiling_reference", "historical_provenance_route",
    "historical_lineage_edges", "historical_collapse_references", "historical_eliminated_alternatives",
    "historical_retained_alternatives", "historical_deferred_alternatives", "historical_finding_references",
    "historical_rendering_reference", "historical_cartography_reference", "historical_stick_reference")
FROM_RESULT = ("proof_id", "proof_disposition", "blocking_reasons")
# Inputs that the contract's record has no place for. Their effect stays visible as blocking reasons.
NOT_RECORDED = tuple(n.replace("historical_", "replay_", 1) for n in FROM_INPUT[4:]) + (
    "later_evidence_used_to_strengthen_history", "replay_reflight_evidence_mixed", "regenerated_rendering_claimed_historical")


class NotExpressible(ValueError):
    """The record cannot be stated in the form that the schema requires. Nothing was written."""


def _text(witness) -> str:
    return json.dumps(dataclasses.asdict(witness), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def witnesses(document: dict) -> list[dict]:
    """The witnesses of a written record, with all their facts."""
    return [json.loads(text) for text in document["proof_witnesses"]]


def write(evaluator, schema: dict, history, *, provenance_route, authority_state, human_gate_state) -> dict:
    """The proof record of `history`, evaluated by `evaluator` (the module tools.historical_fidelity)."""
    from jsonschema import Draft202012Validator
    known = {f.name for f in dataclasses.fields(history)}
    if known != {*FROM_INPUT, *NOT_RECORDED, "proof_witnesses"}:
        raise NotExpressible(f"input fields without a rule: {sorted(known ^ {*FROM_INPUT, *NOT_RECORDED, 'proof_witnesses'})}")
    result = evaluator.evaluate(history)
    document = {"schema_version": "1.0", "provenance_route": provenance_route, "authority_state": authority_state,
                "human_gate_state": human_gate_state, "proof_witnesses": [_text(w) for w in history.proof_witnesses]}
    document |= {name: getattr(history, name) for name in FROM_INPUT}
    document |= {name: getattr(result, name) for name in FROM_RESULT}
    document["historical_lineage_edges"] = [dataclasses.asdict(e) for e in history.historical_lineage_edges]
    document = {k: list(v) if isinstance(v, tuple) else v for k, v in document.items()}
    errors = sorted({"/".join(map(str, e.absolute_path)) or e.message for e in Draft202012Validator(schema).iter_errors(document)})
    if errors:
        raise NotExpressible("; ".join(errors))
    return document
