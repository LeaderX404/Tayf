CC ?= cc
CFLAGS ?= -O2
ARM64_AS ?= aarch64-linux-gnu-as
ARM64_LD ?= aarch64-linux-gnu-ld
WARNINGS := -std=c11 -Wall -Wextra -Wpedantic -Werror
.PHONY: all test test-arm64 test-universal test-burhan test-isa test-rv32-burhan test-sovereign test-rukn-iksir test-u4 test-k1 test-q1-burhan test-ecosystem clean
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
test: build/tayf-kvm-board build/tayf-kvm-plan build/tayf-initramfs build/tayf build/test-guest build/test-stage build/test-uart
	./build/test-uart
	./build/test-guest
	sh tests/test_cli.sh
	PYTHONDONTWRITEBYTECODE=1 python3 tests/test_boot_plan.py
	PYTHONDONTWRITEBYTECODE=1 python3 tests/test_board.py
	PYTHONDONTWRITEBYTECODE=1 python3 tests/test_linux_gate.py
	$(MAKE) test-universal
	$(MAKE) test-isa
	$(MAKE) test-sovereign
	$(MAKE) test-u4
	$(MAKE) test-u5
	$(MAKE) test-u6
	$(MAKE) test-native
	$(MAKE) test-closure-plumbing
	$(MAKE) test-burhan-kvm-native-probe
	$(MAKE) test-burhan-kvm-native-smoke
test-universal:
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_universal.py
test-burhan:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 tests/burhan_oracle.py --seed "$(BURHAN_SEED)"
test-isa:
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_rv32.py
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_a64.py
test-rv32-burhan:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/rv32_burhan.py --burhan-root "$(BURHAN_ROOT)"
test-sovereign: build/tayf-gemv
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_x86_boot.py
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_isa_extended.py
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_accelerators.py
test-rukn-iksir: build/tayf-gemv
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/sovereign_gate.py --seed "$(BURHAN_SEED)" --rukn-builder "$(RUKN_BUILDER)"
test-u4: build/tayf-simt build/tayf-q1
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_x86_pm.py
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_system_isas.py
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_fabric_accelerators.py
test-k1:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/k1_gate.py --seed "$(BURHAN_SEED)" --rukn-root "$(RUKN_ROOT)"
test-q1-burhan: build/tayf-q1
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/q1_burhan.py --seed "$(BURHAN_SEED)"
test-ecosystem:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/ecosystem_gate.py --seed "$(BURHAN_SEED)" --rukn-root "$(RUKN_ROOT)" --bdb-root "$(BDB_ROOT)" --mirsad-root "$(MIRSAD_ROOT)" --mazal-root "$(MAZAL_ROOT)" --raqim-root "$(RAQIM_ROOT)"
test-arm64: test
	sh tests/test_arm64.sh
clean:
	rm -f build/tayf-guest-binary build/tayf-board-files build/tayf-initramfs-file build/tayf-kvm-smoke-arm64 build/tayf-kvm-probe-generator build/tayf-kvm-probe-arm64 build/tayf-linux-device-evidence build/tayf-native-guest build/tayf-kvm-board build/tayf-native-pid1 build/tayf build/tayf-rv32 build/tayf-rv64 build/tayf-rv64-linux build/tayf-gemv build/tayf-kvm-plan build/tayf-simt build/tayf-ethos build/tayf-q1 build/tayf-ptx build/tayf-linux-plan build/tayf-initramfs build/tayf-linux-evidence build/tayf-arm64 build/tayf-arm64-linux build/tayf-x86-boot build/tayf-x86-pm build/tayf-x86-live build/test-guest build/test-stage build/test-uart build/test-linux-image-load build/arm64-init build/arm64-init.o

.PHONY: test-u5 test-k2 test-live
test-u5: build/tayf-ethos build/tayf-ptx
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_u5.py
test-k2:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/k2_gate.py --seed "$(BURHAN_SEED)" --rukn-root "$(RUKN_ROOT)"
test-live:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/live_gate.py --seed "$(BURHAN_SEED)" --image "$(RUKN_K2_IMAGE)" --mirsad-root "$(MIRSAD_ROOT)" --raqim-root "$(RAQIM_ROOT)"
.PHONY: test-accelerators-u5
test-accelerators-u5: build/tayf-ethos build/tayf-ptx
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/accelerator_u5_gate.py --seed "$(BURHAN_SEED)"

.PHONY: test-u6
test-u6: build/tayf-native-guest build/tayf-ethos build/tayf-ptx
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_u6.py
.PHONY: test-differential-u6 test-competitors-u6 test-ecosystem-u6
test-differential-u6: build/tayf-ethos
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/differential_u6.py
test-competitors-u6: build/tayf-ptx
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/competitors_u6.py
test-ecosystem-u6: build/tayf-ethos build/tayf-ptx
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/u6_ecosystem_gate.py --seed "$(BURHAN_SEED)" --wasm-seed "$(BURHAN_WASM_SEED)" --rukn-root "$(RUKN_ROOT)" --bdb-root "$(BDB_ROOT)" --mirsad-root "$(MIRSAD_ROOT)" --raqim-root "$(RAQIM_ROOT)" --mazal-root "$(MAZAL_ROOT)"

.PHONY: test-native
test-native: build/tayf-linux-device-evidence build/tayf-linux-evidence build/tayf-native-guest build/tayf-native-pid1 build/tayf-linux-plan build/tayf-initramfs
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_native*.py'

# External CPU references are optional; never linked to Tayf or used for boot.
.PHONY: test-native-differential test-native-live test-native-evidence
test-native-differential:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 tests/native_differential.py --reference "$(TINYEMU_REFERENCE)" --unicorn "$(UNICORN_REFERENCE)"
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 tests/native_a64_differential.py --reference "$(UNICORN_REFERENCE)"
test-native-live: build/tayf-linux-device-evidence build/tayf-linux-evidence build/tayf-native-guest build/tayf-native-pid1 build/tayf-linux-plan build/tayf-initramfs
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/native_live_gate.py --seed "$(BURHAN_SEED)" --mirsad-root "$(MIRSAD_ROOT)" --raqim-root "$(RAQIM_ROOT)" --rv-kernel "$(RV_IMAGE)" --arm-kernel "$(ARM_IMAGE)" --out "$(LIVE_OUT)"
test-native-evidence:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/native_evidence_gate.py --seed "$(BURHAN_SEED)" --bdb-root "$(BDB_ROOT)" --rv-diff "$(RV_DIFF)" --arm-diff "$(ARM_DIFF)" --rv-boot "$(RV_BOOT)" --arm-boot "$(ARM_BOOT)" --live "$(LIVE_OUT)" --out "$(EVIDENCE_OUT)"

# Strict acceptance: missing engines/receipts never become PASS.
.PHONY: test-u6-closure test-u6-closure-db
test-u6-closure: build/tayf-linux-evidence build/tayf-native-guest build/tayf-initramfs
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 tests/u6_closure_gate.py --nonce "$(U6_NONCE)" $(if $(RV_BOOT),--native-rv "$(RV_BOOT)") $(if $(ARM_BOOT),--native-arm "$(ARM_BOOT)") $(if $(RV_PID1),--pid1-rv "$(RV_PID1)") $(if $(ARM_PID1),--pid1-arm "$(ARM_PID1)") $(if $(QEMU_USER),--qemu-user "$(QEMU_USER)") $(if $(QEMU_RV_SYSTEM),--qemu-system-rv "$(QEMU_RV_SYSTEM)") $(if $(QEMU_ARM_SYSTEM),--qemu-system-arm "$(QEMU_ARM_SYSTEM)") $(if $(U6_COMPETITORS),--competitors "$(U6_COMPETITORS)")
test-u6-closure-db: build/tayf-linux-evidence build/tayf-native-guest build/tayf-initramfs
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/u6_closure_db.py --seed "$(BURHAN_SEED)" --bdb-root "$(BDB_ROOT)" --native-rv "$(RV_BOOT)" --qemu-user "$(QEMU_USER)" --qemu-system-rv "$(QEMU_RV_SYSTEM)" --nonce "$(U6_NONCE)" --out "$(EVIDENCE_OUT)"

# Checkpoint equivalence is not the PID1/guest-device closure gate.
.PHONY: test-native-checkpoint-real test-native-checkpoint-db
test-native-checkpoint-real:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/native_checkpoint_gate.py --first "$(FIRST_BOOT)" --resumed "$(RESUMED_BOOT)" --direct "$(DIRECT_BOOT)"
test-native-checkpoint-db:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/native_checkpoint_db.py --seed "$(BURHAN_SEED)" --bdb-root "$(BDB_ROOT)" --first "$(FIRST_BOOT)" --resumed "$(RESUMED_BOOT)" --direct "$(DIRECT_BOOT)" --out "$(EVIDENCE_OUT)"

# Explicit bounded engine-migration proof: no implicit cross-version restore.
.PHONY: test-native-hotpaths-real test-native-upgrade test-native-upgrade-db
test-native-hotpaths-real:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/native_hotpath_gate.py --reference "$(REFERENCE_BOOT)" --optimized "$(OPTIMIZED_BOOT)"
test-native-upgrade: build/tayf-linux-device-evidence build/tayf-linux-evidence build/tayf-native-guest build/tayf-native-pid1 build/tayf-linux-plan build/tayf-initramfs
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/native_checkpoint_upgrade.py --reference "$(REFERENCE_ENGINE)" --optimized . --checkpoint "$(SOURCE_CHECKPOINT)" --kernel "$(ARM_IMAGE)" --old-fingerprint "$(REFERENCE_FINGERPRINT)" --delta "$(UPGRADE_DELTA)" --out "$(UPGRADE_OUT)"
test-native-upgrade-db:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/native_checkpoint_upgrade_db.py --seed "$(BURHAN_SEED)" --bdb-root "$(BDB_ROOT)" --qualified "$(UPGRADE_OUT)" --out "$(EVIDENCE_OUT)"

# Source compilation is not proof of live ecosystem interoperability.
.PHONY: test-integration-sources test-closure-plumbing
test-integration-sources:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/integration_sources.py --seed "$(BURHAN_SEED)" --bdb-root "$(BDB_ROOT)" --mirsad-root "$(MIRSAD_ROOT)"
test-closure-plumbing: build/tayf-linux-evidence build/tayf-native-guest build/tayf-initramfs
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_u6_closure.py

# Native Burhan component differential gate. The legacy engine remains the
# independent reference until the native CPU/device integration is qualified.
.PHONY: test-burhan-devices
test-burhan-devices:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_devices.py --seed "$(BURHAN_SEED)"

.PHONY: test-burhan-virtio
test-burhan-virtio:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_virtio.py --seed "$(BURHAN_SEED)"

.PHONY: test-burhan-a64
test-burhan-a64:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_a64.py --seed "$(BURHAN_SEED)"

# Native word-core compiler from the pinned Burhan checkout. No C toolchain.
.PHONY: test-burhan-rv32-native
build/tayf-rv32: أصلي/محرك-ريسك32.برهان أصلي/بصمات-مترجم.sha256 | build
	@test -n "$(BURHAN_ROOT)" || { echo "Set BURHAN_ROOT to the pinned Burhan checkout" >&2; exit 1; }
	@set -eu; root="$$(realpath "$(BURHAN_ROOT)")"; dir="$$(mktemp -d build/.rv32-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	(cd "$$root" && sha256sum -c "$(CURDIR)/أصلي/بصمات-مترجم.sha256"); \
	seed="$$root/لينكس/إكس86_64/بذرة1"; \
	"$$seed" "$$root/لينكس/إكس86_64/ربط_نواة.برهان" -o "$$dir/link-core"; \
	"$$dir/link-core" "$$root" > "$$dir/نواة.برهان"; \
	"$$seed" "$$dir/نواة.برهان" -o "$$dir/core"; \
	"$$seed" "$$root/إكس86/ربط.برهان" -o "$$dir/link-source"; \
	"$$dir/link-source" "$$root" > "$$dir/ربط.برهان"; \
	"$$seed" "$$dir/ربط.برهان" -o "$$dir/link-elf"; \
	"$$dir/core" < أصلي/محرك-ريسك32.برهان > "$$dir/rv32.hex"; \
	"$$dir/link-elf" "$$dir/rv32.hex" "$$dir/tayf-rv32"; \
	mv -- "$$dir/tayf-rv32" "$@"

test-burhan-rv32-native: build/tayf-rv32
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_rv32_native.py --binary build/tayf-rv32 --burhan-root "$(BURHAN_ROOT)"

.PHONY: test-burhan-rv-layers
test-burhan-rv-layers: build/tayf-native-pid1
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_rv_layers.py --seed "$(BURHAN_SEED)"

.PHONY: test-burhan-rv64
test-burhan-rv64:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_rv64.py --seed "$(BURHAN_SEED)"

build/tayf-rv64: أصلي/واجهة-لينكس-ريسك.برهان أصلي/منصة-لينكس.برهان أصلي/مقاطعات.برهان أصلي/تسلسل.برهان أصلي/قرص-افتراضي.برهان أصلي/شبكة-افتراضية.برهان أصلي/ناقل-افتراضي.برهان أصلي/نقل-سداسي.برهان أصلي/تشغيل-ريسك64.برهان أصلي/محرك-ريسك64.برهان أصلي/كلمات64.برهان أصلي/ترجمة-ريسك.برهان أصلي/ضغط-ريسك.برهان أصلي/تحميل-إلف64.برهان أصلي/ناقل.برهان أصلي/ذاكرة.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.rv64-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" أصلي/تشغيل-ريسك64.برهان -o "$$dir/tayf-rv64"; \
	mv -- "$$dir/tayf-rv64" "$@"

build/tayf-rv64-linux: أصلي/واجهة-لينكس-ريسك.برهان أصلي/منصة-لينكس.برهان أصلي/مقاطعات.برهان أصلي/تسلسل.برهان أصلي/قرص-افتراضي.برهان أصلي/شبكة-افتراضية.برهان أصلي/ناقل-افتراضي.برهان أصلي/نقل-سداسي.برهان أصلي/تشغيل-لينكس-ريسك.برهان أصلي/محرك-ريسك64.برهان أصلي/كلمات64.برهان أصلي/ترجمة-ريسك.برهان أصلي/ضغط-ريسك.برهان أصلي/تحميل-إلف64.برهان أصلي/ناقل.برهان أصلي/ذاكرة.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.rv64-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" أصلي/تشغيل-لينكس-ريسك.برهان -o "$$dir/tayf-rv64-linux" --fuel-blocks 100; \
	mv -- "$$dir/tayf-rv64-linux" "$@"

.PHONY: test-burhan-rv-linux
test-burhan-rv-linux: build/tayf-rv64-linux
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_rv_linux.py --seed "$(BURHAN_SEED)" --runner build/tayf-rv64-linux

.PHONY: test-burhan-a64-system
test-burhan-a64-system:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_a64_system.py --seed "$(BURHAN_SEED)"

build/tayf-arm64: أصلي/تشغيل-آرم64.برهان أصلي/نظام-آرم.برهان أصلي/محرك-آرم.برهان أصلي/كلمات64.برهان أصلي/ترجمة-ريسك.برهان أصلي/تحميل-إلف64.برهان أصلي/ناقل.برهان أصلي/ذاكرة.برهان أصلي/نقل-سداسي.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.arm64-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" أصلي/تشغيل-آرم64.برهان -o "$$dir/tayf-arm64"; \
	mv -- "$$dir/tayf-arm64" "$@"

.PHONY: test-burhan-x86-boot
test-burhan-x86-boot:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_x86_boot.py --seed "$(BURHAN_SEED)" --rukn-builder "$(RUKN_BUILDER)"

build/tayf-x86-boot: أصلي/تشغيل-إكس86.برهان أصلي/محرك-إكس86.برهان أصلي/ذاكرة.برهان أصلي/كلمات64.برهان أصلي/تسلسل.برهان أصلي/نقل-سداسي.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.x86-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" أصلي/تشغيل-إكس86.برهان -o "$$dir/tayf-x86-boot"; \
	mv -- "$$dir/tayf-x86-boot" "$@"

.PHONY: test-burhan-x86-pm-layers
test-burhan-x86-pm-layers:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_x86_pages.py --seed "$(BURHAN_SEED)"
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_x86_privilege.py --seed "$(BURHAN_SEED)"

.PHONY: test-burhan-x86-pm
test-burhan-x86-pm:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_x86_pm.py --seed "$(BURHAN_SEED)" --rukn-root "$(RUKN_ROOT)" --k2

# Same compiled CPU core for the independent CLI and the read-only live debugger.
IA32_FILES := أصلي/محرك-إكس32.برهان أصلي/امتياز-إكس86.برهان أصلي/صفحات-إكس86.برهان أصلي/محرك-إكس86.برهان أصلي/ذاكرة.برهان أصلي/كلمات64.برهان أصلي/تسلسل.برهان أصلي/مؤقت.برهان أصلي/نقل-قرص.برهان أصلي/نقل-سداسي.برهان
build/tayf-x86-pm: أصلي/تشغيل-إكس32.برهان $(IA32_FILES) | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.ia32-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" "$<" -o "$$dir/tayf-x86-pm"; \
	mv -- "$$dir/tayf-x86-pm" "$@"

build/tayf-x86-live: أصلي/جلسة-إكس32.برهان $(IA32_FILES) | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.ia32-live-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" "$<" -o "$$dir/tayf-x86-live"; \
	mv -- "$$dir/tayf-x86-live" "$@"


build/tayf-gemv: أصلي/مسرعات-كمية.برهان أصلي/تشغيل-مسرعات-كمية.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.gemv-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" أصلي/تشغيل-مسرعات-كمية.برهان -o "$$dir/tayf-gemv"; \
	mv -- "$$dir/tayf-gemv" "$@"

.PHONY: test-burhan-gemv
test-burhan-gemv: build/tayf-gemv
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_gemv.py

build/tayf-kvm-plan: أصلي/خطة-إقلاع-عتاد.برهان أصلي/تشغيل-خطة-عتاد.برهان أصلي/نقل-سداسي.برهان أصلي/كلمات64.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.kvm-plan-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" أصلي/تشغيل-خطة-عتاد.برهان -o "$$dir/tayf-kvm-plan"; \
	mv -- "$$dir/tayf-kvm-plan" "$@"

.PHONY: test-burhan-kvm-plan
test-burhan-kvm-plan: build/tayf build/tayf-kvm-plan
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_kvm_plan.py --seed "$(BURHAN_SEED)"

build/tayf-simt: أصلي/مسرعات-كمية.برهان أصلي/تشغيل-مسرع.برهان أصلي/محرك-مسرع.برهان أصلي/ناقل.برهان أصلي/ذاكرة.برهان أصلي/كلمات64.برهان أصلي/نقل-سداسي.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.simt-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" أصلي/تشغيل-مسرع.برهان -o "$$dir/tayf-simt"; \
	mv -- "$$dir/tayf-simt" "$@"

.PHONY: test-burhan-simt
test-burhan-simt: build/tayf-simt
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_simt.py

.PHONY: test-burhan-arm-linux-mmu
test-burhan-arm-linux-mmu:
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_arm_linux_mmu.py --seed "$(BURHAN_SEED)"

build/tayf-ethos: أصلي/مسرع-إيثوس.برهان أصلي/تشغيل-إيثوس.برهان أصلي/ناقل.برهان أصلي/ذاكرة.برهان أصلي/نقل-سداسي.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.ethos-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" أصلي/تشغيل-إيثوس.برهان -o "$$dir/tayf-ethos"; \
	mv -- "$$dir/tayf-ethos" "$@"

.PHONY: test-burhan-ethos
test-burhan-ethos: build/tayf-ethos
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_ethos.py

build/tayf-q1: أصلي/عشري32.برهان أصلي/مسرع-واحد.برهان أصلي/تشغيل-مسرع-واحد.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.q1-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" أصلي/تشغيل-مسرع-واحد.برهان -o "$$dir/tayf-q1"; \
	mv -- "$$dir/tayf-q1" "$@"

.PHONY: test-burhan-q1
test-burhan-q1: build/tayf-q1
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_q1_native.py --seed "$(BURHAN_SEED)"

build/tayf-ptx: أصلي/فك-بي-تي-إكس.برهان أصلي/محرك-بي-تي-إكس.برهان أصلي/تشغيل-بي-تي-إكس.برهان أصلي/ناقل.برهان أصلي/ذاكرة.برهان أصلي/كلمات64.برهان أصلي/نقل-سداسي.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.ptx-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" أصلي/تشغيل-بي-تي-إكس.برهان -o "$$dir/tayf-ptx"; \
	mv -- "$$dir/tayf-ptx" "$@"

.PHONY: test-burhan-ptx
test-burhan-ptx: build/tayf-ptx
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_ptx.py

build/tayf-linux-plan: أصلي/شجرة-أجهزة-لينكس.برهان أصلي/خطة-إقلاع-لينكس.برهان أصلي/تشغيل-خطة-لينكس.برهان أصلي/نقل-سداسي.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.linux-plan-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" أصلي/تشغيل-خطة-لينكس.برهان -o "$$dir/tayf-linux-plan"; \
	mv -- "$$dir/tayf-linux-plan" "$@"

.PHONY: test-burhan-linux-plan
test-burhan-linux-plan: build/tayf-linux-plan
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_linux_plan.py

build/tayf-arm64-linux: أصلي/تشغيل-لينكس-آرم.برهان أصلي/تحكم-لينكس-آرم.برهان أصلي/واجهة-لينكس-آرم.برهان أصلي/ترجمة-آرم-لينكس.برهان أصلي/ترجمة-ريسك.برهان أصلي/محرك-آرم.برهان أصلي/مقاطعات-آرم.برهان أصلي/منصة-لينكس.برهان أصلي/تسلسل.برهان أصلي/قرص-افتراضي.برهان أصلي/شبكة-افتراضية.برهان أصلي/ناقل-افتراضي.برهان أصلي/نقل-سداسي.برهان أصلي/كلمات64.برهان أصلي/ذاكرة.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.arm-linux-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" أصلي/تشغيل-لينكس-آرم.برهان -o "$$dir/tayf-arm64-linux" --fuel-blocks 100; \
	mv -- "$$dir/tayf-arm64-linux" "$@"

.PHONY: test-burhan-arm-linux-control
test-burhan-arm-linux-control: build/tayf-arm64-linux build/tayf-linux-plan
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_arm_linux_control.py --seed "$(BURHAN_SEED)"
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_arm_linux_guest.py

build/tayf-initramfs: أصلي/أرشيف-إقلاع.برهان أصلي/تشغيل-أرشيف-إقلاع.برهان أصلي/خطة-إقلاع-لينكس.برهان أصلي/شجرة-أجهزة-لينكس.برهان أصلي/نقل-سداسي.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.initramfs-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" أصلي/تشغيل-أرشيف-إقلاع.برهان -o "$$dir/tayf-initramfs"; \
	mv -- "$$dir/tayf-initramfs" "$@"

.PHONY: test-burhan-initramfs
test-burhan-initramfs: build/tayf-native-guest build/tayf-native-pid1 build/tayf-initramfs
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_initramfs.py

.PHONY: test-burhan-arm-linux-atomic
test-burhan-arm-linux-atomic: build/tayf-arm64-linux
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_arm_linux_atomic.py --seed "$(BURHAN_SEED)"

.PHONY: test-burhan-arm-linux-alu
test-burhan-arm-linux-alu: build/tayf-arm64-linux
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_arm_linux_alu.py --seed "$(BURHAN_SEED)"

build/tayf-linux-evidence: أصلي/بوابة-دليل-لينكس.برهان أصلي/نقل-سداسي.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.evidence-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" أصلي/بوابة-دليل-لينكس.برهان -o "$$dir/tayf-linux-evidence" --fuel-blocks 100; \
	mv -- "$$dir/tayf-linux-evidence" "$@"

.PHONY: test-burhan-linux-evidence
test-burhan-linux-evidence: build/tayf-linux-evidence
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_linux_evidence.py

.PHONY: test-burhan-linux-launcher
test-burhan-linux-launcher: build/tayf-native-guest build/tayf-rv64-linux build/tayf-arm64-linux build/tayf-linux-plan build/tayf-initramfs build/tayf-linux-evidence
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_linux_launcher.py

build/test-linux-image-load: أصلي/اختبار-تحميل-صورة-لينكس.برهان أصلي/ذاكرة.برهان أصلي/نقل-سداسي.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.image-load-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" أصلي/اختبار-تحميل-صورة-لينكس.برهان -o "$$dir/test-linux-image-load"; \
	mv -- "$$dir/test-linux-image-load" "$@"

.PHONY: test-burhan-linux-load-diagnostic
test-burhan-linux-load-diagnostic: build/test-linux-image-load
	PYTHONDONTWRITEBYTECODE=1 python3 tests/burhan_linux_load.py

build/tayf-native-pid1: أصلي/مولد-ضيف-لينكس.برهان أصلي/نقل-سداسي.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.pid1-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" أصلي/مولد-ضيف-لينكس.برهان -o "$$dir/tayf-native-pid1"; \
	mv -- "$$dir/tayf-native-pid1" "$@"

.PHONY: test-burhan-native-pid1
test-burhan-native-pid1: build/tayf-native-pid1
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_native_pid1.py

build/tayf-kvm-board: أصلي/لوحة-كي-في-إم.برهان أصلي/بناء-لوحة-كي-في-إم.برهان أصلي/شجرة-أجهزة-لينكس.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.kvm-board-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" أصلي/لوحة-كي-في-إم.برهان -o "$$dir/tayf-kvm-board"; \
	mv -- "$$dir/tayf-kvm-board" "$@"

.PHONY: test-burhan-kvm-board
test-burhan-kvm-board: build/tayf-kvm-board build/tayf-kvm-plan build/tayf
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_kvm_board.py
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/test_board.py

build/tayf-native-guest: أصلي/بناء-ضيف-لينكس.برهان أصلي/قطاع-ضيف-لينكس.برهان أصلي/مسبار-أجهزة-لينكس.برهان أصلي/مجمع-ضيف-لينكس.برهان أصلي/نقل-سداسي.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.guest-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" أصلي/مسبار-أجهزة-لينكس.برهان -o "$$dir/tayf-native-guest"; \
	mv -- "$$dir/tayf-native-guest" "$@"

.PHONY: test-burhan-native-guest
test-burhan-native-guest: build/tayf-native-guest
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_native_guest.py


build/tayf-linux-device-evidence: أصلي/بوابة-دليل-أجهزة-لينكس.برهان أصلي/قطاع-ضيف-لينكس.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.device-evidence-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" أصلي/بوابة-دليل-أجهزة-لينكس.برهان -o "$$dir/tayf-linux-device-evidence"; \
	mv -- "$$dir/tayf-linux-device-evidence" "$@"


# Native ARM64 KVM capability probe; the legacy C path remains until
# the positive physical-hardware qualification succeeds.
build/tayf-kvm-probe-generator: أصلي/مسبار-كي-في-إم.برهان أصلي/مجمع-ضيف-لينكس.برهان أصلي/قطاع-ضيف-لينكس.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.kvm-probe-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" أصلي/مسبار-كي-في-إم.برهان -o "$$dir/generator"; \
	mv -- "$$dir/generator" "$@"

build/tayf-kvm-probe-arm64: build/tayf-kvm-probe-generator
	@set -eu; dir="$$(mktemp -d build/.kvm-elf-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	./build/tayf-kvm-probe-generator hardware "$$dir/probe"; \
	mv -- "$$dir/probe" "$@"

.PHONY: test-burhan-kvm-native-probe
test-burhan-kvm-native-probe: build/tayf-kvm-probe-generator build/tayf-kvm-probe-arm64
	@set -eu; dir="$$(mktemp -d build/.kvm-test-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/kvm_native_probe_gate.py generate --generator build/tayf-kvm-probe-generator --out "$$dir"; \
	cmp build/tayf-kvm-probe-arm64 "$$dir/hardware"


# Native smoke candidate: KVM_RUN and MMIO marker, not a Linux boot claim.
build/tayf-kvm-smoke-arm64: build/tayf-kvm-probe-generator
	@set -eu; dir="$$(mktemp -d build/.kvm-smoke-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	./build/tayf-kvm-probe-generator smoke "$$dir/smoke"; \
	mv -- "$$dir/smoke" "$@"

.PHONY: test-burhan-kvm-native-smoke
test-burhan-kvm-native-smoke: build/tayf-kvm-smoke-arm64
	@set -eu; dir="$$(mktemp -d build/.kvm-smoke-test-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/kvm_native_smoke_gate.py generate --generator build/tayf-kvm-probe-generator --out "$$dir"; \
	cmp build/tayf-kvm-smoke-arm64 "$$dir/smoke"

build/tayf-plan-files: أصلي/تشغيل-ملفات-عتاد.برهان أصلي/خطة-إقلاع-عتاد.برهان أصلي/كلمات64.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.file-plan-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" "$<" -o "$$dir/tayf-plan-files"; \
	mv -- "$$dir/tayf-plan-files" "$@"

.PHONY: test-burhan-file-plan
test-burhan-file-plan: build/tayf build/tayf-plan-files
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_file_plan.py

build/tayf-stage-files: أصلي/تشغيل-تهيئة-عتاد.برهان أصلي/تهيئة-ملفات-عتاد.برهان أصلي/خطة-إقلاع-عتاد.برهان أصلي/كلمات64.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.file-stage-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" "$<" -o "$$dir/tayf-stage-files"; \
	mv -- "$$dir/tayf-stage-files" "$@"

build/test-stage-files: أصلي/اختبار-تهيئة-عتاد.برهان أصلي/تهيئة-ملفات-عتاد.برهان أصلي/خطة-إقلاع-عتاد.برهان أصلي/كلمات64.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.file-stage-test-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" "$<" -o "$$dir/test-stage-files"; \
	mv -- "$$dir/test-stage-files" "$@"

.PHONY: test-burhan-file-stage
test-burhan-file-stage: build/tayf build/tayf-stage-files build/test-stage-files
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 tests/burhan_file_stage.py


# Direct binary newc without hexadecimal or a Python data-path.
build/tayf-initramfs-file: أصلي/تشغيل-أرشيف-ملف.برهان أصلي/أرشيف-إقلاع.برهان أصلي/خطة-إقلاع-لينكس.برهان أصلي/شجرة-أجهزة-لينكس.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.archive-file-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" "$<" -o "$$dir/tayf-initramfs-file"; \
	mv -- "$$dir/tayf-initramfs-file" "$@"

.PHONY: test-burhan-file-archive
test-burhan-file-archive: build/tayf-initramfs-file
	PYTHONPATH=.:tests PYTHONDONTWRITEBYTECODE=1 python3 tests/burhan_file_archive.py --worker build/tayf-initramfs-file

# Direct binary FDT from Image/initrd without a Python data-path.
build/tayf-board-files: أصلي/تشغيل-لوحة-ملفات.برهان أصلي/بناء-لوحة-كي-في-إم.برهان أصلي/شجرة-أجهزة-لينكس.برهان أصلي/خطة-إقلاع-عتاد.برهان أصلي/كلمات64.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.board-files-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" "$<" -o "$$dir/tayf-board-files"; \
	mv -- "$$dir/tayf-board-files" "$@"

.PHONY: test-burhan-file-board
test-burhan-file-board: build/tayf-board-files build/tayf
	PYTHONPATH=.:tests PYTHONDONTWRITEBYTECODE=1 python3 tests/burhan_file_board.py --worker build/tayf-board-files --c-oracle build/tayf

build/tayf-guest-binary: أصلي/تشغيل-ضيف-ثنائي.برهان أصلي/بناء-ضيف-لينكس.برهان أصلي/مجمع-ضيف-لينكس.برهان أصلي/قطاع-ضيف-لينكس.برهان أصلي/نقل-سداسي.برهان | build
	@test -n "$(BURHAN_SEED)" || { echo "Set BURHAN_SEED to the pinned seed" >&2; exit 1; }
	@set -eu; seed="$$(realpath "$(BURHAN_SEED)")"; dir="$$(mktemp -d build/.guest-binary-XXXXXXXX)"; \
	trap 'rm -rf -- "$$dir"' EXIT; \
	printf '%s  %s\n' 57c0e7bbc2ce60e0984547e36f1b6679e9d08309a282390a6644efd8a5c282ef "$$seed" | sha256sum -c -; \
	"$$seed" "$<" -o "$$dir/tayf-guest-binary"; \
	mv -- "$$dir/tayf-guest-binary" "$@"

.PHONY: test-burhan-guest-binary
test-burhan-guest-binary: build/tayf-guest-binary build/tayf-initramfs-file build/tayf-board-files build/tayf-plan-files build/tayf-stage-files
	PYTHONPATH=.:tests PYTHONDONTWRITEBYTECODE=1 python3 tests/burhan_guest_binary.py --worker build/tayf-guest-binary
	PYTHONPATH=.:tests PYTHONDONTWRITEBYTECODE=1 python3 tests/burhan_binary_chain.py --bin build
