CC ?= cc
CFLAGS ?= -O2
ARM64_AS ?= aarch64-linux-gnu-as
ARM64_LD ?= aarch64-linux-gnu-ld
WARNINGS := -std=c11 -Wall -Wextra -Wpedantic -Werror
.PHONY: all test test-arm64 test-universal test-burhan test-isa test-rv32-burhan test-sovereign test-rukn-iksir clean
all: build/tayf
build:
	mkdir -p $@
build/tayf: src/tayf.c src/boot_plan.c src/boot_plan.h src/guest.h src/uart.h src/uart.c | build
	$(CC) $(CPPFLAGS) $(CFLAGS) $(WARNINGS) src/tayf.c src/boot_plan.c src/uart.c $(LDFLAGS) -o $@
build/test-guest: tests/test_guest.c src/guest.h | build
	$(CC) $(CPPFLAGS) $(CFLAGS) $(WARNINGS) tests/test_guest.c $(LDFLAGS) -o $@
build/test-stage: tests/test_stage.c src/boot_plan.c src/boot_plan.h | build
	$(CC) $(CPPFLAGS) $(CFLAGS) $(WARNINGS) tests/test_stage.c src/boot_plan.c $(LDFLAGS) -o $@
build/test-uart: tests/test_uart.c src/uart.c src/uart.h | build
	$(CC) $(CPPFLAGS) $(CFLAGS) $(WARNINGS) tests/test_uart.c src/uart.c $(LDFLAGS) -o $@
build/arm64-init.o: tests/fixtures/arm64-init.S | build
	$(ARM64_AS) -o $@ $<
build/arm64-init: build/arm64-init.o
	$(ARM64_LD) -static -no-pie --build-id=none -o $@ $<
test: build/tayf build/test-guest build/test-stage build/test-uart
	./build/test-uart
	./build/test-guest
	sh tests/test_cli.sh
	PYTHONDONTWRITEBYTECODE=1 python3 tests/test_boot_plan.py
	PYTHONDONTWRITEBYTECODE=1 python3 tests/test_board.py
	PYTHONDONTWRITEBYTECODE=1 python3 tests/test_linux_gate.py
	$(MAKE) test-universal
	$(MAKE) test-isa
	$(MAKE) test-sovereign
test-universal:
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_universal.py
test-burhan:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 tests/burhan_oracle.py --seed "$(BURHAN_SEED)"
test-isa:
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_rv32.py
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_a64.py
test-rv32-burhan:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/rv32_burhan.py --burhan-root "$(BURHAN_ROOT)"
test-sovereign:
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_x86_boot.py
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_isa_extended.py
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_accelerators.py
test-rukn-iksir:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/sovereign_gate.py --seed "$(BURHAN_SEED)" --rukn-builder "$(RUKN_BUILDER)"
test-arm64: test
	sh tests/test_arm64.sh
clean:
	rm -f build/tayf build/test-guest build/test-stage build/test-uart build/arm64-init build/arm64-init.o
