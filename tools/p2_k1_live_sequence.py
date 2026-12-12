#!/usr/bin/env python3
"""Live UDP sequence identity smoke with strict reconciliation. Not kernel K1 qualification."""
import json
import multiprocessing as mp
import socket
import struct
from pathlib import Path

COUNT = 64
MAGIC = b"ZK1Q"
FMT = "!4sI"

def receiver(port_queue, result_queue):
    seen = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        sock.settimeout(5)
        port_queue.put(sock.getsockname()[1])
        for _ in range(COUNT):
            data, _ = sock.recvfrom(2048)
            if len(data) != struct.calcsize(FMT):
                raise RuntimeError("K1_RX_INVALID_SIZE")
            magic, sequence = struct.unpack(FMT, data)
            if magic != MAGIC:
                raise RuntimeError("K1_RX_INVALID_MAGIC")
            seen.append(sequence)
    result_queue.put(seen)

def reconcile(expected, tx, rx):
    for label, actual in (("TX", tx), ("RX", rx)):
        if len(actual) != len(expected) or len(set(actual)) != len(actual) or set(actual) != set(expected):
            raise RuntimeError(f"K1_{label}_SEQUENCE_INVALID: missing, duplicate or unexplained identity")

def main():
    ctx = mp.get_context("spawn")
    port_queue, result_queue = ctx.Queue(), ctx.Queue()
    process = ctx.Process(target=receiver, args=(port_queue, result_queue))
    process.start()
    try:
        port = port_queue.get(timeout=10)
        sent = []
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            for sequence in range(COUNT):
                sock.sendto(struct.pack(FMT, MAGIC, sequence), ("127.0.0.1", port))
                sent.append(sequence)
        received = result_queue.get(timeout=10)
        process.join(timeout=10)
        if process.exitcode != 0:
            raise RuntimeError(f"K1_RECEIVER_EXIT_INVALID: {process.exitcode}")
        reconcile(list(range(COUNT)), sent, received)
        print(f"LIVE_SEQUENCE_TX: {len(sent)} RX: {len(received)} EXACT_IDENTITY: PASS", flush=True)
        report = {
            "classification": "LIVE_USERSPACE_SEQUENCE_SMOKE_NOT_KERNEL_K1",
            "tx_sequences": sent,
            "rx_sequences": received,
            "tx_pid": __import__("os").getpid(),
            "rx_pid": process.pid,
            "qualification": "NOT_QUALIFIED",
            "limitations": "Sequences decoded at user-space socket boundary, not observed in __dev_queue_xmit or successful UDP socket enqueue. No kernel per-packet lineage."
        }
        out = Path("diagnostic")
        out.mkdir(exist_ok=True)
        (out / "k1-live-sequence.json").write_text(json.dumps(report, indent=2) + "\n")
    finally:
        if process.is_alive():
            process.terminate()
            process.join(timeout=5)
    print("K1_LIVE_USERSPACE_SMOKE: PASS; K1 KERNEL LINEAGE: NOT QUALIFIED", flush=True)

if __name__ == "__main__":
    main()
