#!/usr/bin/env python3
"""ZERVAN K2 preliminary perturbation screen; NOT a K2 qualification."""
import json, os, socket, statistics, time
from pathlib import Path

TRACE = Path("/sys/kernel/tracing")
name = f"zervan_k2_{os.environ['GITHUB_RUN_ID']}_{os.getpid()}"
inst = TRACE / "instances" / name
ev = TRACE / "events" / "kprobes" / name
samples = {}
attached = False
created = False

def write(path, data):
    # Never truncate tracefs control files.
    fd = os.open(str(path), os.O_WRONLY)
    try:
        n = os.write(fd, data.encode())
        if n != len(data.encode()):
            raise OSError(f"short write {n}")
    finally:
        os.close(fd)

def run_block(enabled, count=512):
    write(inst / "events" / "kprobes" / name / "enable", "1\n" if enabled else "0\n")
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.bind(("127.0.0.1", 0))
    rx.settimeout(3)
    lat = []
    try:
        for i in range(count):
            payload = i.to_bytes(4, "big") + b"zervan-k2-screen"
            t0 = time.perf_counter_ns()
            tx.sendto(payload, rx.getsockname())
            actual, _ = rx.recvfrom(256)
            t1 = time.perf_counter_ns()
            if actual != payload:
                raise RuntimeError(f"payload mismatch {i}")
            lat.append(t1 - t0)
    finally:
        tx.close()
        rx.close()
    return lat

try:
    if not os.access(TRACE / "kprobe_events", os.W_OK):
        raise RuntimeError("tracefs kprobe_events not writable")
    print("TRACE_CLOCK_READ_ONLY:", (TRACE / "trace_clock").read_text().strip(), flush=True)
    inst.mkdir()
    created = True
    write(TRACE / "kprobe_events", f"p:kprobes/{name} __dev_queue_xmit\n")
    attached = True
    if not ev.is_dir():
        raise RuntimeError("probe not registered")
    print("ATTACH_VISIBLE: PASS", flush=True)
    order = [False, True, True, False, False, True]
    for idx, state in enumerate(order):
        vals = run_block(state)
        samples[f"block_{idx}_{'on' if state else 'off'}"] = {
            "count": len(vals),
            "median_ns": statistics.median(vals),
            "p95_ns": sorted(vals)[int(.95 * (len(vals) - 1))],
            "min_ns": min(vals),
            "max_ns": max(vals),
        }
        print(f"BLOCK {idx} {'ON' if state else 'OFF'} median_ns={statistics.median(vals)}", flush=True)
    off = [v["median_ns"] for k, v in samples.items() if k.endswith("off")]
    on = [v["median_ns"] for k, v in samples.items() if k.endswith("on")]
    result = {
        "classification": "SCREEN_ONLY_NOT_K2_QUALIFIED",
        "probe": "__dev_queue_xmit",
        "clock_selection": "UNCHANGED",
        "notes": "Userspace loopback RTT includes scheduling and network stack noise; not synchronous probe displacement.",
        "off_block_median_ns": statistics.median(off),
        "on_block_median_ns": statistics.median(on),
        "difference_ns": statistics.median(on) - statistics.median(off),
        "blocks": samples,
    }
    Path("diagnostic").mkdir(exist_ok=True)
    Path("diagnostic/k2-screen.json").write_text(json.dumps(result, indent=2) + "\n")
    print("K2_SCREEN_RESULT: COMPLETE; K2 QUALIFICATION: NOT QUALIFIED", flush=True)
finally:
    cleanup_errors = []
    if created:
        try:
            write(inst / "tracing_on", "0\n")
            print("CLEANUP_TRACING_OFF: PASS", flush=True)
        except Exception as exc:
            cleanup_errors.append(f"tracing off: {exc}")
    if attached and created:
        try:
            write(inst / "events" / "kprobes" / name / "enable", "0\n")
            print("CLEANUP_EVENT_DISABLED: PASS", flush=True)
        except Exception as exc:
            cleanup_errors.append(f"disable event: {exc}")
    if attached:
        try:
            write(TRACE / "kprobe_events", f"-:kprobes/{name}\n")
            print("CLEANUP_DETACH: PASS", flush=True)
        except Exception as exc:
            cleanup_errors.append(f"detach: {exc}")
    if created:
        try:
            inst.rmdir()
            print("CLEANUP_INSTANCE: PASS", flush=True)
        except Exception as exc:
            cleanup_errors.append(f"instance: {exc}")
    if ev.exists() or inst.exists():
        cleanup_errors.append("residual probe or instance")
    print("CLEANUP:", "PASS" if not cleanup_errors else repr(cleanup_errors), flush=True)
    if cleanup_errors:
        raise RuntimeError("cleanup failed: " + "; ".join(cleanup_errors))
