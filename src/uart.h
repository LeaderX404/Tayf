#ifndef TAYF_UART_H
#define TAYF_UART_H
#include <stdint.h>

#define TAYF_UART_BASE UINT64_C(0x09000000)
struct tayf_uart { uint8_t ier, lcr, mcr, scr, dll, dlm; };
/* return -1 for unsupported MMIO, 0 for completed, 1 for emitted byte */
int tayf_uart_access(struct tayf_uart *uart, uint64_t addr, unsigned len, int write, uint8_t *value);
#endif
