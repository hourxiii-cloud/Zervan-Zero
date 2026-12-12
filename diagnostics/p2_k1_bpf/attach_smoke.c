#include <bpf/libbpf.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <string.h>
static int count = 0;
static int on_sample(void *ctx, void *data, size_t size) {
    (void)ctx; (void)data; (void)size;
    count++;
    return 0;
}
int main(int argc, char **argv) {
    if (argc != 2) return 2;
    int rc = 1;
    struct bpf_object *obj = NULL;
    struct bpf_link *tx = NULL, *rx = NULL;
    struct ring_buffer *rb = NULL;
    int fd = -1;
    obj = bpf_object__open_file(argv[1], NULL);
    if (libbpf_get_error(obj)) { obj = NULL; goto cleanup; }
    if (bpf_object__load(obj)) { fprintf(stderr, "K1_BPF_LOAD: FAIL\n"); goto cleanup; }
    struct bpf_program *p_tx = bpf_object__find_program_by_name(obj, "k1_tx");
    struct bpf_program *p_rx = bpf_object__find_program_by_name(obj, "k1_rx");
    if (!p_tx || !p_rx) goto cleanup;
    tx = bpf_program__attach(p_tx);
    if (libbpf_get_error(tx)) { tx = NULL; goto cleanup; }
    rx = bpf_program__attach(p_rx);
    if (libbpf_get_error(rx)) { rx = NULL; goto cleanup; }
    puts("K1_BPF_ATTACH: TX PASS RX PASS"); fflush(stdout);
    struct bpf_map *map = bpf_object__find_map_by_name(obj, "observations");
    if (!map) goto cleanup;
    rb = ring_buffer__new(bpf_map__fd(map), on_sample, NULL, NULL);
    if (!rb) goto cleanup;
    fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (fd < 0) goto cleanup;
    struct sockaddr_in addr = {.sin_family = AF_INET, .sin_port = 0};
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (bind(fd, (void *)&addr, sizeof(addr))) goto cleanup;
    socklen_t len = sizeof(addr);
    if (getsockname(fd, (void *)&addr, &len)) goto cleanup;
    char payload[] = "K1-ATTACH-TEST";
    for (int i = 0; i < 64; i++) {
        if (sendto(fd, payload, sizeof(payload), 0, (void *)&addr, sizeof(addr)) < 0) goto cleanup;
        char buffer[128];
        if (recvfrom(fd, buffer, sizeof(buffer), 0, NULL, NULL) < 0) goto cleanup;
    }
    for (int i = 0; i < 20; i++) {
        if (ring_buffer__poll(rb, 100) < 0) goto cleanup;
        if (count >= 128) break;
    }
    printf("K1_BPF_RING_EVENTS: %d\n", count);
    if (count < 128) { fprintf(stderr, "K1_BPF_EVENTS_INSUFFICIENT\n"); goto cleanup; }
    rc = 0;
cleanup:
    if (fd >= 0) close(fd);
    ring_buffer__free(rb);
    bpf_link__destroy(rx);
    bpf_link__destroy(tx);
    bpf_object__close(obj);
    puts("K1_BPF_DETACH: CLEANUP COMPLETE");
    if (rc == 0) puts("K1_BPF_ATTACH_SMOKE: PASS; K1 PACKET IDENTITY: NOT QUALIFIED");
    return rc;
}
