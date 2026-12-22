# Tayf Linux boot in a nested software lab

**Result:** Debian 13 ARM64 reached PID 1 in Tayf, printed one
`TAYF_LINUX_OK` line, requested power-off, and returned success from
`tayf boot`. The tiny KVM probe also passed. This was **not** native
ARM64 hardware acceptance.

The x86-64 host used QEMU 10.0.13 TCG solely to emulate an outer ARM64
machine with EL2. An outer Debian 6.12.117 kernel supplied a real
`/dev/kvm` interface inside that machine. Tayf ran in that Debian
instance and directly opened KVM to create the inner guest. Tayf itself
did not invoke or link QEMU. Neither networking nor disks were attached.
Do not infer native timings or relax the native acceptance gate from this
experiment.

[Raw serial log](arm64-nested-tcg.log) (interleaves the outer and inner Linux logs):
```text
TAYF_KVM_READY
NESTED_TEST_EXIT probe=0
TAYF_GUEST_OK
NESTED_TEST_EXIT smoke=0
… Machine model: tayf,arm64-v1 …
TAYF_LINUX_OK
… reboot: Power down
NESTED_TEST_EXIT boot=0
NESTED_SEQUENCE_PASS
```

## Reproduce

Use trusted input artifacts only. Dependencies for this *optional lab*:
GNU AArch64 cross compiler/binutils, Python 3.11+, and an AArch64 system
emulator that supports EL2 TCG. Get the raw ARM64 Debian installer
kernel from the Debian archive and verify the digest below. The same
kernel serves as both host and guest in this lab.

```sh
make test build/arm64-init
aarch64-linux-gnu-gcc -O2 -std=c11 -Wall -Wextra -Wpedantic -Werror -static \
  src/tayf.c src/boot_plan.c src/uart.c -o build/tayf-aarch64
aarch64-linux-gnu-gcc -Wall -Wextra -Werror -O2 -static \
  tests/fixtures/nested-host-init.c -o build/nested-host-init
python3 tools/linux_tcg_lab.py --image /path/to/Image --out build/tcg-lab-run1 \
  --aarch64-tayf build/tayf-aarch64 --guest-init build/arm64-init \
  --lab-init build/nested-host-init
```

Original run inputs and outputs (SHA-256):

- Debian kernel: `0c57da85c644612106cba32d3528151c73b752ad72eb0f20b898f677406e5e65`
- Tayf binary (GCC 14.2): `ea87b0d334c40292b888ea033a8a3b133bb82bde5778a28d143ec1235f5a71b5`
- Guest initramfs: `b5c05b718b652eecde58eb4e548263d8716d5a3c5a8f4f634f2d22ad9f42517f`
- Guest DTB: `1310e920feb7afd7d7f72daf4dc01ade413e6ac2d8e0aba8a2e577f8917a62ef`
- Outer initramfs: `cd905aaeec5652bfe636d8548952d2c0b29359ddcf0160e374a4ee2774be97b8`
- Raw serial log: `4d89f12900b0a6c7fdd16a951957cfa318ac1589ae9d623eb630b668a6fea932`

The native gate remains `tools/linux_gate.py` on a real ARM64 host.
