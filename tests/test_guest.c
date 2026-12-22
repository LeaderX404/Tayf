#include <assert.h>
#include "../src/guest.h"

int main(void)
{
    assert(sizeof tayf_guest == 16);
    assert(tayf_marker(TAYF_MMIO_ADDR, true, 1, TAYF_MARKER));
    assert(!tayf_marker(TAYF_MMIO_ADDR + 1, true, 1, TAYF_MARKER));
    assert(!tayf_marker(TAYF_MMIO_ADDR, false, 1, TAYF_MARKER));
    assert(!tayf_marker(TAYF_MMIO_ADDR, true, 4, TAYF_MARKER));
    assert(!tayf_marker(TAYF_MMIO_ADDR, true, 1, 0));
    return 0;
}
