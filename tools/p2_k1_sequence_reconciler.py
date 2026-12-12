#!/usr/bin/env python3
"""Strict packet-ID reconciliation gate. Synthetic evidence tests ONLY, not live K1."""
import json
from collections import Counter
from pathlib import Path

def reconcile(expected, tx, rx):
    if len(set(expected)) != len(expected):
        return False, "duplicate expected IDs"
    expected_set = set(expected)
    for label, observations in (("TX", tx), ("RX", rx)):
        counts = Counter(observations)
        if any(count != 1 for count in counts.values()):
            return False, f"{label} duplicate packet identity"
        if set(observations) != expected_set:
            return False, f"{label} missing or unexplained packet identity"
        if len(observations) != len(expected):
            return False, f"{label} count mismatch"
    return True, "exactly one TX and RX for each expected packet identity"

def main():
    expected = list(range(64))
    cases = {
        "complete": (expected[:], expected[:], True),
        "missing_tx": (expected[:-1], expected[:], False),
        "missing_rx": (expected[:], expected[:-1], False),
        "duplicate_tx": (expected[:] + [4], expected[:], False),
        "duplicate_rx": (expected[:], expected[:] + [5], False),
        "unexplained_tx": (expected[:] + [99], expected[:], False),
        "unexplained_rx": (expected[:], expected[:] + [99], False),
        "swapped_tx_id": ([100] + expected[1:], expected[:], False),
        "swapped_rx_id": (expected[:], [100] + expected[1:], False),
        "reordered_tx": (list(reversed(expected)), expected[:], True),
        "reordered_rx": (expected[:], list(reversed(expected)), True),
    }
    report = {}
    for name, (tx, rx, should_pass) in cases.items():
        passed, reason = reconcile(expected, tx, rx)
        if passed != should_pass:
            raise RuntimeError(f"RECONCILER_DEFECT: {name} expected={should_pass} actual={passed} reason={reason}")
        report[name] = {"result": "ACCEPT" if passed else "REJECT", "reason": reason}
        print(f"CASE {name}: {'ACCEPT' if passed else 'REJECT'} EXPECTED {'ACCEPT' if should_pass else 'REJECT'} PASS", flush=True)
    output = Path("diagnostic")
    output.mkdir(exist_ok=True)
    (output / "k1-reconciler-cases.json").write_text(json.dumps({
        "classification": "SYNTHETIC_RECONCILER_TEST_ONLY_NOT_K1_QUALIFICATION",
        "cases": report,
        "limitations": "Input packet IDs are synthetic. No live kernel event contains verified payload sequence identity; no actual TX/RX packet lineage is established."
    }, indent=2) + "\n")
    print(f"RECONCILER_SELFTEST: PASS {len(cases)}/{len(cases)}; LIVE K1: NOT QUALIFIED", flush=True)

if __name__ == "__main__":
    main()
