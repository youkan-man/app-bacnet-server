/* Workbench MS/TP process boundary. No application-layer protocol emulation.
 * Uses the exact pinned bacnet-stack Linux MS/TP/RS-485 implementation.
 * stdin/stdout: [kind:u8][length:u16 big-endian][body]. Logs go to stderr.
 * SEND(1): id:u32, destination:u8, NPDU. ACK(2): id:u32, accepted:u8.
 * RX(3): source:u8, NPDU. READY(0): empty. STATS(4): nine u32 counters.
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
#include "bacnet/bacdef.h"
#include "bacnet/npdu.h"
#include "bacnet/datalink/dlmstp.h"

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
       !(baud==9600||baud==19200||baud==38400||baud==57600||baud==115200)) return 2;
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
    if(message(0,NULL,0)<0) stopping=1;
    if(fcntl(STDIN_FILENO,F_SETFL,fcntl(STDIN_FILENO,F_GETFL)|O_NONBLOCK)<0) stopping=1;
    uint8_t input[4096],packet[MAX_PDU+1],answer[64];
    size_t used=0;
    while(!stopping) {
        BACNET_ADDRESS src={0};
        uint16_t received=dlmstp_receive(&src,packet+1,MAX_PDU,0);
        if(received) {
            if(src.mac_len!=1) continue;
            packet[0]=src.mac[0];
            if(message(3,packet,(uint16_t)(received+1))<0) break;
        }
        struct pollfd fd={.fd=STDIN_FILENO,.events=POLLIN,.revents=0};
        int r=poll(&fd,1,received?0:1);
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
                if(size>MAX_PDU+5 || size+3>sizeof(input)) { stopping=1;break; }
                if(used<size+3) break;
                uint8_t *body=input+3;
                if(kind==1 && size>=7) {
                    BACNET_ADDRESS dst={0};BACNET_NPDU_DATA npdu={0};
                    uint8_t destination=body[4];
                    if(destination!=255) { dst.mac_len=1;dst.mac[0]=destination; }
                    if(body[5]!=1 || size-5>MAX_PDU) { stopping=1;break; }
                    npdu.data_expecting_reply=(body[6]&4)!=0;
                    int sent=dlmstp_send_pdu(&dst,&npdu,body+5,(unsigned)(size-5));
                    memcpy(answer,body,4);answer[4]=(sent==(int)(size-5))?1:0;
                    if(message(2,answer,5)<0) { stopping=1;break; }
                } else if(kind==4 && size==0) {
                    DLMSTP_STATISTICS s={0};dlmstp_fill_statistics(&s);
                    uint32_t values[9]={s.transmit_frame_counter,s.receive_valid_frame_counter,
                        s.receive_invalid_frame_counter,s.receive_valid_frame_not_for_us_counter,
                        s.transmit_pdu_counter,s.receive_pdu_counter,s.lost_token_counter,
                        s.bad_crc_counter,s.poll_for_master_counter};
                    for(int i=0;i<9;i++) put_u32(answer+4*i,values[i]);
                    if(message(4,answer,36)<0) { stopping=1;break; }
                } else { stopping=1;break; }
                memmove(input,input+size+3,used-size-3);used-=size+3;
            }
        }
    }
    dlmstp_cleanup();
    close(output_fd);
    return 0;
}
