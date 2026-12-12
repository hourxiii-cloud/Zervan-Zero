#!/usr/bin/env python3
"""Read-only receive enqueue symbol/BTF preflight; not K1 qualification."""
import json
import re
import subprocess
from pathlib import Path

out = Path("diagnostic")
out.mkdir(exist_ok=True)
symbols = ("udp_queue_rcv_skb", "__udp_enqueue_schedule_skb", "sock_queue_rcv_skb", "udp_unicast_rcv_skb", "__dev_queue_xmit")
raw = Path("/proc/kallsyms").read_text(errors="replace")
observed = {name: bool(re.search(r"(?m)^[0-9a-fA-F]+\s+\w\s+" + re.escape(name) + r"$", raw)) for name in symbols}
btf = Path("/sys/kernel/btf/vmlinux")
bpftool = subprocess.run(["bash", "-lc", "command -v bpftool || find /usr/lib/linux-tools -name bpftool -type f | head -1"], capture_output=True, text=True, check=True)
binary = bpftool.stdout.strip().splitlines()[0] if bpftool.stdout.strip() else ""
if not binary or not btf.is_file():
    raise SystemExit("MISSING_BPFTOOL_OR_BTF")
dump = subprocess.run([binary, "btf", "dump", "file", str(btf), "format", "raw"], capture_output=True, text=True, timeout=60)
if dump.returncode:
    raise SystemExit("BTF_DUMP_FAILED: " + dump.stderr[-300:])
types = {name: bool(re.search(r"(?m)^\[\d+\] (?:STRUCT|FUNC) '" + re.escape(name) + "'", dump.stdout)) for name in ("sk_buff", "sock", "udp_queue_rcv_skb", "__udp_enqueue_schedule_skb", "sock_queue_rcv_skb")}
data = {"classification": "READ_ONLY_ENQUEUE_FEASIBILITY_NOT_KERNEL_LINEAGE", "symbols": observed, "btf_types": types, "kernel_release": __import__("os").uname().release, "qualification": "NOT_QUALIFIED", "caveat": "Symbol presence is not proof of successful enqueue or skb/sequence continuity."}
(out / "k1-enqueue-symbol-preflight.json").write_text(json.dumps(data, indent=2) + "\n")
for name, found in observed.items():
    print(f"ENQUEUE_SYMBOL {name}: {'PRESENT' if found else 'NOT_SEEN'}", flush=True)
for name, found in types.items():
    print(f"BTF_TYPE {name}: {'PRESENT' if found else 'NOT_SEEN'}", flush=True)
ready = observed["udp_queue_rcv_skb"] and observed["__udp_enqueue_schedule_skb"] and types["sk_buff"] and types["sock"]
print(f"K1_ENQUEUE_PREFLIGHT: {'PASS' if ready else 'FAIL'}; K1: NOT QUALIFIED", flush=True)
if not ready:
    raise SystemExit(1)
