#!/usr/bin/env python3
"""Read-only BTF signature inspection before interpreting UDP enqueue return values.

Presence of a function or return type is not proof of successful socket enqueue.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

out = Path("diagnostic")
out.mkdir(exist_ok=True)
btf = Path("/sys/kernel/btf/vmlinux")
bpftool = shutil.which("bpftool")
if not bpftool:
    candidates = sorted(Path("/usr/lib/linux-tools").glob("*/bpftool"), reverse=True)
    bpftool = str(candidates[0]) if candidates else None
if not bpftool or not btf.is_file():
    raise SystemExit("BPFTOOL_OR_VMLINUX_BTF_MISSING")
result = subprocess.run([bpftool, "btf", "dump", "file", str(btf), "format", "raw"], capture_output=True, text=True, timeout=90)
if result.returncode:
    raise SystemExit("BTF_DUMP_FAILED: " + result.stderr[-500:])
records = result.stdout.splitlines()
types = {}
for line in records:
    m = re.match(r"^\[(\d+)\] (.+)$", line)
    if m:
        types[int(m.group(1))] = m.group(2)
targets = ("__udp_enqueue_schedule_skb", "udp_queue_rcv_skb", "sock_queue_rcv_skb")
report = {"classification": "READ_ONLY_ENQUEUE_RETURN_ABI_PREFLIGHT_NOT_K1", "qualification": "NOT_QUALIFIED", "functions": {}}
for name in targets:
    matches = [(idx, desc) for idx, desc in types.items() if re.match(r"FUNC '" + re.escape(name) + r"'(?:\s|$)", desc)]
    info = {"btf_function_present": bool(matches)}
    if matches:
        func_id, desc = matches[0]
        proto_match = re.search(r"type_id=(\d+)", desc)
        proto_id = int(proto_match.group(1)) if proto_match else None
        proto = types.get(proto_id, "")
        ret_match = re.search(r"ret_type_id=(\d+)", proto)
        ret_id = int(ret_match.group(1)) if ret_match else None
        info.update({"function_btf_id": func_id, "prototype_btf_id": proto_id, "prototype": proto, "return_type_id": ret_id, "return_type": types.get(ret_id, "")})
    report["functions"][name] = info
    print(f"ENQUEUE_RETURN_ABI {name}: {json.dumps(info, sort_keys=True)}", flush=True)
(out / "k1-enqueue-return-abi.json").write_text(json.dumps(report, indent=2) + "\n")
ready = report["functions"]["__udp_enqueue_schedule_skb"].get("prototype_btf_id") is not None and report["functions"]["udp_queue_rcv_skb"].get("prototype_btf_id") is not None
print(f"K1_ENQUEUE_RETURN_PREFLIGHT: {'PASS' if ready else 'FAIL'}; SUCCESSFUL SOCKET ENQUEUE: NOT PROVEN; K1: NOT QUALIFIED", flush=True)
if not ready:
    raise SystemExit(1)
