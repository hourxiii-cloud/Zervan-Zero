#include <bpf/libbpf.h>
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <unistd.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <string.h>
#define N 64
struct observation { uint32_t side, seq, magic, skb_len; uint64_t skb_addr; };
static unsigned tx[N], rx[N], tx_events, rx_events, bad;
static int on_sample(void *ctx, void *data, size_t size) {
    (void)ctx;
    if (size != sizeof(struct observation)) { bad++; return 0; }
    struct observation *e = data;
    if (e->seq >= N || e->magic != 0x31514b5a) { bad++; return 0; }
    if (e->side == 1) { tx[e->seq]++; tx_events++; }
    else if (e->side == 2) { rx[e->seq]++; rx_events++; }
    else bad++;
    return 0;
}
int main(int argc, char **argv) {
    if (argc != 2) return 2;
    int rc = 1, fd = -1;
    struct bpf_object *obj = NULL;
    struct bpf_link *a = NULL, *b = NULL;
    struct ring_buffer *rb = NULL;
    obj = bpf_object__open_file(argv[1], NULL);
    if (libbpf_get_error(obj)) { obj = NULL; goto done; }
    if (bpf_object__load(obj)) { fprintf(stderr, "K1_SEQUENCE_LOAD_FAIL\n"); goto done; }
    struct bpf_program *p = bpf_object__find_program_by_name(obj, "k1_tx");
    struct bpf_program *q = bpf_object__find_program_by_name(obj, "k1_rx");
    if (!p || !q) goto done;
    a = bpf_program__attach(p);
    if (libbpf_get_error(a)) { a = NULL; goto done; }
    b = bpf_program__attach(q);
    if (libbpf_get_error(b)) { b = NULL; goto done; }
    puts("K1_SEQUENCE_ATTACH: TX PASS RX PASS");
    struct bpf_map *m = bpf_object__find_map_by_name(obj, "observations");
    if (!m) goto done;
    rb = ring_buffer__new(bpf_map__fd(m), on_sample, NULL, NULL);
    if (!rb) goto done;
    fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (fd < 0) goto done;
    struct sockaddr_in addr = {.sin_family = AF_INET, .sin_port = 0};
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (bind(fd, (void *)&addr, sizeof(addr))) goto done;
    socklen_t len = sizeof(addr);
    if (getsockname(fd, (void *)&addr, &len)) goto done;
    for (uint32_t i = 0; i < N; i++) {
        unsigned char payload[8] = {'Z','K','Q','1', i >> 24, i >> 16, i >> 8, i};
        if (sendto(fd, payload, sizeof(payload), 0, (void *)&addr, sizeof(addr)) != 8) goto done;
        unsigned char buffer[32];
        if (recvfrom(fd, buffer, sizeof(buffer), 0, NULL, NULL) != 8 || memcmp(buffer, payload, 8)) goto done;
        if (ring_buffer__poll(rb, 5) < 0) goto done;
    }
    for (int i = 0; i < 20; i++) {
        if (ring_buffer__poll(rb, 100) < 0) goto done;
        if (tx_events >= N && rx_events >= N) break;
    }
    printf("K1_KERNEL_SEQUENCE_TX: %u RX: %u BAD: %u\n", tx_events, rx_events, bad);
    if (bad || tx_events != N || rx_events != N) goto done;
    for (int i = 0; i < N; i++) {
        if (tx[i] != 1 || rx[i] != 1) {
            fprintf(stderr, "K1_SEQUENCE_MISMATCH: seq=%d tx=%u rx=%u\n", i, tx[i], rx[i]);
            goto done;
        }
    }
    rc = 0;
done:
    if (fd >= 0) close(fd);
    ring_buffer__free(rb);
    bpf_link__destroy(b);
    bpf_link__destroy(a);
    bpf_object__close(obj);
    puts("K1_SEQUENCE_DETACH: COMPLETE");
    if (!rc) puts("K1_KERNEL_SEQUENCE_SMOKE: PASS; K1 FORMAL LINEAGE: NOT QUALIFIED");
    else puts("K1_KERNEL_SEQUENCE_SMOKE: FAIL");
    return rc;
}
