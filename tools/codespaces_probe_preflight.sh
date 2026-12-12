#!/usr/bin/env bash
# ZERVAN Codespaces kernel-probe preflight R1 — READ ONLY.
# No probes, mounts, trace-clock selection, network changes, or sudo privilege escalation.
set -uo pipefail
export LC_ALL=C
umask 077
OUT="${1:-codespaces-preflight-report.txt}"
if [[ "$OUT" == /sys/* || "$OUT" == /proc/* ]]; then echo "Refusing virtual-filesystem report destination" >&2; exit 3; fi
mkdir -p -- "$(dirname -- "$OUT")"
exec > >(tee "$OUT") 2>&1
echo 'ZERVAN CODESPACES PROBE PREFLIGHT R1 — READ ONLY'
date -u +'%FT%TZ'
echo "codespaces_name=${CODESPACE_NAME:-unset}"
echo "codespaces_flag=${CODESPACES:-unset}"
echo "github_repository=${GITHUB_REPOSITORY:-unset}"
echo "uname=$(uname -a)"
echo "identity=$(id)"
echo '=== CONTAINER / VIRTUALIZATION EVIDENCE ==='
for p in /proc/1/cgroup /proc/self/cgroup /proc/self/uid_map /proc/self/gid_map /proc/self/attr/current; do
  echo "FILE $p"
  if [[ -r "$p" ]]; then head -25 "$p"; else echo 'UNREADABLE'; fi
done
if command -v systemd-detect-virt >/dev/null 2>&1; then
  systemd-detect-virt --container || true
  systemd-detect-virt --vm || true
fi
echo '=== CLOCKSOURCE INVENTORY ONLY — NO CLOCK CHANGES ==='
for p in /sys/devices/system/clocksource/clocksource0/current_clocksource /sys/devices/system/clocksource/clocksource0/available_clocksource; do
  printf '%s: ' "$p"; if [[ -r "$p" ]]; then cat "$p"; else echo 'UNREADABLE'; fi
done
echo '=== TRACEFS AND ROOT EFFECTIVE CAPABILITY CHECKS ==='
python3 - <<'PY'
import os, re, json, pathlib
status = pathlib.Path('/proc/self/status').read_text()
cap = int(re.search(r'^CapEff:\s*([0-9a-fA-F]+)',status,re.M).group(1),16)
required = {'CAP_SYS_ADMIN':21,'CAP_PERFMON':38,'CAP_BPF':39}
cap_check = {k:bool(cap & (1<<bit)) for k,bit in required.items()}
mounts = pathlib.Path('/proc/self/mountinfo').read_text().splitlines()
tracing = '/sys/kernel/tracing'
mount = [line for line in mounts if (' '+tracing+' ') in line.split(' - ')[0] and line.split(' - ')[1].startswith('tracefs ')]
# Match exact mountpoint from mountinfo fields, avoiding substring false positives.
mount = [line for line in mounts if len(line.split(' - ')[0].split())>4 and line.split(' - ')[0].split()[4]==tracing and line.split(' - ')[1].split()[0]=='tracefs']
paths = {name:os.path.join(tracing,name) for name in ('kprobe_events','dynamic_events','trace_clock','available_filter_functions')}
checks = {name:{'exists':os.path.exists(p),'readable':os.access(p,os.R_OK,effective_ids=True),'writable':os.access(p,os.W_OK,effective_ids=True)} for name,p in paths.items()}
print('EUID:',os.geteuid(),'CapEff:',hex(cap))
print('CAPABILITY_BITS:',json.dumps(cap_check,sort_keys=True))
print('TRACEFS_EXACT_MOUNT:',json.dumps(mount))
print('PROBE_INTERFACE_ACCESS:',json.dumps(checks,sort_keys=True))
if checks['trace_clock']['readable']:
    try:
        print('TRACE_CLOCK_AVAILABLE_UNSELECTED:',pathlib.Path(paths['trace_clock']).read_text().strip())
    except OSError as e:
        print('TRACE_CLOCK_READ_ERROR:',repr(e))
else:
    print('TRACE_CLOCK: unreadable; no clock selected')
reasons=[]
if os.geteuid()!=0: reasons.append('EUID_NOT_ROOT')
for name,ok in cap_check.items():
    if not ok: reasons.append('MISSING_'+name)
if not mount: reasons.append('TRACEFS_NOT_MOUNTED_AT_EXPECTED_PATH')
for name in ('kprobe_events','dynamic_events'):
    if not checks[name]['writable']: reasons.append(name.upper()+'_NOT_WRITABLE')
if not checks['available_filter_functions']['readable']: reasons.append('FUNCTION_LIST_UNREADABLE')
print('PREFLIGHT_RESULT:', 'PREREQUISITES_PRESENT_NOT_ATTACH_QUALIFIED' if not reasons else 'INCONCLUSIVE_CODESPACES')
print('NAMED_REASONS:',json.dumps(reasons))
pathlib.Path('codespaces-preflight-status.json').write_text(json.dumps({'result':'PREREQUISITES_PRESENT_NOT_ATTACH_QUALIFIED' if not reasons else 'INCONCLUSIVE_CODESPACES','reasons':reasons,'kernel':os.uname().release,'capabilities':cap_check,'tracefs_mounted':bool(mount),'interfaces':checks},indent=2)+'\n')
PY
echo '=== K1 SYMBOL VISIBILITY (READ ONLY) ==='
if [[ -r /sys/kernel/tracing/available_filter_functions ]]; then
  grep -E '(^| )(__dev_queue_xmit|udp_sendmsg|udp_send_skb|__udp_enqueue_schedule_skb|udp_recvmsg|__skb_recv_udp|skb_clone|consume_skb|kfree_skb)([. ]|$)' /sys/kernel/tracing/available_filter_functions | head -80 || true
else
  echo 'K1 symbols not readable in this environment'
fi
echo '=== SAFE TERMINATION ==='
echo 'No probe attached; no tracefs writes; no clock selection; no network changes.'
echo 'A Codespaces PASS is machine-specific and never substitutes for per-job GitHub Actions K1/K2.'
