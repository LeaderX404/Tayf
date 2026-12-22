#define _POSIX_C_SOURCE 200809L
#include "boot_plan.h"

#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/stat.h>
#include <unistd.h>

#define RAM_BASE UINT64_C(0x40000000)
#define RAM_BYTES UINT64_C(0x10000000)
#define GRANULE UINT64_C(0x200000)

static uint64_t le(const unsigned char *p, unsigned n)
{
    uint64_t v = 0;
    while (n) v = (v << 8) | p[--n];
    return v;
}

static uint32_t be32(const unsigned char *p)
{
    return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 |
           (uint32_t)p[2] << 8 | p[3];
}

static int bad(const char *what)
{
    fprintf(stderr, "boot plan: %s\n", what);
    return 1;
}

static int read_header(const char *path, unsigned char *out, size_t header, uint64_t *size)
{
    int fd = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOCTTY);
    if (fd < 0) {
        perror(path);
        return 1;
    }
    int status = 1;
    struct stat st;
    if (fstat(fd, &st) != 0) {
        perror(path);
        goto done;
    }
    if (!S_ISREG(st.st_mode) || st.st_size <= 0 || (uint64_t)st.st_size < header) {
        fprintf(stderr, "%s: expected a nonempty regular file with a complete header\n", path);
        goto done;
    }
    *size = (uint64_t)st.st_size;
    while (header) {
        ssize_t n = read(fd, out, header);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) {
            fprintf(stderr, "%s: could not read complete header\n", path);
            goto done;
        }
        out += n;
        header -= (size_t)n;
    }
    status = 0;
done:
    close(fd);
    return status;
}

/* These are only FDT header/section bounds, not a parser for board bindings. */
static int fdt_header_ok(const unsigned char *h, uint64_t file_size)
{
    uint32_t total = be32(h + 4);
    uint32_t tree = be32(h + 8), strings = be32(h + 12), reserve = be32(h + 16);
    uint32_t version = be32(h + 20), compatible = be32(h + 24);
    uint32_t string_bytes = be32(h + 32), tree_bytes = be32(h + 36);
    return be32(h) == UINT32_C(0xd00dfeed) && total == file_size && total <= GRANULE &&
           version == 17 && compatible == 16 &&
           reserve >= 40 && reserve % 8 == 0 && tree % 4 == 0 && tree_bytes % 4 == 0 &&
           tree <= strings && strings <= total &&
           reserve <= tree && tree - reserve >= 16 &&
           tree_bytes >= 16 && tree_bytes <= strings - tree &&
           string_bytes <= total - strings;
}

/* Values are offsets into the capped fixed arena, so rounding cannot overflow. */
static uint64_t round_block(uint64_t offset)
{
    return (offset + GRANULE - 1) & ~(GRANULE - 1);
}

int tayf_boot_plan(const char *image, const char *dtb, const char *initrd)
{
    unsigned char ih[64], dh[40];
    uint64_t image_bytes, dtb_bytes, initrd_bytes = 0;
    if (read_header(image, ih, sizeof ih, &image_bytes) ||
        read_header(dtb, dh, sizeof dh, &dtb_bytes) ||
        (initrd && read_header(initrd, NULL, 0, &initrd_bytes))) return 1;

    if (le(ih + 56, 4) != UINT32_C(0x644d5241)) return bad("expected raw arm64 Linux Image");
    uint64_t offset = le(ih + 8, 8), effective = le(ih + 16, 8), flags = le(ih + 24, 8);
    if (effective < sizeof ih || (flags & ~UINT64_C(0xe)))
        return bad("unsupported Image size or flags (modern little-endian Image required)");
    if ((offset & 3) || offset >= RAM_BYTES)
        return bad("invalid Image text_offset for guest RAM");
    uint64_t kernel_span = image_bytes > effective ? image_bytes : effective;
    if (kernel_span > RAM_BYTES - offset)
        return bad("Image does not fit guest RAM");
    if (!fdt_header_ok(dh, dtb_bytes))
        return bad("invalid DTB v17 header or section ranges");
    uint64_t dtb_at = round_block(offset + kernel_span);
    if (dtb_at >= RAM_BYTES || dtb_bytes > RAM_BYTES - dtb_at)
        return bad("DTB does not fit guest RAM");
    uint64_t initrd_at = round_block(dtb_at + dtb_bytes);
    if (initrd && (initrd_at >= RAM_BYTES || initrd_bytes > RAM_BYTES - initrd_at))
        return bad("initrd does not fit guest RAM");
    printf("ram_base=0x%08" PRIx64 "\nram_bytes=%" PRIu64
           "\nimage_pc=0x%08" PRIx64 "\nimage_file_bytes=%" PRIu64
           "\nimage_reserved_bytes=%" PRIu64 "\nx0_dtb=0x%08" PRIx64
           "\ndtb_bytes=%" PRIu64 "\nx1=0\nx2=0\nx3=0\n",
           RAM_BASE, RAM_BYTES, RAM_BASE + offset, image_bytes, kernel_span,
           RAM_BASE + dtb_at, dtb_bytes);
    if (initrd) {
        printf("initrd_start=0x%08" PRIx64 "\ninitrd_end=0x%08" PRIx64 "\n",
               RAM_BASE + initrd_at, RAM_BASE + initrd_at + initrd_bytes);
    }
    return fflush(stdout) == 0 ? 0 : 1;
}
