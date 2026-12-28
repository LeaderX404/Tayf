#include <assert.h>
#include "../src/uart.h"

int main(void)
{
    struct tayf_uart u = {0};
    uint8_t b = 'T';
    assert(tayf_uart_access(&u, TAYF_UART_BASE, 1, 1, &b) == 1 && b == 'T');
    assert(tayf_uart_access(&u, TAYF_UART_BASE + 5, 1, 0, &b) == 0 && b == 0x60);
    assert(tayf_uart_access(&u, TAYF_UART_BASE + 2, 1, 0, &b) == 0 && b == 1);
    b = 0x80;
    assert(tayf_uart_access(&u, TAYF_UART_BASE + 3, 1, 1, &b) == 0);
    b = 0x55;
    assert(tayf_uart_access(&u, TAYF_UART_BASE, 1, 1, &b) == 0);
    b = 0;
    assert(tayf_uart_access(&u, TAYF_UART_BASE, 1, 0, &b) == 0 && b == 0x55);
    assert(tayf_uart_access(&u, TAYF_UART_BASE + 3, 1, 1, &b) == 0);
    assert(tayf_uart_access(&u, TAYF_UART_BASE, 1, 0, &b) == 0 && b == 0);
    assert(tayf_uart_access(&u, TAYF_UART_BASE, 4, 1, &b) == -1);
    assert(tayf_uart_access(&u, TAYF_UART_BASE + 8, 1, 1, &b) == -1);
    return 0;
}
