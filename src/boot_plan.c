#define _GNU_SOURCE
#include "boot_plan.h"

#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <sys/mman.h>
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

struct input {
    const char *path;
    int fd;
    uint64_t bytes;
    struct stat snapshot;
};

struct layout {
    uint64_t image_at, kernel_span, dtb_at, initrd_at;
};

static int read_exact(const struct input *in, unsigned char *out, size_t count, off_t off)
{
    while (count) {
        size_t chunk = count > 65536 ? 65536 : count;
        ssize_t n = pread(in->fd, out, chunk, off);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) {
            fprintf(stderr, "%s: could not read complete image data\n", in->path);
            return 1;
        }
        out += n;
        off += n;
        count -= (size_t)n;
    }
    return 0;
}

static int open_input(struct input *in, unsigned char *header, size_t count)
{
    in->fd = open(in->path, O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOCTTY);
    if (in->fd < 0 || fstat(in->fd, &in->snapshot) != 0) {
        perror(in->path);
        return 1;
    }
    if (!S_ISREG(in->snapshot.st_mode) || in->snapshot.st_size <= 0 ||
        (uint64_t)in->snapshot.st_size < count) {
        fprintf(stderr, "%s: expected a nonempty regular file with a complete header\n", in->path);
        return 1;
    }
    in->bytes = (uint64_t)in->snapshot.st_size;
    return read_exact(in, header, count, 0);
}

static int unchanged(const struct input *in)
{
    struct stat now;
    if (fstat(in->fd, &now) != 0) {
        perror(in->path);
        return 0;
    }
    if (now.st_size != in->snapshot.st_size ||
        now.st_mtim.tv_sec != in->snapshot.st_mtim.tv_sec ||
        now.st_mtim.tv_nsec != in->snapshot.st_mtim.tv_nsec ||
        now.st_ctim.tv_sec != in->snapshot.st_ctim.tv_sec ||
        now.st_ctim.tv_nsec != in->snapshot.st_ctim.tv_nsec) {
        fprintf(stderr, "%s: input changed during staging\n", in->path);
        return 0;
    }
    return 1;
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

static int compute(const unsigned char *ih, const unsigned char *dh,
                   const struct input *in, struct layout *l)
{
    if (le(ih + 56, 4) != UINT32_C(0x644d5241)) return bad("expected raw arm64 Linux Image");
    uint64_t effective = le(ih + 16, 8), flags = le(ih + 24, 8);
    l->image_at = le(ih + 8, 8);
    if (effective < 64 || (flags & ~UINT64_C(0xe)))
        return bad("unsupported Image size or flags (modern little-endian Image required)");
    if ((l->image_at & 3) || l->image_at >= RAM_BYTES)
        return bad("invalid Image text_offset for guest RAM");
    l->kernel_span = in[0].bytes > effective ? in[0].bytes : effective;
    if (l->kernel_span > RAM_BYTES - l->image_at)
        return bad("Image does not fit guest RAM");
    if (!fdt_header_ok(dh, in[1].bytes))
        return bad("invalid DTB v17 header or section ranges");
    l->dtb_at = round_block(l->image_at + l->kernel_span);
    if (l->dtb_at >= RAM_BYTES || in[1].bytes > RAM_BYTES - l->dtb_at)
        return bad("DTB does not fit guest RAM");
    l->initrd_at = round_block(l->dtb_at + in[1].bytes);
    if (in[2].path && (l->initrd_at >= RAM_BYTES || in[2].bytes > RAM_BYTES - l->initrd_at))
        return bad("initrd does not fit guest RAM");
    return 0;
}

static int print_plan(const struct input *in, const struct layout *l)
{
    printf("ram_base=0x%08" PRIx64 "\nram_bytes=%" PRIu64
           "\nimage_pc=0x%08" PRIx64 "\nimage_file_bytes=%" PRIu64
           "\nimage_reserved_bytes=%" PRIu64 "\nx0_dtb=0x%08" PRIx64
           "\ndtb_bytes=%" PRIu64 "\nx1=0\nx2=0\nx3=0\n",
           RAM_BASE, RAM_BYTES, RAM_BASE + l->image_at, in[0].bytes,
           l->kernel_span, RAM_BASE + l->dtb_at, in[1].bytes);
    if (in[2].path) {
        printf("initrd_start=0x%08" PRIx64 "\ninitrd_end=0x%08" PRIx64 "\n",
               RAM_BASE + l->initrd_at, RAM_BASE + l->initrd_at + in[2].bytes);
    }
    return fflush(stdout) == 0 ? 0 : 1;
}

static int prepare(const char *image, const char *dtb, const char *initrd,
                   struct tayf_staged_boot *out)
{
    struct input in[3] = {
        {.path = image, .fd = -1}, {.path = dtb, .fd = -1}, {.path = initrd, .fd = -1},
    };
    struct layout l;
    unsigned char ih[64], dh[40];
    unsigned char *ram = NULL;
    int status = 1;
    if (open_input(&in[0], ih, sizeof ih) || open_input(&in[1], dh, sizeof dh) ||
        (initrd && open_input(&in[2], NULL, 0)) || compute(ih, dh, in, &l))
        goto done;

    if (!out) {
        status = print_plan(in, &l);
        goto done;
    }
    ram = mmap(NULL, (size_t)RAM_BYTES, PROT_READ | PROT_WRITE,
               MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (ram == MAP_FAILED) {
        ram = NULL;
        perror("guest RAM allocation");
        goto done;
    }
    if (read_exact(&in[0], ram + l.image_at, (size_t)in[0].bytes, 0) ||
        read_exact(&in[1], ram + l.dtb_at, (size_t)in[1].bytes, 0) ||
        (initrd && read_exact(&in[2], ram + l.initrd_at, (size_t)in[2].bytes, 0)))
        goto done;
    for (size_t i = 0; i < (initrd ? 3u : 2u); ++i)
        if (!unchanged(&in[i])) goto done;

    *out = (struct tayf_staged_boot) {
        .ram = ram, .ram_bytes = (size_t)RAM_BYTES, .ram_base = RAM_BASE,
        .pc = RAM_BASE + l.image_at, .x = {RAM_BASE + l.dtb_at, 0, 0, 0},
        .initrd_start = initrd ? RAM_BASE + l.initrd_at : 0,
        .initrd_end = initrd ? RAM_BASE + l.initrd_at + in[2].bytes : 0,
    };
    ram = NULL;
    status = 0;
done:
    if (ram) munmap(ram, (size_t)RAM_BYTES);
    for (size_t i = 0; i < 3; ++i)
        if (in[i].fd >= 0) close(in[i].fd);
    return status;
}

int tayf_boot_plan(const char *image, const char *dtb, const char *initrd)
{
    return prepare(image, dtb, initrd, NULL);
}

int tayf_boot_stage(const char *image, const char *dtb, const char *initrd,
                    struct tayf_staged_boot *out)
{
    *out = (struct tayf_staged_boot){0};
    return prepare(image, dtb, initrd, out);
}

void tayf_boot_dispose(struct tayf_staged_boot *boot)
{
    if (boot->ram) munmap(boot->ram, boot->ram_bytes);
    *boot = (struct tayf_staged_boot){0};
}
