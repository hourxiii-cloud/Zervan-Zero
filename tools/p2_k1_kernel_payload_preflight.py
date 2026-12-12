#!/usr/bin/env python3
"""Read-only feasibility gate for live kernel UDP payload/sequence capture.

Does not attach BPF programs or qualify K1.
"""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

OUT = Path("diagnostic")
OUT.mkdir(exist_ok=True)
required_symbols = ("__dev_queue_xmit", "udp_queue_rcv_skb", "udp_sendmsg", "udp_recvmsg")
kallsyms = Path("/proc/kallsyms").read_text(errors="replace")
symbol_status = {s: bool(re.search(r"(?m)^[0-9a-fA-F]+\s+\w\s+" + re.escape(s) + r"$", kallsyms)) for s in required_symbols}
btf = Path("/sys/kernel/btf/vmlinux")
btf_present = btf.is_file() and btf.stat().st_size > 0
bpftool = shutil.which("bpftool")
if not bpftool:
    candidates = sorted(Path("/usr/lib/linux-tools").glob("*/bpftool"), reverse=True)
    bpftool = str(candidates[0]) if candidates else None
clang = shutil.which("clang")
details = {
    "classification": "READ_ONLY_KERNEL_PAYLOAD_FEASIBILITY_NOT_K1_QUALIFICATION",
    "symbols": symbol_status,
    "btf_vmlinux_present": btf_present,
    "btf_vmlinux_bytes": btf.stat().st_size if btf_present else 0,
    "bpftool_available": bool(bpftool),
    "clang_available": bool(clang),
    "root": os.geteuid() == 0,
    "kernel_release": os.uname().release,
    "qualification": "NOT_QUALIFIED",
    "limitations": "Read-only symbol/BTF/toolchain checks do not demonstrate payload extraction, packet identity, kernel lineage, or enqueue success."
}
if bpftool and btf_present:
    result = subprocess.run([bpftool, "btf", "dump", "file", str(btf), "format", "raw"], capture_output=True, text=True, timeout=45)
    details["btf_dump_exit"] = result.returncode
    if result.returncode == 0:
        data = result.stdout
        details["btf_struct_sk_buff"] = bool(re.search(r"STRUCT 'sk_buff'", data))
        details["btf_struct_sock"] = bool(re.search(r"STRUCT 'sock'", data))
    else:
        details["btf_dump_error"] = result.stderr[-1000:]
for key, value in symbol_status.items():
    print(f"SYMBOL {key}: {'PRESENT' if value else 'MISSING'}", flush=True)
for key in ("btf_vmlinux_present", "bpftool_available", "clang_available", "root"):
    print(f"{key.upper()}: {details[key]}", flush=True)
ready = all(symbol_status.values()) and btf_present and bool(bpftool) and bool(clang) and details.get("btf_dump_exit") == 0 and details.get("btf_struct_sk_buff", False)
details["feasibility_gate"] = "READY_FOR_KERNEL_PROTOTYPE" if ready else "BLOCKED_REQUIRES_TOOLCHAIN_OR_BTF_REVIEW"
(OUT / "k1-kernel-payload-preflight.json").write_text(json.dumps(details, indent=2) + "\n")
print(f"K1_KERNEL_PAYLOAD_PREFLIGHT: {details['feasibility_gate']}; K1: NOT QUALIFIED", flush=True)
if not ready:
    raise SystemExit(1)
