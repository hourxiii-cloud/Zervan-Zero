"""Decision checks for Clean Room and Flash Override; no action is executed here."""
from datetime import datetime


class GateDenied(ValueError):
    pass


GATE_ACTIONS = {"CLEAN_ROOM_OPEN", "CLEAN_ROOM_INGEST", "CLEAN_ROOM_EXPORT", "FLASH_OVERRIDE"}


def evaluate_gate(decision, *, action, room_id, object_ids, purpose, now, consumed=()):
    """Validate an explicit, scoped human decision and return an audit disposition.

    This validates a supplied decision record; it cannot authenticate the actor,
    issue approval, enforce a host boundary, or execute the requested operation.
    """
    required = {"decision_id", "decision", "actor_id", "issued_at", "not_before",
                "expires_at", "action", "room_id", "object_ids", "purpose", "one_time"}
    if type(decision) is not dict or set(decision) != required:
        raise GateDenied("complete explicit Human Gate decision required")
    if action not in GATE_ACTIONS or decision["action"] != action:
        raise GateDenied("decision does not authorize this action")
    if decision["decision"] != "APPROVE":
        raise GateDenied("Human Gate has not approved this action")
    if not all(type(decision[k]) is str and decision[k].strip()
               for k in ("decision_id", "actor_id", "room_id", "purpose")):
        raise GateDenied("decision identity, human actor, Room and purpose required")
    if decision["room_id"] != room_id or decision["purpose"] != purpose:
        raise GateDenied("Room or purpose is outside the approved scope")
    if (type(decision["object_ids"]) is not list or not decision["object_ids"]
            or any(type(v) is not str or not v.strip() for v in decision["object_ids"])
            or len(set(decision["object_ids"])) != len(decision["object_ids"])):
        raise GateDenied("explicit object scope required")
    if (type(object_ids) not in (list, tuple, set) or
            any(type(v) is not str or not v.strip() for v in object_ids)):
        raise GateDenied("requested object scope must be explicit")
    if set(decision["object_ids"]) != set(object_ids):
        raise GateDenied("object scope mismatch")
    if type(decision["one_time"]) is not bool:
        raise GateDenied("one_time must be explicit")
    try:
        issued = datetime.fromisoformat(decision["issued_at"])
        start = datetime.fromisoformat(decision["not_before"])
        end = datetime.fromisoformat(decision["expires_at"])
        instant = datetime.fromisoformat(now)
    except (TypeError, ValueError) as exc:
        raise GateDenied("timezone-aware decision window and current time required") from exc
    if any(d.tzinfo is None or d.utcoffset() is None for d in (issued,start,end,instant)):
        raise GateDenied("timezone-aware decision window and current time required")
    if end <= start or start < issued or issued > instant or instant < start or instant >= end:
        raise GateDenied("approval is not currently valid")
    if decision["decision_id"] in set(consumed):
        raise GateDenied("decision already consumed or revoked")
    return {"disposition": "APPROVED_FOR_REQUESTED_SCOPE",
            "decision_id": decision["decision_id"], "actor_id": decision["actor_id"],
            "action": action, "room_id": room_id, "object_ids": sorted(object_ids),
            "purpose": purpose, "expires_at": decision["expires_at"],
            "consume_on_success": decision["one_time"],
            "execution": "NOT PERFORMED", "actor_authenticity": "NOT VERIFIED",
            "host_enforcement": "NOT ESTABLISHED"}
