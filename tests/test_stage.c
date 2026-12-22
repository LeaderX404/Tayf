#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "../src/boot_plan.h"

static int match_file(const char *path, const unsigned char *p, size_t room)
{
    FILE *f = fopen(path, "rb");
    if (!f) return 0;
    int equal = 1, ch;
    while ((ch = fgetc(f)) != EOF) {
        if (!room || *p != (unsigned char)ch) { equal = 0; break; }
        ++p;
        --room;
    }
    if (ferror(f)) equal = 0;
    fclose(f);
    return equal;
}

int main(int argc, char **argv)
{
    if (argc != 3 && argc != 4) return 2;
    struct tayf_staged_boot b;
    if (tayf_boot_stage(argv[1], argv[2], argc == 4 ? argv[3] : NULL, &b)) return 1;
    int ok = b.ram_bytes == 0x10000000 && b.ram_base == 0x40000000 &&
             b.pc == 0x40080000 && b.x[0] == 0x40400000 &&
             b.x[1] == 0 && b.x[2] == 0 && b.x[3] == 0 &&
             b.ram[0x7ffff] == 0 && b.ram[0x380000] == 0 &&
             b.ram[0x3fffff] == 0 && b.ram[0x400048] == 0 &&
             match_file(argv[1], b.ram + 0x80000, 68) &&
             match_file(argv[2], b.ram + 0x400000, 72);
    if (argc == 4)
        ok = ok && b.initrd_start == 0x40600000 && b.initrd_end == 0x40600004 &&
             match_file(argv[3], b.ram + 0x600000, 4) && b.ram[0x600004] == 0;
    else
        ok = ok && b.initrd_start == 0 && b.initrd_end == 0 && b.ram[0x600000] == 0;
    tayf_boot_dispose(&b);
    tayf_boot_dispose(&b);
    return !(ok && !b.ram);
}
