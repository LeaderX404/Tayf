/* PID 1 for an isolated Linux/QEMU backend gate. No host filesystem/network. */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/if_packet.h>
#include <net/if.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/utsname.h>
#include <unistd.h>
static const unsigned char local[6]={0x52,0x54,0,0x12,0x34,0x56}, peer[6]={2,0,0,0,0,2};
static void fail(const char *why) {
    dprintf(1,"TAYF_U6_FAIL %s errno=%d\n",why,errno);
    sync();reboot(RB_POWER_OFF);for(;;)pause();
}
static void block_test(void) {
    unsigned char b[512],w[512];
    int fd=-1;
    for(int i=0;i<50 && fd<0;i++){fd=open("/dev/vda",O_RDWR|O_CLOEXEC);if(fd<0)usleep(100000);}
    if(fd<0||pread(fd,b,512,0)!=512)fail("block read");
    for(int i=0;i<512;i++)if(b[i]!=(unsigned char)(i*73+31))fail("block initial");
    for(int i=0;i<512;i++)w[i]=(unsigned char)(i*17+93);
    if(pwrite(fd,w,512,512)!=512||fsync(fd)||pread(fd,b,512,512)!=512||memcmp(b,w,512))fail("block roundtrip");
    close(fd);
}
static void network_test(const char *nonce) {
    struct if_nameindex *list=NULL;unsigned index=0;char name[IFNAMSIZ]={0};
    for(int trial=0;trial<50 && !index;trial++){
        list=if_nameindex();if(list){for(struct if_nameindex *it=list;it->if_index;it++)if(strcmp(it->if_name,"lo")){index=it->if_index;snprintf(name,sizeof(name),"%s",it->if_name);break;}if_freenameindex(list);}
        if(!index)usleep(100000);
    }
    if(!index)fail("network interface");
    int fd=socket(AF_PACKET,SOCK_RAW|SOCK_CLOEXEC,htons(0x88b5));
    struct ifreq req;memset(&req,0,sizeof(req));snprintf(req.ifr_name,sizeof(req.ifr_name),"%s",name);
    if(fd<0||ioctl(fd,SIOCGIFFLAGS,&req))fail("network flags");
    req.ifr_flags|=IFF_UP;if(ioctl(fd,SIOCSIFFLAGS,&req))fail("network up");
    struct sockaddr_ll addr;memset(&addr,0,sizeof(addr));addr.sll_family=AF_PACKET;addr.sll_protocol=htons(0x88b5);addr.sll_ifindex=(int)index;addr.sll_halen=6;memcpy(addr.sll_addr,peer,6);
    if(bind(fd,(struct sockaddr*)&addr,sizeof(addr)))fail("network bind");
    unsigned char packet[60]={0},expected[60]={0};
    memcpy(packet,peer,6);memcpy(packet+6,local,6);packet[12]=0x88;packet[13]=0xb5;memcpy(packet+14,nonce,32);packet[46]=1;
    memcpy(expected,local,6);memcpy(expected+6,peer,6);expected[12]=0x88;expected[13]=0xb5;memcpy(expected+14,nonce,32);expected[46]=2;
    for(int trial=0;trial<30;trial++){
        if(sendto(fd,packet,sizeof(packet),0,(struct sockaddr*)&addr,sizeof(addr))!=(ssize_t)sizeof(packet))fail("network send");
        struct pollfd p={fd,POLLIN,0};
        if(poll(&p,1,300)>0){unsigned char b[1600];ssize_t got=recv(fd,b,sizeof(b),0);if(got==60&&!memcmp(b,expected,60)){close(fd);return;}}
    }
    fail("network peer");
}
int main(void) {
    if(getpid()!=1)fail("not pid1");
    struct utsname u;if(uname(&u)||strcmp(u.sysname,"Linux"))fail("uname");
    if(mkdir("/proc",0755)&&errno!=EEXIST)fail("proc dir");
    if(mount("proc","/proc","proc",0,NULL))fail("proc mount");
    if(mount("devtmpfs","/dev","devtmpfs",0,NULL)&&errno!=EBUSY)fail("devtmpfs mount");
    char b[4096]={0};int fd=open("/proc/cmdline",O_RDONLY);if(fd<0||read(fd,b,sizeof(b)-1)<=0)fail("cmdline");close(fd);
    char *n=strstr(b,"tayf_nonce=");if(!n)fail("nonce");n+=11;char nonce[33];
    for(int i=0;i<32;i++){if(!n[i]||!strchr("0123456789abcdef",n[i]))fail("nonce format");nonce[i]=n[i];}nonce[32]=0;
    block_test();network_test(nonce);
    dprintf(1,"TAYF_U6_OK %s %s block=pass net=pass\n",u.machine,nonce);
    sync();if(reboot(RB_POWER_OFF))fail("poweroff");for(;;)pause();
}
