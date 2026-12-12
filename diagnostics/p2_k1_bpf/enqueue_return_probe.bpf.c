// Experimental kernel-side sequence capture. Diagnostic only; not K1 qualification.
#include "vmlinux.h"
#include <bpf/bpf_helpers.h>
#include <bpf/bpf_tracing.h>
#include <bpf/bpf_core_read.h>
#include <bpf/bpf_endian.h>
char LICENSE[] SEC("license") = "GPL";
struct observation { __u32 side; __u32 seq; __u32 magic; __u32 skb_len; __u64 skb_addr; __s32 ret; __u64 timestamp_ns; };
struct pending { __u32 seq; __u64 skb_addr; };
struct { __uint(type, BPF_MAP_TYPE_HASH); __uint(max_entries, 1024); __type(key, __u64); __type(value, struct pending); } in_flight SEC(".maps");
struct { __uint(type, BPF_MAP_TYPE_RINGBUF); __uint(max_entries, 1 << 20); } observations SEC(".maps");
static __always_inline int capture(struct sk_buff *skb, __u32 side) {
    if (!skb) return 0;
    unsigned char *head = BPF_CORE_READ(skb, head);
    __u16 transport = BPF_CORE_READ(skb, transport_header);
    __u16 tail = BPF_CORE_READ(skb, tail);
    // Need at least 8 UDP bytes plus 8 application bytes inside linear skb head.
    if (!head || transport > tail || (__u32)tail - transport < 16) return 0;
    __u32 words[2] = {};
    if (bpf_probe_read_kernel(words, sizeof(words), head + transport + 8)) return 0;
    if (words[0] != 0x31514b5a) return 0; // "ZKQ1" little-endian host memory
    struct observation *e = bpf_ringbuf_reserve(&observations, sizeof(*e), 0);
    if (!e) return 0;
    e->timestamp_ns = bpf_ktime_get_ns();
    e->ret = 0;
    e->side = side;
    e->magic = words[0];
    e->seq = bpf_ntohl(words[1]);
    e->skb_len = BPF_CORE_READ(skb, len);
    e->skb_addr = (__u64)skb;
    bpf_ringbuf_submit(e, 0);
    return 0;
}
SEC("kprobe/__dev_queue_xmit")
int k1_tx(struct pt_regs *ctx) { return capture((struct sk_buff *)PT_REGS_PARM1(ctx), 1); }
SEC("kprobe/__udp_enqueue_schedule_skb")
int k1_enqueue(struct pt_regs *ctx) {
    struct sk_buff *skb = (struct sk_buff *)PT_REGS_PARM2(ctx);
    if (!skb) return 0;
    unsigned char *head = BPF_CORE_READ(skb, head);
    __u16 transport = BPF_CORE_READ(skb, transport_header);
    __u16 tail = BPF_CORE_READ(skb, tail);
    if (!head || transport > tail || (__u32)tail - transport < 16) return 0;
    __u32 words[2] = {};
    if (bpf_probe_read_kernel(words, sizeof(words), head + transport + 8)) return 0;
    if (words[0] != 0x31514b5a) return 0;
    __u64 tid = bpf_get_current_pid_tgid();
    struct pending p = { .seq = bpf_ntohl(words[1]), .skb_addr = (__u64)skb };
    bpf_map_update_elem(&in_flight, &tid, &p, BPF_ANY);
    return capture(skb, 3);
}
SEC("kretprobe/__udp_enqueue_schedule_skb")
int k1_enqueue_return(struct pt_regs *ctx) {
    __u64 tid = bpf_get_current_pid_tgid();
    struct pending *p = bpf_map_lookup_elem(&in_flight, &tid);
    if (!p) return 0;
    struct observation *e = bpf_ringbuf_reserve(&observations, sizeof(*e), 0);
    if (e) {
        e->timestamp_ns = bpf_ktime_get_ns();
        e->side = 4;
        e->seq = p->seq;
        e->magic = 0x31514b5a;
        e->skb_len = 0;
        e->skb_addr = p->skb_addr;
        e->ret = (__s32)PT_REGS_RC(ctx);
        bpf_ringbuf_submit(e, 0);
    }
    bpf_map_delete_elem(&in_flight, &tid);
    return 0;
}
SEC("kprobe/udp_queue_rcv_skb")
int k1_rx(struct pt_regs *ctx) { return capture((struct sk_buff *)PT_REGS_PARM2(ctx), 2); }
