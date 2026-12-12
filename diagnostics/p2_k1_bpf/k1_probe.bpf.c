// Compile-only CO-RE kprobe scaffold. Does not attach, extract payload, or qualify K1.
#include "vmlinux.h"
#include <bpf/bpf_helpers.h>
#include <bpf/bpf_tracing.h>
#include <bpf/bpf_core_read.h>
char LICENSE[] SEC("license") = "GPL";
struct k1_observation {
    __u64 skb_addr;
    __u32 skb_len;
    __u32 data_len;
};
struct {
    __uint(type, BPF_MAP_TYPE_RINGBUF);
    __uint(max_entries, 1 << 20);
} observations SEC(".maps");
SEC("kprobe/__dev_queue_xmit")
int k1_tx(struct pt_regs *ctx) {
    struct sk_buff *skb = (struct sk_buff *)PT_REGS_PARM1(ctx);
    if (!skb) return 0;
    struct k1_observation *e = bpf_ringbuf_reserve(&observations, sizeof(*e), 0);
    if (!e) return 0;
    e->skb_addr = (__u64)skb;
    e->skb_len = BPF_CORE_READ(skb, len);
    e->data_len = BPF_CORE_READ(skb, data_len);
    bpf_ringbuf_submit(e, 0);
    return 0;
}
SEC("kprobe/udp_queue_rcv_skb")
int k1_rx(struct pt_regs *ctx) {
    struct sk_buff *skb = (struct sk_buff *)PT_REGS_PARM2(ctx);
    if (!skb) return 0;
    struct k1_observation *e = bpf_ringbuf_reserve(&observations, sizeof(*e), 0);
    if (!e) return 0;
    e->skb_addr = (__u64)skb;
    e->skb_len = BPF_CORE_READ(skb, len);
    e->data_len = BPF_CORE_READ(skb, data_len);
    bpf_ringbuf_submit(e, 0);
    return 0;
}
