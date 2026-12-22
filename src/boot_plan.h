#ifndef TAYF_BOOT_PLAN_H
#define TAYF_BOOT_PLAN_H
#include <stddef.h>
#include <stdint.h>

struct tayf_staged_boot {
    unsigned char *ram;
    size_t ram_bytes;
    uint64_t ram_base, pc, x[4], initrd_start, initrd_end;
};

int tayf_boot_plan(const char *image, const char *dtb, const char *initrd);
/* Call with a fresh output. On failure it is cleared; on success caller owns RAM. */
int tayf_boot_stage(const char *image, const char *dtb, const char *initrd,
                    struct tayf_staged_boot *out);
void tayf_boot_dispose(struct tayf_staged_boot *boot);
#endif
