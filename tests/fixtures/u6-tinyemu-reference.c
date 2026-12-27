/* Independent TinyEMU CPU harness, linked only for external comparison.
 * The upstream sources are not vendored or used by the Tayf engine. */
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "riscv_cpu.h"
#include "riscv_cpu_priv.h"

int main(void) {
    uint32_t n, len;
    if (fread(&n,4,1,stdin)!=1 || fread(&len,4,1,stdin)!=1 ||
        n<1 || n>10000 || len<2 || len>4096) return 2;
    PhysMemoryMap *m=phys_mem_map_init();
    if (!m || !cpu_register_ram(m,0,1<<20,0)) return 3;
    RISCVCPUState *c=riscv_cpu_init(m,64);
    if (!c) return 3;
    if (fread(c->reg,8,32,stdin)!=32 || c->reg[0]) return 2;
    uint8_t *ram=phys_mem_get_ram_ptr(m,0x1000,1);
    uint8_t *scratch=phys_mem_get_ram_ptr(m,0x4000,1);
    if (!ram || !scratch || fread(ram,1,len,stdin)!=len ||
        fread(scratch,1,128,stdin)!=128 || fgetc(stdin)!=EOF) return 2;
    riscv_cpu_interp(c,n);
    if (fwrite(&c->pc,8,1,stdout)!=1 ||
        fwrite(c->reg,8,32,stdout)!=32 ||
        fwrite(scratch,1,128,stdout)!=128) return 4;
    riscv_cpu_end(c);phys_mem_map_end(m);
    return 0;
}
