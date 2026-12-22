/* Workbench MS/TP process boundary. No application-layer protocol emulation.
 * Uses the exact pinned bacnet-stack Linux MS/TP/RS-485 implementation.
 * stdin/stdout: [kind:u8][length:u16 big-endian][body]. Logs go to stderr.
 * SEND(1): id:u32, destination:u8, NPDU. ACK(2): id:u32, accepted:u8.
 * RX(3): source:u8, destination:u8, NPDU. READY(0): version:u8, MTU:u16. STATS(4): nine u32 counters.
 * A malformed command terminates this isolated helper, never the HTTP process.
 */
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <pthread.h>
#include "bacnet/datalink/mstp.h"
#include "bacnet/bacdef.h"
#include "bacnet/npdu.h"
#include "bacnet/datalink/dlmstp.h"
#include "rs485.h"


/* Adapt the stack's receive-delivery hook, not its token/CRC state machines.
 * The stock dlmstp_receive API loses the link destination. A separate bounded
 * delivery queue preserves broadcast metadata and keeps pipe I/O OFF the
 * timing-sensitive native state thread. GNU ld --wrap redirects that hook.
 */
#define RX_SLOTS 128
struct rx_packet { uint16_t length; uint8_t data[503]; };
static struct rx_packet rx_queue[RX_SLOTS];
static unsigned rx_head=0,rx_tail=0,rx_count=0;
static uint32_t rx_delivered=0;
static pthread_mutex_t rx_mutex=PTHREAD_MUTEX_INITIALIZER;
uint16_t __wrap_MSTP_Put_Receive(struct mstp_port_struct_t *port)
{
    if(!port || port->DataLength<2 || port->DataLength>501) return 0;
    pthread_mutex_lock(&rx_mutex);
    if(rx_count==RX_SLOTS) { pthread_mutex_unlock(&rx_mutex);return 0; }
    struct rx_packet *p=&rx_queue[rx_tail];
    p->length=(uint16_t)(port->DataLength+2);
    p->data[0]=port->SourceAddress;p->data[1]=port->DestinationAddress;
    memcpy(p->data+2,port->InputBuffer,port->DataLength);
    rx_tail=(rx_tail+1)%RX_SLOTS;rx_count++;
    pthread_mutex_unlock(&rx_mutex);
    return port->DataLength;
}
static uint16_t take_receive(uint8_t *data)
{
    uint16_t length=0;
    pthread_mutex_lock(&rx_mutex);
    if(rx_count) {
        struct rx_packet *p=&rx_queue[rx_head];length=p->length;
        memcpy(data,p->data,length);rx_head=(rx_head+1)%RX_SLOTS;rx_count--;rx_delivered++;
    }
    pthread_mutex_unlock(&rx_mutex);
    return length;
}

static volatile sig_atomic_t stopping = 0;
static int output_fd = -1;
static void stop_signal(int value) { (void)value; stopping = 1; }
static void ignore_frame(uint8_t s,uint8_t d,uint8_t t,uint8_t *p,uint16_t n)
{ (void)s;(void)d;(void)t;(void)p;(void)n; }
static void put_u32(uint8_t *p,uint32_t x)
{ p[0]=(uint8_t)(x>>24);p[1]=(uint8_t)(x>>16);p[2]=(uint8_t)(x>>8);p[3]=(uint8_t)x; }
static int write_all(int fd,const uint8_t *p,size_t n)
{
    while(n && !stopping) {
        ssize_t count=write(fd,p,n);
        if(count<0 && errno==EINTR) continue;
        if(count<=0) return -1;
        p+=count;n-=(size_t)count;
    }
    return n ? -1 : 0;
}
static int message(uint8_t kind,const uint8_t *p,uint16_t n)
{
    uint8_t h[3]={kind,(uint8_t)(n>>8),(uint8_t)n};
    if(write_all(output_fd,h,3)<0 || (n && write_all(output_fd,p,n)<0)) return -1;
    return 0;
}
static long number(const char *s,long low,long high)
{
    char *end=NULL;errno=0;long n=strtol(s,&end,10);
    if(errno || !s[0] || *end || n<low || n>high) return -1;
    return n;
}
int main(int argc,char **argv)
{
    if(argc!=6) {
        fprintf(stderr,"usage: bacnet-mstp-bridge DEVICE MAC BAUD MAX_MASTER MAX_INFO_FRAMES\n");
        return 2;
    }
    long mac=number(argv[2],0,127),baud=number(argv[3],9600,115200);
    long max_master=number(argv[4],0,127),info=number(argv[5],1,255);
    if(mac<0 || max_master<mac || info<0 ||
       !(baud==9600||baud==19200||baud==38400||baud==57600||baud==76800||baud==115200)) return 2;
    int device_fd=open(argv[1],O_RDWR|O_NOCTTY|O_NONBLOCK|O_CLOEXEC);
    struct stat st;
    if(device_fd<0 || fstat(device_fd,&st)<0 || !S_ISCHR(st.st_mode) ||
       !isatty(device_fd) || flock(device_fd,LOCK_EX|LOCK_NB)<0) {
        fprintf(stderr,"MS/TP device unavailable, not a TTY, or already in use\n");
        if(device_fd>=0) close(device_fd);
        return 4;
    }
    int result=0;
    /* Keep upstream stdout diagnostics off the binary protocol stream. */
    output_fd=dup(STDOUT_FILENO);
    if(output_fd<0 || dup2(STDERR_FILENO,STDOUT_FILENO)<0) return 3;
    signal(SIGTERM,stop_signal);signal(SIGINT,stop_signal);signal(SIGPIPE,SIG_IGN);
    dlmstp_set_baud_rate((uint32_t)baud);
    dlmstp_set_mac_address((uint8_t)mac);
    dlmstp_set_max_master((uint8_t)max_master);
    dlmstp_set_max_info_frames((uint8_t)info);
    dlmstp_set_invalid_frame_rx_complete_callback(ignore_frame);
    if(!dlmstp_init(argv[1])) return 4;
    const uint8_t hello[3]={1,1,245}; /* IPC version 1, NPDU MTU 501 */
    if(message(0,hello,3)<0) stopping=1;
    if(fcntl(STDIN_FILENO,F_SETFL,fcntl(STDIN_FILENO,F_GETFL)|O_NONBLOCK)<0) stopping=1;
    uint8_t input[4096],packet[503],answer[64];
    size_t used=0;
    while(!stopping) {
        uint16_t received=take_receive(packet);
        if(received && message(3,packet,received)<0) break;
        struct pollfd fds[2]={{.fd=STDIN_FILENO,.events=POLLIN,.revents=0},
                              {.fd=device_fd,.events=0,.revents=0}};
        int r=poll(fds,2,received?0:1);
        struct pollfd fd=fds[0];
        if(fds[1].revents&(POLLERR|POLLHUP|POLLNVAL)) { result=5;break; }
        if(r<0 && errno==EINTR) continue;
        if(r<0 || (fd.revents&(POLLERR|POLLNVAL))) break;
        if(fd.revents&(POLLIN|POLLHUP)) {
            ssize_t n=read(STDIN_FILENO,input+used,sizeof(input)-used);
            if(n==0) break;
            if(n<0) { if(errno==EAGAIN||errno==EINTR) continue; break; }
            used+=(size_t)n;
            while(used>=3) {
                uint8_t kind=input[0];
                size_t size=((size_t)input[1]<<8)|input[2];
                if(size>501+5 || size+3>sizeof(input)) { result=65;stopping=1;break; }
                if(used<size+3) break;
                uint8_t *body=input+3;
                if(kind==1 && size>=7) {
                    BACNET_ADDRESS dst={0};BACNET_NPDU_DATA npdu={0};
                    uint8_t destination=body[4];
                    if(destination!=255) { dst.mac_len=1;dst.mac[0]=destination; }
                    if(body[5]!=1 || size-5>501) { result=65;stopping=1;break; }
                    npdu.data_expecting_reply=(body[6]&4)!=0;
                    int sent=dlmstp_send_pdu(&dst,&npdu,body+5,(unsigned)(size-5));
                    memcpy(answer,body,4);answer[4]=(sent==(int)(size-5))?1:0;
                    if(message(2,answer,5)<0) { result=65;stopping=1;break; }
                } else if(kind==4 && size==0) {
                    DLMSTP_STATISTICS s={0};dlmstp_fill_statistics(&s);
                    uint32_t values[9]={s.transmit_frame_counter,s.receive_valid_frame_counter,
                        s.receive_invalid_frame_counter,s.receive_valid_frame_not_for_us_counter,
                        s.transmit_pdu_counter,rx_delivered,s.lost_token_counter,
                        s.bad_crc_counter,s.poll_for_master_counter};
                    for(int i=0;i<9;i++) put_u32(answer+4*i,values[i]);
                    if(message(4,answer,36)<0) { result=65;stopping=1;break; }
                } else { result=65;stopping=1;break; }
                memmove(input,input+size+3,used-size-3);used-=size+3;
            }
        }
    }
    dlmstp_cleanup();
    RS485_Cleanup();
    close(output_fd);
    close(device_fd);
    return result;
}
