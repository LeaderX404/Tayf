CC ?= cc
CFLAGS ?= -O2
WARNINGS := -std=c11 -Wall -Wextra -Wpedantic -Werror
.PHONY: all test test-arm64 clean
all: build/tayf
build:
	mkdir -p $@
build/tayf: src/tayf.c src/boot_plan.c src/boot_plan.h src/guest.h | build
	$(CC) $(CPPFLAGS) $(CFLAGS) $(WARNINGS) src/tayf.c src/boot_plan.c $(LDFLAGS) -o $@
build/test-guest: tests/test_guest.c src/guest.h | build
	$(CC) $(CPPFLAGS) $(CFLAGS) $(WARNINGS) tests/test_guest.c $(LDFLAGS) -o $@
build/test-stage: tests/test_stage.c src/boot_plan.c src/boot_plan.h | build
	$(CC) $(CPPFLAGS) $(CFLAGS) $(WARNINGS) tests/test_stage.c src/boot_plan.c $(LDFLAGS) -o $@
test: build/tayf build/test-guest build/test-stage
	./build/test-guest
	sh tests/test_cli.sh
	PYTHONDONTWRITEBYTECODE=1 python3 tests/test_boot_plan.py
	PYTHONDONTWRITEBYTECODE=1 python3 tests/test_board.py
test-arm64: test
	sh tests/test_arm64.sh
clean:
	rm -f build/tayf build/test-guest build/test-stage
