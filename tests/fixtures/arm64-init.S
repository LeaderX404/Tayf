/* Freestanding Linux AArch64 PID 1. No shared libraries or external tools. */
.global _start
.text
_start:
    mov x8, #172                   // getpid()
    svc #0
    cmp x0, #1
    b.ne fail
    mov x0, #1                     // stdout from /dev/console
    adr x1, marker
    mov x2, #marker_len
    mov x8, #64                    // write()
    svc #0
    cmp x0, #marker_len
    b.ne fail

    movz x0, #0xdead
    movk x0, #0xfee1, lsl #16      // LINUX_REBOOT_MAGIC1
    movz x1, #0x1969
    movk x1, #0x2812, lsl #16      // LINUX_REBOOT_MAGIC2
    movz x2, #0xfedc
    movk x2, #0x4321, lsl #16      // LINUX_REBOOT_CMD_POWER_OFF
    mov x3, #0
    mov x8, #142                   // reboot()
    svc #0
fail:
    mov x0, #1
    mov x8, #93                    // exit()
    svc #0
    b fail

marker:
    .ascii "TAYF_LINUX_OK\n"
.equ marker_len, . - marker
.section .note.GNU-stack,"",%progbits
