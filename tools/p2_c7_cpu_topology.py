#!/usr/bin/env python3
"""ZERVAN Chronos P2 C7 diagnostic: affinity and read-only RPS inventory.
Not a C7 qualification of the Chronos W1 two-process transport.
"""
import json
import os
import pathlib
import socket
import statistics
import time

out = pathlib.Path("diagnostic")
out.mkdir(exist_ok=True)
original = os.sched_getaffinity(0)
if not original:
    raise RuntimeError("empty CPU affinity")
cpu = min(original)
print("ORIGINAL_AFFINITY:", sorted(original), flush=True)
print("SELECTED_CPU:", cpu, flush=True)
rps = {}
for p in sorted(pathlib.Path("/sys/class/net").glob("*/queues/rx-*/rps_cpus")):
    rps[str(p)] = p.read_text().strip()
print("RPS_READ_ONLY:", json.dumps(rps, sort_keys=True), flush=True)
results = {}
try:
    os.sched_setaffinity(0, {cpu})
    actual = os.sched_getaffinity(0)
    if actual != {cpu}:
        raise RuntimeError(f"affinity mismatch {actual} != {cpu}")
    print("SINGLE_CPU_AFFINITY: PASS", flush=True)
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        receiver.bind(("127.0.0.1", 0))
        receiver.settimeout(2)
        latencies = []
        for i in range(256):
            data = i.to_bytes(4, "big") + b"zervan-c7-affinity"
            t0 = time.perf_counter_ns()
            sender.sendto(data, receiver.getsockname())
            got, _ = receiver.recvfrom(256)
            latencies.append(time.perf_counter_ns() - t0)
            if got != data:
                raise RuntimeError(f"packet {i} mismatch")
            if os.sched_getaffinity(0) != {cpu}:
                raise RuntimeError("affinity changed during test")
        print("PINNED_LOOPBACK: 256/256 PASS", flush=True)
        results = {"count": len(latencies), "median_rtt_ns": statistics.median(latencies)}
    finally:
        sender.close()
        receiver.close()
finally:
    os.sched_setaffinity(0, original)
    if os.sched_getaffinity(0) != original:
        raise RuntimeError("affinity restoration failed")
    print("AFFINITY_RESTORED: PASS", flush=True)

report = {
    "classification": "C7_CAPABILITY_DIAGNOSTIC_ONLY_NOT_QUALIFIED",
    "selected_cpu": cpu,
    "original_affinity": sorted(original),
    "rps_cpus_read_only": rps,
    "network_changes": "NONE",
    "trace_clock_changes": "NONE",
    "single_process_pinned_udp_loopback": results,
    "limitations": "Does not demonstrate two-process Chronos pinning, RPS disabled on selected real interface, or packet CPU lineage.",
}
(out / "c7-topology.json").write_text(json.dumps(report, indent=2) + "\n")
print("C7_DIAGNOSTIC: PASS; C7 QUALIFICATION: NOT QUALIFIED", flush=True)
