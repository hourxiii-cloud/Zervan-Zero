"""T-GEN-03: compare this package's Genesis serialization with the frozen Rev-B model (read-only import).
T-GEN-04: transport stream behavior (rate/order/loss/duplication/restart) — requires a running Genesis transport.
Usage: genesis_check.py <frozen_skyfall_model.py or ''> <out.json>"""
import hashlib
import ast
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from zpqc import constants as C, genesis  # noqa: E402


def main(model_path, out):
    rep = {"T-GEN-03": {}, "T-GEN-04": {}}
    if model_path and os.path.isfile(model_path):
        src = open(model_path, "rb").read()
        # Read REV_B by parsing, not executing: the frozen file is never run.
        tree = ast.parse(src.decode("utf-8"))
        rb = None
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "REV_B" for t in node.targets):
                rb = ast.literal_eval(node.value)
        if rb is None:
            raise SystemExit("REV_B not found in frozen model")
        budget = genesis.per_transaction_budget()
        lay = [rb["transaction_layouts"][t] if "transaction_layouts" in rb else None for t in ("T1", "T2", "T3", "T4")]
        if lay[0] is None:  # model stores layouts under another key; find the dict holding T1..T4
            for v in rb.values():
                if isinstance(v, dict) and "T1" in v:
                    lay = [v[t] for t in ("T1", "T2", "T3", "T4")]
        checks = {
            "envelope_bytes": rb["envelope_bytes"] == C.ENVELOPE,
            "transaction_bytes": rb["transaction_bytes"] == C.TRANSACTION_BYTES,
            "slots_per_transaction_x4": rb["slots_per_transaction"] * 4 == C.SLOTS,
            "slot_bytes": rb["slot_bytes"] == C.SLOT_BYTES,
            "identity_per_slot": rb["identity_bytes_per_data_slot"] == 1,
            "payload_per_slot": rb["payload_bytes_per_data_slot"] == 3,
            "turnover_slot": rb["turnover_slot_global"] == C.TURNOVER_SLOT,
            "identity_bits": rb["identity_bits_per_revolution"] == C.IDENTITY * 8,
            "payload_bits": rb["payload_bits_per_revolution"] == C.PAYLOAD * 8,
            "turnover_bits": rb["turnover_bits_per_revolution"] == C.TURNOVER * 8,
            "movement_hz": rb["movement_hz"] == C.MOVEMENT_HZ,
            "revolution_hz": rb["revolution_hz"] == C.REVOLUTION_HZ,
            "per_transaction_layout": all(
                (l["identity_bits"], l["payload_bits"], l["turnover_bits"]) ==
                (b["identity_bits"], b["payload_bits"], b["turnover_bits"]) for l, b in zip(lay, budget)),
        }
        rep["T-GEN-03"] = {"result": "PASS" if all(checks.values()) else "FAIL", "checks": checks,
                           "frozen_model": os.path.basename(model_path),
                           "frozen_model_sha256": hashlib.sha256(src).hexdigest(),
                           "note": "Frozen REV_B constants read by parsing the frozen source (not executed); nothing was modified."}
    else:
        rep["T-GEN-03"] = {"result": "NOT RUN", "reason": "frozen model path not supplied"}
    rep["T-GEN-04"] = {"result": "NOT RUN",
                       "reason": "The frozen packages contain the Genesis model (geometry, timing, allocation) but no "
                                 "running envelope transport, so per-direction rate, ordering, loss, duplication and "
                                 "restart behavior cannot be measured here. O-1 remains open; all rates stay "
                                 "conditional; Profile I stays disabled.",
                       "simulation_note": "All protocol tests ran on a simulated link with one envelope per slot per "
                                          "direction at 48.1875 Hz, including injected loss, delay (reorder) and "
                                          "duplication. That is an assumption under test, not a measurement of Genesis."}
    json.dump(rep, open(out, "w"), indent=2)
    print(rep["T-GEN-03"]["result"], rep["T-GEN-04"]["result"])


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
