"""W1 impairment relay (TEST ONLY): sits between node A and node B on localhost and forwards each datagram after a
seeded, reproducible impairment: fixed delay per direction (asymmetry = the difference), uniform jitter, loss,
duplication (reordering follows from jitter). Queue bounded (MAX_QUEUE); overflow is counted and dropped.

Usage: relay.py <config.json>
Config: {"port", "ctl_port", "a_port", "b_port", "seed", "ab": {...}, "ba": {...}} with per-direction
{"delay_ns", "jitter_ns", "loss", "dup"}. Control (localhost JSON): set {"ab": {...}, "ba": {...}}, stats, stop."""
import heapq
import json
import random
import select
import socket
import sys
import time

MAX_QUEUE = 4096
MAX_DELAY_NS = 2_000_000_000


def main(cfg_path):
    cfg = json.load(open(cfg_path))
    rng = random.Random(cfg.get("seed", 1))
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", cfg["port"]))
    ctl = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    ctl.bind(("127.0.0.1", cfg["ctl_port"]))
    a, b = ("127.0.0.1", cfg["a_port"]), ("127.0.0.1", cfg["b_port"])
    imp = {"ab": dict(cfg.get("ab", {})), "ba": dict(cfg.get("ba", {}))}
    stats = {d: {"in": 0, "lost": 0, "dup": 0, "out": 0, "overflow": 0} for d in ("ab", "ba")}
    q, n = [], 0
    stop = False
    while not stop:
        now = time.monotonic_ns()
        while q and q[0][0] <= now:
            _, _, dst, data, d = heapq.heappop(q)
            sock.sendto(data, dst)
            stats[d]["out"] += 1
        timeout = max((q[0][0] - time.monotonic_ns()) / 1e9, 0) if q else 0.05
        rd, _, _ = select.select([sock, ctl], [], [], min(timeout, 0.05))
        for s_ in rd:
            data, addr = s_.recvfrom(4096)
            if s_ is ctl:
                m = json.loads(data)
                if m.get("cmd") == "set":
                    for d in ("ab", "ba"):
                        if d in m:
                            imp[d] = dict(m[d])
                    if "seed" in m:
                        rng.seed(m["seed"])
                    for d in ("ab", "ba"):
                        stats[d] = {"in": 0, "lost": 0, "dup": 0, "out": 0, "overflow": 0}
                elif m.get("cmd") == "stop":
                    stop = True
                ctl.sendto(json.dumps({"ok": True, "stats": stats, "imp": imp}).encode(), addr)
                continue
            if addr[1] == cfg["a_port"]:
                d, dst = "ab", b
            elif addr[1] == cfg["b_port"]:
                d, dst = "ba", a
            else:
                continue
            p = imp[d]
            stats[d]["in"] += 1
            if rng.random() < p.get("loss", 0.0):
                stats[d]["lost"] += 1
                continue
            copies = 2 if rng.random() < p.get("dup", 0.0) else 1
            stats[d]["dup"] += copies - 1
            for _ in range(copies):
                if len(q) >= MAX_QUEUE:
                    stats[d]["overflow"] += 1
                    continue
                delay = p.get("delay_ns", 0) + rng.uniform(-p.get("jitter_ns", 0), p.get("jitter_ns", 0))
                delay = min(max(delay, 0), MAX_DELAY_NS)
                n += 1
                heapq.heappush(q, (time.monotonic_ns() + int(delay), n, dst, data, d))


if __name__ == "__main__":
    main(sys.argv[1])
