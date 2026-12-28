#ifndef TAYF_GUEST_H
#define TAYF_GUEST_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define TAYF_MMIO_ADDR UINT64_C(0x10000000)
enum { TAYF_MARKER = 0x54 };

static inline bool tayf_marker(uint64_t address, bool write, size_t size, uint8_t first)
{
    return address == TAYF_MMIO_ADDR && write && size == 1 && first == TAYF_MARKER;
}

/* Little-endian AArch64:
 * movz x0, #0x1000, lsl #16; movz w1, #0x54; strb w1, [x0]; b .
 * Fixed bytes, not an external image; the last instruction is a fallback.
 */
static const uint8_t tayf_guest[] = {
    0x00, 0x00, 0xa2, 0xd2, 0x81, 0x0a, 0x80, 0x52,
    0x01, 0x00, 0x00, 0x39, 0x00, 0x00, 0x00, 0x14,
};
#endif
