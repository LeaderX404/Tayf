# U6 — محرك طيف المستقل: Linux وقواعد قبول قابلة لإعادة الإنتاج

تاريخ التنفيذ: 2026-12-27. هذه إضافة إلى [U6 السابق](SOVEREIGN-U6.md) وليست إعلان إغلاقه. المحركان الجديدان يستخدمان Python وRAM وMMU وأجهزة طيف فقط؛ لا QEMU، Unicorn، TinyEMU، KVM أو جسر syscalls للمضيف عند إقلاع Linux. المراجع الخارجية لا تدخل المحرك.

## التنفيذ الجديد

- RV64: IMAC، فك RVC، LR/SC وAMO، Sv39/Sv48، S/U-mode، CSR، SEE/SBI 0.2 محدود، PLIC، UART 16550 وVirtIO MMIO.
- A64: مجموعة scalar موسعة (الأعلام، bitfield، shift، load/store/pair، exclusive، arithmetic وconditionals)، TTBR0/TTBR1 بصفحات 4KiB وblock descriptors، EL1/EL0، GICv2، timer، PSCI محدود، PL011 وVirtIO MMIO.
- DTB يبنى داخل طيف، ينقل عناوين RAM وinitramfs وCPU/timer/interrupts والأجهزة إلى نواة غير مضغوطة حقيقية، مع مراجعة Image header وSHA256 قبل التنفيذ. ELF64 صغير /init ينادي Linux getpid وwrite وreboot مباشرة؛ علامة الإقلاع بعد التأكد من PID=1. لا shim ولا حقن نص الإقلاع.
- البوابة تشترط في آن واحد علامة nonce مطابقة مرة واحدة، سجل Linux وتعيين init، تنفيذ U/EL0 وإيقافًا حقيقيًا. نجاح بوابة PID1 وحده لا يثبت VirtIO block/network من Linux.
- الميزات غير المنفذة لا تُعد نجاحًا: SMP، FP/SIMD، Vector، TLB/timing، full SBI/PSCI، full MMU/interrupt controller، UART RX/IRQ، تعميم معالجات واقعية كاملة، وغيرها.

## مطابقة خارجية حقيقية

| المرجع | المعمارية | الحالات المتطابقة | ما قورن |
|---|---|---:|---|
| TinyEMU (بناء من مصدر مقفل) | RV64 | 1268/1268 | PC، 32 GPR، 128 بايت RAM |
| Unicorn (بناء upstream مقفل) | RV64 | 1268/1268 | نفس corpus وحالات الذاكرة |
| Unicorn | A64 | 1280/1280 | PC، 31 GPR، SP، NZCV، 128 بايت RAM |

**2548 حالة فريدة، 3816 مقارنة مرجعية.** بذور ثابتة وتقرير state digest وfixture خارجي. هذه مطابقة وظيفية جزئية لا اختبار timing أو ISA certification أو ادعاء التفوق. Unicorn مرجع مشتق من QEMU، لكنه ليس backend لطيف. QEMU system/user وgem5 وGPGPU-Sim غير متوفرة ولم تجر مقارنة فعلية معها؛ نتائج المسرعات السابقة تبقى functional subset فقط.

[بصمات المدخلات ومصادرها](u6-native-evidence/inputs.json)؛ [RV64](u6-native-evidence/rv64-differential.json)؛ [A64](u6-native-evidence/a64-differential.json). بناء TinyEMU من المصدر المقفل: استخرج ملفات المصدر المثبتة في inputs.json في دليل مستقل دون تضمين upstream في طيف.

```sh
cc -O2 -DMAX_XLEN=32 -DCONFIG_RISCV_MAX_XLEN=64 -DCONFIG_RISCV_FLEN=64 \
  -c "$TINY/riscv_cpu.c" -o /tmp/tiny-rv32.o
cc -O2 -DMAX_XLEN=64 -DCONFIG_RISCV_MAX_XLEN=64 -DCONFIG_RISCV_FLEN=64 -I"$TINY" \
  tests/fixtures/u6-tinyemu-reference.c "$TINY/riscv_cpu.c" /tmp/tiny-rv32.o \
  "$TINY/cutils.c" "$TINY/iomem.c" "$TINY/softfp.c" -o build/tinyemu-ref
cc -O2 -I"$UNICORN/include" tests/fixtures/u6-unicorn-reference.c \
  -L"$UNICORN/lib" -Wl,-rpath,"$UNICORN/lib" -lunicorn -o build/unicorn-ref
make test-native-differential TINYEMU_REFERENCE=build/tinyemu-ref UNICORN_REFERENCE=build/unicorn-ref
```

استخرج RV Image من ملف XZ المقفل، وARM Image من artifact الرسمي Kata (الـworkflow الكامل لذلك artifact انتهى failure؛ صورة النواة نفسها موجودة وبصمتها مؤكدة، لا ادعاء نجاح build كامل). لا تُودع صور النواة أو مكتبات المنافسين داخل مستودع طيف.

```sh
make build/tayf-native-guest build/tayf-initramfs build/tayf-linux-plan BURHAN_SEED=/path/to/pinned/seed
python3 -m tools.linux_native --arch riscv64 --kernel "$RV_IMAGE" \
  --kernel-sha256 c7cb21efbf2810c8556cb055aa812807e82b2aaee76e5790f4b112ff1f9f9df5 \
  --out build/native-rv --nonce 0123456789abcdef0123456789abcdef --budget 10000000 \
  --cmdline "console=hvc0 earlycon=sbi rdinit=/init panic=0 nokaslr maxcpus=1"
python3 -m tools.linux_native --arch aarch64 --kernel "$ARM_IMAGE" \
  --kernel-sha256 dbe1ff1bbc30e2771676a16a88eb397ad3e9884cba7c5b1db2bd576dc449fe40 \
  --out build/native-arm --nonce 0123456789abcdef0123456789abcdef --budget 10000000
```

## المنظومة

مِرصاد الأصلي (Burhan seed وقواعد DAP المثبتة) نفّذ خطوتين على كل نواة حقيقية عند الدخول عبر socket محلي، ثم رقيم قرأ الحالات الثلاث الأصلية عبر HTTP bearer، ونجحت محدداته الأصلية؛ HTTP بدون auth رُفض 403. [الدليل](u6-native-evidence/live.json). لا يدّعي هذا إقلاعًا كاملاً أو ربط UI إنتاجي. بوابة Burhan DB تتحقق من حزمة مشاهدات اليوم ومن snapshot U6 السابق الذي يحفظ بوابة ركن K2 وإكسير Q8 ومعزل. لا تعيد تشغيل تلك البوابة السابقة في هذه الدفعة.

```sh
make test-native-live BURHAN_SEED="$SEED" MIRSAD_ROOT="$MIRSAD" RAQIM_ROOT="$RAQIM" RV_IMAGE="$RV_IMAGE" ARM_IMAGE="$ARM_IMAGE" LIVE_OUT=build/native-live.json
make test-native-evidence BURHAN_SEED="$SEED" BDB_ROOT="$BDB" RV_DIFF=build/native-rv-differential.json ARM_DIFF=build/native-a64-differential.json RV_BOOT=build/native-rv ARM_BOOT=build/native-arm LIVE_OUT=build/native-live.json EVIDENCE_OUT=build/native-proof
```

## المشاهدات (لا تُحتسب PASS للإقلاع)

- RV Linux 6.6.0: [15,000,000 خطوة](u6-native-evidence/rv64-console-uart.json) مع 16550، PC افتراضي مرتفع، 139 أثر trap/IRQ، بلا خرج UART. باختيار SBI console (نواة TinyEMU) أعاد طيف التنفيذ: [10,000,000 خطوة](u6-native-evidence/rv64-console-sbi.json)، [2986 بايت](u6-native-evidence/rv64-console-sbi.log) من سجل Linux الحقيقي، SBI 0.2، PLIC، clocksource، SLUB وmount caches. توقف عند حد الخطوات، لم ينفذ U-mode ولم يتحقق PID1.
- ARM Linux 6.18.62-216: [6,900,806 خطوة](u6-native-evidence/arm64-attempt17.json)، PC افتراضي مرتفع، [5281 بايت](u6-native-evidence/arm64-attempt17.log) من PL011، DT، PSCI، boot alternatives، dentry/inode caches، SWIOTLB وتهيئة الذاكرة. kernel panic عند القراءة من GICC_IIDR غير المنفذ آنذاك؛ ثم أضيف GICC_IIDR وYIELD (single-CPU hint). لا EL0 أو PID1. سجل المحاولة السابقة [6,085,408 خطوة](u6-native-evidence/arm64-attempt16.json) توقف عند LDXP؛ أضيف LDXP/STXP واختُبر 32 حالة أمام Unicorn.
- متابعة ARM64 بعد GICC_IIDR وYIELD: [12,000,000 خطوة](u6-native-evidence/arm64-attempt18.json)، [سجل](u6-native-evidence/arm64-attempt18.log) يثبت وصوله إلى GIC root IRQ handler ولكن kernel panic عند كتابة GICC_APR0. الرقم يتضمن دوران kernel بعد panic، فلا يعبر عن تقدّم إقلاع جديد. أضيفت تهيئة APR0–APR3 عندما لا توجد مقاطعات نشطة فقط.
- ARM64 بعد تهيئة APR: [10,000,000 خطوة](u6-native-evidence/arm64-attempt19.json) و[5286 بايت سجل](u6-native-evidence/arm64-attempt19.log)؛ GIC وarchitected timer وSMP أحادي CPU وdevtmpfs وPOSIX timers وfutex. انعدام kernel panic وظهور 73 trap/IRQ في الإيصال؛ النهاية حد الخطوات لا خطأ opcode. لا EL0/PID1. طيف الآن يسجّل الميزانية وbootargs ويوقف دوران kernel panic مبكرًا؛ الإيصالات التاريخية سابقة لهذا التعديل.
- الاختبارات: `make test` — 126 اختبار Python + C/CLI؛ [سجل التنفيذ](u6-native-evidence/regressions.log). اختبار رفض fake serial مع غياب U/EL0، اختبار FDT وMMU وGIC وSBI وDMA high RAM. لا نتائج أداء.
- برهان DB: [حزمة المشاهدات](u6-native-evidence/ecosystem.json) و[snapshot](u6-native-evidence/native.bdb) جديدان، 5 عقد، verified محليًا «صحيح»، وPID1 والإنتاج «مجهول». إعادة فتح snapshot U6 السابق الفعلي ثم رفض digest مخالف في الجديد. البوابة مثبتة في `tests/native_evidence_gate.py`.

**U6 مفتوحة**: وصول PID1 على النواتين، ثم Linux driver-level block/net (عمليات I/O حقيقية من الضيف)، ومطابقة QEMU/gem5/GPGPU-Sim تحت نفس corpus، وإكمال محاكاة المعماريات/المسرعات. لا دمج main ولا خدمات مدفوعة.
