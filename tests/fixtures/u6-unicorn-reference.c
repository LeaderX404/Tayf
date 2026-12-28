/* External ISA comparison only. No Unicorn linkage in the Tayf engine. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unicorn/unicorn.h>
#include <unicorn/arm64.h>
#include <unicorn/riscv.h>
#define CHECK(call) do { uc_err e=(call); if(e!=UC_ERR_OK){fprintf(stderr,"%s: %s\n",#call,uc_strerror(e));return 3;} }while(0)

int main(int argc,char **argv) {
    int arm=argc==2 && !strcmp(argv[1],"aarch64");
    if(argc!=2 || (!arm && strcmp(argv[1],"riscv64"))) return 2;
    uint32_t n,len;
    uint64_t regs[33],pc;
    int ids[33];
    unsigned char code[4096],scratch[128];
    int nr=arm?33:32;
    if(fread(&n,4,1,stdin)!=1 || fread(&len,4,1,stdin)!=1 || !n || n>10000 || !len || len>sizeof code ||
       fread(regs,8,nr,stdin)!=(size_t)nr || fread(code,1,len,stdin)!=len || fread(scratch,1,sizeof scratch,stdin)!=sizeof scratch || fgetc(stdin)!=EOF) return 2;
    uc_engine *uc;
    CHECK(uc_open(arm?UC_ARCH_ARM64:UC_ARCH_RISCV,arm?UC_MODE_ARM:UC_MODE_RISCV64,&uc));
    CHECK(uc_mem_map(uc,0x1000,0x5000,UC_PROT_ALL));
    CHECK(uc_mem_write(uc,0x1000,code,len));
    CHECK(uc_mem_write(uc,0x4000,scratch,sizeof scratch));
    if(arm){
        for(int i=0;i<29;i++)ids[i]=UC_ARM64_REG_X0+i;
        ids[29]=UC_ARM64_REG_X29;ids[30]=UC_ARM64_REG_X30;ids[31]=UC_ARM64_REG_SP;ids[32]=UC_ARM64_REG_NZCV;
    }else for(int i=0;i<32;i++)ids[i]=UC_RISCV_REG_X0+i;
    for(int i=0;i<nr;i++)CHECK(uc_reg_write(uc,ids[i],&regs[i]));
    CHECK(uc_emu_start(uc,0x1000,0,1000000,n));
    pc=0;CHECK(uc_reg_read(uc,arm?UC_ARM64_REG_PC:UC_RISCV_REG_PC,&pc));
    memset(regs,0,sizeof regs);
    for(int i=0;i<nr;i++)CHECK(uc_reg_read(uc,ids[i],&regs[i]));
    CHECK(uc_mem_read(uc,0x4000,scratch,sizeof scratch));
    if(fwrite(&pc,8,1,stdout)!=1 || fwrite(regs,8,nr,stdout)!=(size_t)nr || fwrite(scratch,1,sizeof scratch,stdout)!=sizeof scratch)return 4;
    CHECK(uc_close(uc));return 0;
}
