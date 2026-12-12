#!/usr/bin/env python3
"""C7 two-process UDP CPU-affinity evidence, diagnostic only (not W1 qualification)."""
import json
import multiprocessing as mp
import os
from pathlib import Path
import socket
import time

N = 512
OUT = Path("diagnostic")
OUT.mkdir(exist_ok=True)

def worker(label, cpu, port_queue, result_queue):
    os.sched_setaffinity(0, {cpu})
    if os.sched_getaffinity(0) != {cpu}:
        raise RuntimeError(f"{label}: pin mismatch")
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(10)
    try:
        if label == "rx":
            sock.bind(("127.0.0.1", 0))
            port_queue.put(sock.getsockname()[1])
            count = 0
            while count < N:
                payload, addr = sock.recvfrom(256)
                if payload != count.to_bytes(4, "big") + b"zervan-c7":
                    raise RuntimeError(f"rx payload mismatch {count}")
                sock.sendto(payload, addr)
                if os.sched_getaffinity(0) != {cpu}:
                    raise RuntimeError("rx affinity lost")
                count += 1
            result_queue.put({"role": label, "count": count, "affinity": sorted(os.sched_getaffinity(0)), "pid": os.getpid()})
        else:
            port = port_queue.get(timeout=10)
            sock.bind(("127.0.0.1", 0))
            for i in range(N):
                payload = i.to_bytes(4, "big") + b"zervan-c7"
                sock.sendto(payload, ("127.0.0.1", port))
                received, _ = sock.recvfrom(256)
                if received != payload:
                    raise RuntimeError(f"tx echo mismatch {i}")
                if os.sched_getaffinity(0) != {cpu}:
                    raise RuntimeError("tx affinity lost")
            result_queue.put({"role": label, "count": N, "affinity": sorted(os.sched_getaffinity(0)), "pid": os.getpid()})
    finally:
        sock.close()

def main():
    original = sorted(os.sched_getaffinity(0))
    if not original:
        raise RuntimeError("no available CPU")
    cpu = original[0]
    rps = {str(p): p.read_text().strip() for p in sorted(Path("/sys/class/net").glob("*/queues/rx-*/rps_cpus"))}
    port_queue, result_queue = mp.Queue(), mp.Queue()
    rx = mp.Process(target=worker, args=("rx", cpu, port_queue, result_queue))
    tx = mp.Process(target=worker, args=("tx", cpu, port_queue, result_queue))
    rx.start()
    tx.start()
    tx.join(timeout=25)
    rx.join(timeout=25)
    for proc in (tx, rx):
        if proc.is_alive():
            proc.terminate()
            proc.join(timeout=3)
            raise RuntimeError(f"worker timeout: {proc.name}")
        if proc.exitcode != 0:
            raise RuntimeError(f"worker failed: {proc.name} exit={proc.exitcode}")
    records = [result_queue.get(timeout=3) for _ in range(2)]
    if {x["role"] for x in records} != {"rx", "tx"} or any(x["count"] != N or x["affinity"] != [cpu] for x in records):
        raise RuntimeError(f"invalid records: {records}")
    if records[0]["pid"] == records[1]["pid"]:
        raise RuntimeError("not independent processes")
    report = {
        "classification": "TWO_PROCESS_C7_DIAGNOSTIC_PASS_NOT_FORMAL_C7",
        "cpu": cpu, "original_parent_affinity": original, "workers": records,
        "rps_masks_read_only": rps, "clock_changed": False, "rps_changed": False,
        "limitations": "Loopback echo in separate Python processes; does not prove W1 PQC timing path, IRQ affinity, kernel packet CPU lineage, or C7 formal qualification."
    }
    (OUT / "c7-two-process.json").write_text(json.dumps(report, indent=2) + "\n")
    print("WORKERS:", json.dumps(records), flush=True)
    print("RPS_READ_ONLY:", json.dumps(rps, sort_keys=True), flush=True)
    print("C7_TWO_PROCESS_DIAGNOSTIC: PASS 512/512; FORMAL C7: NOT QUALIFIED", flush=True)

if __name__ == "__main__":
    main()
