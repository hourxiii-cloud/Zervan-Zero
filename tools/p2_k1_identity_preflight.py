#!/usr/bin/env python3
"""Read-only K1 packet identity feasibility preflight. Does not attach probes."""
import json
from pathlib import Path

out = Path("diagnostic")
out.mkdir(exist_ok=True)
kallsyms = Path("/proc/kallsyms")
btf = Path("/sys/kernel/btf/vmlinux")
symbols = [
    "__dev_queue_xmit", "udp_recvmsg", "udp_queue_rcv_skb",
    "udp_unicast_rcv_skb", "__udp_enqueue_schedule_skb",
    "sock_queue_rcv_skb", "udp_sendmsg", "ip_local_out",
]
seen = {x: [] for x in symbols}
if kallsyms.exists():
    with kallsyms.open() as f:
        for line in f:
            fields = line.split()
            if len(fields) >= 3 and fields[2] in seen:
                seen[fields[2]].append({"type": fields[1], "address_redacted": True})
trace = Path("/sys/kernel/tracing")
probe = trace / "kprobe_events"
tracefs = {
    "exists": trace.is_dir(),
    "kprobe_events_exists": probe.exists(),
    "kprobe_events_writable": probe.exists() and probe.stat().st_mode is not None,
    "btf_vmlinux_exists": btf.exists(),
    "btf_vmlinux_size_bytes": btf.stat().st_size if btf.exists() else None,
}
report = {
    "classification": "K1_IDENTITY_PREFLIGHT_ONLY_NOT_QUALIFIED",
    "symbols": seen,
    "trace": tracefs,
    "no_probes_attached": True,
    "no_clock_changes": True,
    "no_network_changes": True,
    "limitations": "Symbol availability is not proof of stable skb pointer correlation, packet uniqueness, successful socket enqueue, or lossless event capture.",
}
(out / "k1-identity-preflight.json").write_text(json.dumps(report, indent=2) + "\n")
for name in symbols:
    print(f"SYMBOL {name}: {'PRESENT' if seen[name] else 'NOT_SEEN'}", flush=True)
print("BTF_VMLINUX:", "PRESENT" if btf.exists() else "ABSENT", flush=True)
print("K1_PREFLIGHT: COMPLETE; K1 LINEAGE: NOT QUALIFIED", flush=True)
