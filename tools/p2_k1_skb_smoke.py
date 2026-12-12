#!/usr/bin/env python3
"""Bounded skb pointer correlation smoke. Not K1 packet lineage qualification."""
import json
import os
from pathlib import Path
import re
import socket
import time

TRACE = Path("/sys/kernel/tracing")
name = f"zervan_k1skb_{os.environ['GITHUB_RUN_ID']}_{os.getpid()}"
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
    (out / "k1-skb-trace.txt").write_text(trace)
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
    report = {
        "classification": "K1_SKB_POINTER_SMOKE_NOT_QUALIFIED",
        "datagrams": 64,
        "observations": {k: len(v) for k, v in pointers.items()},
        "unique_tx_pointers": len(tx_set),
        "unique_rx_pointers": len(rx_set),
        "pointer_intersection_count": len(overlap),
        "clock_selection": "UNCHANGED",
        "limitations": "Kprobe skb pointer is ephemeral, may be cloned/reused, and trace includes unrelated traffic. udp_queue_rcv_skb entry is not proven successful enqueue. Neither 100% packet lineage nor lossless capture is established.",
    }
    (out / "k1-skb-summary.json").write_text(json.dumps(report, indent=2) + "\n")
    print("POINTER_INTERSECTION:", len(overlap), flush=True)
    if not pointers["__dev_queue_xmit"] or not pointers["udp_queue_rcv_skb"]:
        raise RuntimeError("K1_TOOL_INVALID: zero parsed TX/RX skb observations; inspect raw trace")
    print("K1_SKB_SMOKE: COMPLETE; K1 QUALIFICATION: NOT QUALIFIED", flush=True)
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
