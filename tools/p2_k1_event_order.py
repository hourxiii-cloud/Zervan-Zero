#!/usr/bin/env python3
"""Bounded TX/RX event-order and pointer-pairing smoke. Not packet lineage qualification."""
import json
import os
from pathlib import Path
import re
import socket
import time

TRACE = Path("/sys/kernel/tracing")
name = f"zervan_k1order_{os.environ['GITHUB_RUN_ID']}_{os.getpid()}"
instance = TRACE / "instances" / name
events = [(name + "_tx", "__dev_queue_xmit", "$arg1"), (name + "_rx", "udp_queue_rcv_skb", "$arg2")]
registered = []
created = False
out = Path("diagnostic")
out.mkdir(exist_ok=True)

def write(path, value):
    fd = os.open(str(path), os.O_WRONLY)
    try:
        raw = value.encode()
        if os.write(fd, raw) != len(raw):
            raise OSError("short tracefs write")
    finally:
        os.close(fd)

try:
    instance.mkdir()
    created = True
    write(instance / "tracing_on", "0\n")
    write(instance / "trace", "0\n")
    for event, symbol, skb_arg in events:
        write(TRACE / "kprobe_events", f"p:kprobes/{event} {symbol} skb={skb_arg}\n")
        registered.append(event)
        if not (TRACE / "events" / "kprobes" / event).is_dir():
            raise RuntimeError(f"event not visible: {event}")
        write(instance / "events" / "kprobes" / event / "enable", "1\n")
        print(f"PROBE_VISIBLE: {symbol} {skb_arg} PASS", flush=True)
    write(instance / "tracing_on", "1\n")
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        rx.bind(("127.0.0.1", 0))
        rx.settimeout(2)
        for i in range(64):
            payload = i.to_bytes(4, "big") + b"zervan-skb-smoke"
            tx.sendto(payload, rx.getsockname())
            received, _ = rx.recvfrom(256)
            if received != payload:
                raise RuntimeError(f"UDP mismatch {i}")
    finally:
        tx.close()
        rx.close()
    write(instance / "tracing_on", "0\n")
    trace = (instance / "trace").read_text()
    (out / "k1-order-trace.txt").write_text(trace)
    event_lines = [line for line in trace.splitlines() if any(ev + ":" in line for ev, _, _ in events)]
    print("TRACE_BYTES:", len(trace.encode()), flush=True)
    print("TRACE_EVENT_LINES:", len(event_lines), flush=True)
    for line in event_lines[:8]:
        print("TRACE_SAMPLE:", line[:300], flush=True)
    pointers = {}
    parser_selftest = "example_tx: (__dev_queue_xmit+0x0/0x1) skb=0xffff1234"
    if not re.findall(r"\b" + "example_tx" + r":.*?skb=(0x[0-9a-fA-F]+)", parser_selftest):
        raise RuntimeError("K1_PARSER_SELFTEST_FAIL")
    print("PARSER_SELFTEST: PASS", flush=True)
    for event, symbol, skb_arg in events:
        values = re.findall(r"\b" + re.escape(event) + r":.*?skb=(0x[0-9a-fA-F]+)", trace)
        pointers[symbol] = values
        print(f"OBSERVED {symbol}: {len(values)}", flush=True)
    tx_set = set(pointers["__dev_queue_xmit"])
    rx_set = set(pointers["udp_queue_rcv_skb"])
    overlap = tx_set & rx_set
    sample = "  <...>-123 [003] ...2. 46.876545: example_tx: (__dev_queue_xmit+0x0/0x9a0) skb=0xffff1234"
    if not re.search(r"(?:\\d+\\.\\d+):\\s+example_tx:\\s+.*?skb=(0x[0-9a-fA-F]+)", sample):
        raise RuntimeError("K1_ORDER_PARSER_SELFTEST_FAIL")
    print("ORDER_PARSER_SELFTEST: PASS", flush=True)
    ordered = []
    for line in event_lines:
        match = re.search(r"(?:\d+\.\d+):\s+(" + re.escape(events[0][0]) + "|" + re.escape(events[1][0]) + r"):\s+.*?skb=(0x[0-9a-fA-F]+)", line)
        if not match:
            raise RuntimeError("K1_EVENT_PARSE_INVALID: event line without timestamp/pointer")
        role = "TX" if match.group(1) == events[0][0] else "RX"
        ordered.append((role, match.group(2)))
    pairs = []
    outstanding = None
    for role, ptr in ordered:
        if role == "TX":
            if outstanding is not None:
                raise RuntimeError("K1_ORDER_INVALID: duplicate TX before RX")
            outstanding = ptr
        else:
            if outstanding is None:
                raise RuntimeError("K1_ORDER_INVALID: RX without TX")
            pairs.append((outstanding, ptr))
            outstanding = None
    if outstanding is not None or len(pairs) != 64:
        raise RuntimeError(f"K1_ORDER_INVALID: incomplete pairs={len(pairs)}")
    pointer_matches = sum(a == b for a, b in pairs)
    print(f"ORDERED_PAIRS: {len(pairs)} POINTER_MATCHES: {pointer_matches}", flush=True)
    if pointer_matches != len(pairs):
        raise RuntimeError("K1_ORDER_INVALID: TX/RX pointer mismatch")
    report = {
        "ordered_pairs": len(pairs),
        "ordered_pointer_matches": pointer_matches,
        "classification": "K1_EVENT_ORDER_DIAGNOSTIC_NOT_PACKET_IDENTITY",
        "datagrams": 64,
        "observations": {k: len(v) for k, v in pointers.items()},
        "unique_tx_pointers": len(tx_set),
        "unique_rx_pointers": len(rx_set),
        "pointer_intersection_count": len(overlap),
        "clock_selection": "UNCHANGED",
        "limitations": "Ordered TX/RX pairs are a test-environment assumption, not packet identity. Kprobe skb pointer is ephemeral, may be cloned/reused, and trace includes unrelated traffic. udp_queue_rcv_skb entry is not proven successful enqueue. Neither 100% packet lineage nor lossless capture is established.",
    }
    (out / "k1-order-summary.json").write_text(json.dumps(report, indent=2) + "\n")
    print("POINTER_INTERSECTION:", len(overlap), flush=True)
    if not pointers["__dev_queue_xmit"] or not pointers["udp_queue_rcv_skb"]:
        raise RuntimeError("K1_TOOL_INVALID: zero parsed TX/RX skb observations; inspect raw trace")
    print("K1_EVENT_ORDER: PASS; K1 PACKET IDENTITY: NOT QUALIFIED", flush=True)
finally:
    errors = []
    if created:
        try:
            write(instance / "tracing_on", "0\n")
        except Exception as exc:
            errors.append(f"stop tracing: {exc}")
    for event in reversed(registered):
        try:
            write(instance / "events" / "kprobes" / event / "enable", "0\n")
        except Exception as exc:
            errors.append(f"disable {event}: {exc}")
    for event in reversed(registered):
        try:
            write(TRACE / "kprobe_events", f"-:kprobes/{event}\n")
        except Exception as exc:
            errors.append(f"detach {event}: {exc}")
    if created:
        try:
            instance.rmdir()
        except Exception as exc:
            errors.append(f"remove instance: {exc}")
    if instance.exists() or any((TRACE / "events" / "kprobes" / e).exists() for e in registered):
        errors.append("residual tracing state")
    print("CLEANUP:", "PASS" if not errors else repr(errors), flush=True)
    if errors:
        raise RuntimeError("; ".join(errors))
