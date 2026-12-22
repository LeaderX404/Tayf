#include "uart.h"

int tayf_uart_access(struct tayf_uart *u, uint64_t addr, unsigned len, int write, uint8_t *value)
{
    if (len != 1 || addr < TAYF_UART_BASE || addr - TAYF_UART_BASE >= 8) return -1;
    unsigned r = (unsigned)(addr - TAYF_UART_BASE);
    uint8_t *reg = 0;
    if ((u->lcr & 0x80) && r < 2)
        reg = r == 0 ? &u->dll : &u->dlm;
    else {
        switch (r) {
        case 0:
            if (write) return 1;
            *value = 0; /* No RX data. */
            return 0;
        case 1: reg = &u->ier; break;
        case 2: if (!write) *value = 1; return 0; /* No interrupt pending. */
        case 3: reg = &u->lcr; break;
        case 4: reg = &u->mcr; break;
        case 5: if (!write) *value = 0x60; return 0; /* THR and TX empty. */
        case 6: if (!write) *value = 0xb0; return 0; /* CTS, DSR and DCD. */
        case 7: reg = &u->scr; break;
        }
    }
    if (write) *reg = *value;
    else *value = *reg;
    return 0;
}
