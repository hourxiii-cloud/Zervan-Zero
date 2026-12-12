#include <bpf/libbpf.h>
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <unistd.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <string.h>
#include <signal.h>
#include <errno.h>
#define N 64
struct observation { uint32_t side, seq, magic, skb_len; uint64_t skb_addr; int32_t ret; uint64_t timestamp_ns; };
static unsigned tx[N], rx[N], enqueue[N], returns[N], tx_events, rx_events, enqueue_events, return_events, bad;
static int32_t retcodes[N];
static uint64_t ptrs[4][N], stamps[4][N];
static int on_sample(void *ctx, void *data, size_t size) {
    (void)ctx;
    if (size != sizeof(struct observation)) { bad++; return 0; }
    struct observation *e = data;
    if (e->seq >= N || e->magic != 0x31514b5a) { bad++; return 0; }
    if (e->side >= 1 && e->side <= 4) { ptrs[e->side-1][e->seq]=e->skb_addr; stamps[e->side-1][e->seq]=e->timestamp_ns; }
    if (e->side == 1) { tx[e->seq]++; tx_events++; }
    else if (e->side == 2) { rx[e->seq]++; rx_events++; }
    else if (e->side == 3) { enqueue[e->seq]++; enqueue_events++; }
    else if (e->side == 4) { returns[e->seq]++; return_events++; retcodes[e->seq]=e->ret; }
    else bad++;
    return 0;
}
static int receiver(int out) {
    int fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (fd < 0) return 1;
    struct timeval tv = {.tv_sec=8};
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    struct sockaddr_in addr = {.sin_family=AF_INET,.sin_port=0};
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (bind(fd, (void *)&addr, sizeof(addr))) return 2;
    socklen_t len=sizeof(addr);
    if (getsockname(fd, (void *)&addr, &len)) return 3;
    uint16_t port=addr.sin_port;
    if (write(out, &port, sizeof(port)) != sizeof(port)) return 4;
    for (uint32_t i=0; i<N; i++) {
        unsigned char payload[32];
        ssize_t n=recvfrom(fd,payload,sizeof(payload),0,NULL,NULL);
        if (n!=8 || memcmp(payload,"ZKQ1",4)) return 5;
        uint32_t seq=((uint32_t)payload[4]<<24)|((uint32_t)payload[5]<<16)|((uint32_t)payload[6]<<8)|payload[7];
        if (seq!=i) return 6;
    }
    close(fd);
    return 0;
}
static int sender(uint16_t port) {
    int fd=socket(AF_INET,SOCK_DGRAM,0);
    if(fd<0) return 1;
    struct sockaddr_in addr={.sin_family=AF_INET,.sin_port=port};
    addr.sin_addr.s_addr=htonl(INADDR_LOOPBACK);
    for(uint32_t i=0;i<N;i++) {
        unsigned char payload[8]={'Z','K','Q','1',i>>24,i>>16,i>>8,i};
        if(sendto(fd,payload,8,0,(void *)&addr,sizeof(addr))!=8) return 2;
        usleep(1000);
    }
    close(fd);
    return 0;
}
int main(int argc,char **argv) {
    if(argc!=2) return 2;
    int rc=1,pipefd[2]={-1,-1};
    pid_t receiver_pid=-1,sender_pid=-1;
    struct bpf_object *obj=NULL;
    struct bpf_link *a=NULL,*b=NULL,*e_link=NULL,*ret_link=NULL;
    struct ring_buffer *rb=NULL;
    obj=bpf_object__open_file(argv[1],NULL);
    if(libbpf_get_error(obj)){obj=NULL;goto done;}
    if(bpf_object__load(obj)) goto done;
    struct bpf_program *p=bpf_object__find_program_by_name(obj,"k1_tx");
    struct bpf_program *q=bpf_object__find_program_by_name(obj,"k1_rx");
    struct bpf_program *ep=bpf_object__find_program_by_name(obj,"k1_enqueue");
    struct bpf_program *rp=bpf_object__find_program_by_name(obj,"k1_enqueue_return");
    if(!p||!q||!ep||!rp) goto done;
    a=bpf_program__attach(p);
    if(libbpf_get_error(a)){a=NULL;goto done;}
    b=bpf_program__attach(q);
    if(libbpf_get_error(b)){b=NULL;goto done;}
    e_link=bpf_program__attach(ep);
    if(libbpf_get_error(e_link)){e_link=NULL;goto done;}
    ret_link=bpf_program__attach(rp);
    if(libbpf_get_error(ret_link)){ret_link=NULL;goto done;}
    struct bpf_map *m=bpf_object__find_map_by_name(obj,"observations");
    if(!m) goto done;
    rb=ring_buffer__new(bpf_map__fd(m),on_sample,NULL,NULL);
    if(!rb||pipe(pipefd)) goto done;
    receiver_pid=fork();
    if(receiver_pid<0) goto done;
    if(receiver_pid==0) {
        close(pipefd[0]);
        int child_rc=receiver(pipefd[1]);
        _exit(child_rc);
    }
    close(pipefd[1]);pipefd[1]=-1;
    uint16_t port=0;
    if(read(pipefd[0],&port,sizeof(port))!=sizeof(port)) goto done;
    sender_pid=fork();
    if(sender_pid<0) goto done;
    if(sender_pid==0) _exit(sender(port));
    printf("K1_TWO_PROCESS_PIDS: TX=%ld RX=%ld\n",(long)sender_pid,(long)receiver_pid);
    fflush(stdout);
    for(int i=0;i<100;i++) {
        if(ring_buffer__poll(rb,100)<0) goto done;
        if(tx_events>=N&&rx_events>=N&&enqueue_events>=N&&return_events>=N) break;
    }
    int txstatus=0,rxstatus=0;
    if(waitpid(sender_pid,&txstatus,0)!=sender_pid) goto done;
    sender_pid=-1;
    if(waitpid(receiver_pid,&rxstatus,0)!=receiver_pid) goto done;
    receiver_pid=-1;
    if(!WIFEXITED(txstatus)||WEXITSTATUS(txstatus)||!WIFEXITED(rxstatus)||WEXITSTATUS(rxstatus)) goto done;
    printf("K1_ENQUEUE_RETURN_TX: %u RX: %u ENTRY: %u RETURN: %u BAD: %u\n",tx_events,rx_events,enqueue_events,return_events,bad);
    if(bad||tx_events!=N||rx_events!=N||enqueue_events!=N||return_events!=N) goto done;
    for(int i=0;i<N;i++) if(tx[i]!=1||rx[i]!=1||enqueue[i]!=1||returns[i]!=1) {
        fprintf(stderr,"K1_TWO_PROCESS_MISMATCH: %d tx=%u rx=%u\n",i,tx[i],rx[i]);goto done;
    }
    for(int i=0;i<N;i++) {
        printf("K1_LINEAGE_SEQ: %d TX_SKB: %llx RX_SKB: %llx ENTRY_SKB: %llx RETURN_SKB: %llx RET: %d\\n",
            i,(unsigned long long)ptrs[0][i],(unsigned long long)ptrs[1][i],
            (unsigned long long)ptrs[2][i],(unsigned long long)ptrs[3][i],retcodes[i]);
        if(!ptrs[0][i]||!ptrs[1][i]||!ptrs[2][i]||!ptrs[3][i]) { fprintf(stderr,"K1_LINEAGE_MISSING_SKB: %d\\n",i);goto done; }
        if(ptrs[1][i]!=ptrs[2][i]||ptrs[2][i]!=ptrs[3][i]) { fprintf(stderr,"K1_LINEAGE_RX_ENQUEUE_POINTER_MISMATCH: %d\\n",i);goto done; }
        if(!stamps[0][i]||!stamps[1][i]||!stamps[2][i]||!stamps[3][i]||
            stamps[0][i]>stamps[1][i]||stamps[1][i]>stamps[2][i]||stamps[2][i]>stamps[3][i]) {
            fprintf(stderr,"K1_LINEAGE_EVENT_ORDER_FAIL: %d\\n",i);goto done;
        }
    }
    puts("K1_LINEAGE_RX_ENQUEUE_POINTER_AND_EVENT_ORDER: PASS");

    rc=0;
done:
    if(sender_pid>0){kill(sender_pid,SIGKILL);waitpid(sender_pid,NULL,0);}
    if(receiver_pid>0){kill(receiver_pid,SIGKILL);waitpid(receiver_pid,NULL,0);}
    if(pipefd[0]>=0) close(pipefd[0]);
    if(pipefd[1]>=0) close(pipefd[1]);
    ring_buffer__free(rb);
    bpf_link__destroy(ret_link);
    bpf_link__destroy(e_link);
    bpf_link__destroy(b);
    bpf_link__destroy(a);
    bpf_object__close(obj);
    puts("K1_TWO_PROCESS_DETACH: COMPLETE");
    puts(rc==0?"K1_SKB_LINEAGE_SMOKE: PASS; TX_TO_RX_POINTER_TRANSITION AND FORMAL K1: NOT QUALIFIED":"K1_SKB_LINEAGE_SMOKE: FAIL");
    return rc;
}
