# U6 — بوابات PID1 والأجهزة والمقارنة التنفيذية (2026-12-27)

الحالة: **مفتوحة**. هذه متابعة [محرك Linux المستقل](SOVEREIGN-U6-NATIVE.md). الاختبارات الخارجية لا تدخل محرك طيف ولا تحل محله.

## ما نُفذ

- ذاكرة ترجمات page walks اختيارية، محدودة الحجم، تبطل عند كتابة CPU/DMA لصفحة جدول سبق ملاحظتها. لا ادعاء بأنها TLB زمني. فك RVC وbitmasks مخزنان مؤقتًا.
- وصول RV64 scalar غير محاذٍ إلى RAM، مع فحص الصفحتين قبل الكتابة وعدم السماح باستعماله مع MMIO أو atomics.
- سجلات قفل debug على ARM64 وإعداد أول comparator في وضع التعطيل؛ تفعيله غير مدعوم ويُرفض.
- VirtIO QueueReady=0 يوقف DMA والمُعالجة؛ تم اختباره؛ دعم config reads: MAC على net وسعة block، DMA cache/exclusive invalidation.
- `tools/native_guest.py`: يولّد ELF64 لمنصتي Linux، يتحقق من `getpid()==1`؛ يكتب nonce عبر `/dev/kmsg`، ينادي reboot؛ في وضع الأجهزة يركّب devtmpfs، يفتح /dev/vda مع O_DIRECT، يقرأ قطاعًا ويتحقق منه، يكتب قطاعًا آخر ويفرغه ويعيد قراءته، يفتح AF_PACKET على eth0 ويتبادل إطار Ethernet مع peer معزول. لا host syscall bridge.
- `tools/linux_native.py --devices` يقارن أيضًا القرص النهائي، عدد عمليات القراءة/الكتابة/flush، وإطار nonce واتجاهيه؛ لا نجاح من سجل نصي وحده.
- `tests/u6_closure_gate.py`: تحقق مستقل من الإيصالات والأرشيفات والسجل، مع بوابات مستقلة لـ PID1 وBlock وNet ولكل معمارية، وتصنيف خيارات الإقلاع غير العادية تشخيصية في جميع البوابات، ورمز 77 عند غياب الأدلة. ليست شهادة إنتاج ولا توقيعًا.

## النتائج المقاسة

| اختبار | نتيجة |
|---|---|
| QEMU RV64 user، 11.2.50 | 64/64 (ELF64 + native CPU) |
| QEMU A64 user، 2.11.1 | 64/64 (ELF64 + native CPU) |
| Tayf RV64 native، Linux 6.6.0، RAM 64 MiB | PID1 + Block + Ethernet + SBI shutdown، PASS |
| QEMU RV64 system، Linux 6.6.0، RAM 64 MiB | PID1 + O_DIRECT block read/write/fsync/re-read + Ethernet send/receive + إغلاق حقيقي، PASS |
| QEMU A64 system | لم ينفذ؛ لا binary مناسب |
| gem5 RV64/A64 | blocked؛ محاولة الحصول على artifact الرسمي فشلت |
| GPGPU-Sim | blocked؛ runtime وCUDA غير متاحين |
| اختبارات الانحدار | 135 Python + C/CLI، PASS |

المرجع QEMU يستخدم نفس ELF/CPIO ونفس صورة نواة RV64 والأقراص وnonce؛ اختلاف CPU model والـDTB يجعلها مطابقة وظيفية لا أداءً أو cycle accuracy. QEMU ARM user قديم، ولا يثبت ARM system. [QEMU user](u6-closure-evidence/qemu-user.json)، [QEMU system receipt](u6-closure-evidence/qemu-rv-devices.json)، [serial](u6-closure-evidence/qemu-rv-devices.log)، [external inputs](u6-closure-evidence/external-inputs.json)، [competitors](u6-closure-evidence/competitors.json)، [regressions](u6-closure-evidence/regressions.log).

## مشاهدات محرك طيف

- RV64: محاولة أولى واجهت kernel panic بسبب وصول scalar غير محاذٍ. بعد إصلاحه، اجتازت محاولة ثانية الموضع ووصلت إلى تهيئة VirtIO net بعد **60,000,000 خطوة**، لكنها لم تدخل U-mode أو PID1. [الإيصال](u6-closure-evidence/rv-run2.json)، [السجل](u6-closure-evidence/rv-run2.log).
- ARM64: بعد دعم OSDLR/OSLAR، وصلت النواة إلى اكتشاف debug comparators عند **10,836,801 خطوة** ثم توقفت عند DBGBCR0 غير المدعوم آنذاك؛ أضيف دعم تهيئة comparator المعطّل. [الإيصال](u6-closure-evidence/arm-run2.json)، [السجل](u6-closure-evidence/arm-run2.log).
- **RV64 native PID1 والإغلاق: PASS** في [محاولة 3](u6-closure-evidence/rv-run3.json): 84,401,466 خطوة، 78 خطوة U-mode، kernel Linux 6.6.0، /init نفذ getpid==1 ونجح في كتابة مرحلتي mount وblock على /dev/kmsg ثم فشل I/O على vda، ونادى reboot؛ النواة نفذت SBI legacy shutdown. [السجل الخام](u6-closure-evidence/rv-run3.log)، [البوابة المستقلة](u6-closure-evidence/gate.json). الإخفاق في test device لا يلغي إثبات PID1/الإغلاق، ولا يُحتسب نجاحًا للأجهزة.
- استُعيد إثبات PID1/RV shutdown في [محاولة مستقلة مع initcall_debug](u6-closure-evidence/rv-diagnostic1.json)، 92,565,648 خطوة و78 خطوة U-mode، نفس إخفاق القرص القديم. [السجل](u6-closure-evidence/rv-diagnostic1.log). هذه النواة لا تدعم initcall_blacklist لغياب CONFIG_KALLSYMS.
- ARM64 دون blacklist وصل حد 100,000,000 خطوة في تهيئة التعمية، بلا EL0 أو shutdown: [الإيصال](u6-closure-evidence/arm-run3.json)، [السجل](u6-closure-evidence/arm-run3.log). رُفع السقف القابل للضبط إلى 500 مليون خطوة دون أي تغيير افتراضي لدقة الساعة. المحاولات التشخيصية مع initcall_blacklist=jent_mod_init غير صالحة لشهادة إنتاج؛ بوابة الإغلاق تميّز diagnostic-pass عن PASS.
- ARM64 مع الأجهزة: [محاولة طبيعية](u6-closure-evidence/arm-devices1.json) انتهت عند 100 مليون خطوة دون EL0. في [محاولة تشخيصية](u6-closure-evidence/arm-devices2.json) ظهر vda بسعة 2048 قطاعًا ونفذت النواة قراءة Block واحدة وسُجّل تعريف Net، بلا device faults، لكن توقفت في crypto_algapi_init عند السقف نفسه، دون PID1 أو كتابة أو shutdown؛ [سجل gzip](u6-closure-evidence/arm-devices2.log.gz) يفك إلى السجل ذي البصمة المدرجة في الإيصال. ليست بوابة PASS.
- فُحص مصدر Linux v6.6: virtio_blk يملأ ioprio في رأس الطلب، وكان Block يرفض أي قيمة غير صفرية. أصبح الحقل hint غير ملزم لجدولة FIFO؛ أضيف regression لنمط ioprio class 2. إعادة الاختبار الفعلية [rv-devices2](u6-closure-evidence/rv-devices2.json) وصلت PID1 وvirtio block: read/write/fsync/re-read من Linux، 3 قراءات وكتابة واحدة وflush واحد؛ بصمة القرص النهائية تطابق QEMU (2bdd9267aa2d857f19e8a28a72c2d05508754f6940751e236f1695e7624d4eb0). بعد نجاح القرص وارتباط eth0 وقع kernel panic عند كتابة MMIO أثناء إرسال الشبكة، 84,242,432 خطوة و8,384 خطوة U-mode. هذه المحاولة لا تثبت إغلاقًا طبيعيًا ولا شبكة. [السجل الخام](u6-closure-evidence/rv-devices2.log).
- VirtIO Net الحديث: تجاهل حقل num_buffers الخاص بالاستقبال عند TX مع استمرار رفض offload غير المدعوم، ووضع num_buffers=1 في RX؛ اختبار انحدار ناجح. [إعادة الإقلاع الفعلية rv-devices3](u6-closure-evidence/rv-devices3.json) بعد الإصلاح: **PASS** في 84,080,043 خطوة، 8,908 خطوة U-mode؛ PID1 وBlock read/write/flush/re-read وEthernet TX/RX مع peer مطابق للـnonce؛ 3 read و1 write و1 flush، 1 TX و1 RX و1 peer match، disk SHA-256 مطابق للمرجع الخارجي، صفر device_faults، إغلاق SBI legacy طبيعي. [السجل الخام](u6-closure-evidence/rv-devices3.log). هذه بوابة وظيفية محدودة لنواة RV المثبتة، لا دعم شامل لجميع ضيوف Linux.
- نتيجة البوابة الحالية: PID1-RV وBlock-RV وNet-RV والاختبار الموحد RV وQEMU user وQEMU RV system PASS؛ PID1-ARM وARM devices لم تجتز حد الخطوات؛ أدلة منافسَي gem5 وGPGPU-Sim غير متوفرة. U6 مفتوحة.
- المقارنة من جديد شغلت نفس 128 ملف ELF عبر مسار ELF64 ومسار CPU native؛ يستخدم الأخير test-only syscall witness لتسجيل write/exit بعد استثناءات user، وليس نظام Linux ولا bridge يحل محله عند الإقلاع.
- برهان DB الحقيقي: تحققت بوابات PID1-RV وBlock-RV وNet-RV والاختبار الموحد في الإيصال نفسه، ومطابقة QEMU CPU وQEMU RV system device ثم استُخدم compiler seed المقفل وملفات DB المقفلة لكتابة وقراءة [snapshot](u6-closure-evidence/closure.bdb)، 9 عقد (بإضافة إثبات Net-RV وإثبات الأجهزة الموحد)، رفض digest مختلف. [الحزمة](u6-closure-evidence/ecosystem.json). native RV devices «صحيح» لهذه العينة؛ U6 كامل، ARM PID1 والإنتاج «مجهول».


## إعادة الإنتاج

ثبّت صور النواة وفق [المدخلات السابقة](u6-native-evidence/inputs.json). لا تُودع binary kernel أو المنافسين في طيف. شغّل من جذر المستودع:

```sh
export NONCE=1234567890abcdef1234567890abcdef
export RV_SHA=c7cb21efbf2810c8556cb055aa812807e82b2aaee76e5790f4b112ff1f9f9df5
export ARM_SHA=dbe1ff1bbc30e2771676a16a88eb397ad3e9884cba7c5b1db2bd576dc449fe40
make build/tayf-native-guest build/tayf-initramfs build/tayf-linux-plan BURHAN_SEED=/path/to/pinned/seed
python3 -m tools.linux_native --arch riscv64 --kernel "$RV_IMAGE" --kernel-sha256 "$RV_SHA" \
  --devices --ram-mib 64 --budget 100000000 --nonce "$NONCE" --progress --out build/rv-u6 \
  --cmdline 'console=hvc0 earlycon=sbi keep_bootcon loglevel=8 rdinit=/init panic=0 nokaslr maxcpus=1'
python3 -m tools.linux_native --arch aarch64 --kernel "$ARM_IMAGE" --kernel-sha256 "$ARM_SHA" \
  --devices --ram-mib 64 --budget 100000000 --nonce "$NONCE" --progress --out build/arm-u6 \
  --cmdline 'console=ttyAMA0 earlycon=pl011,mmio32,0x09000000 loglevel=8 rdinit=/init panic=0 nokaslr maxcpus=1'
PYTHONPATH=. python3 tests/differential_u6.py --require-qemu > build/qemu-user.json
python3 -m tools.linux_u6 --arch riscv64 --kernel "$RV_IMAGE" --kernel-sha256 "$RV_SHA" \
  --qemu "$QEMU_RV" --firmware "$OPENSBI" \
  --firmware-sha256 894e2aef99590fc07ec6c60ab00282b8bc5d5d5bb2a1d0c6ada0c52df24274c0 \
  --native-probe --ram-mib 64 --nonce "$NONCE" --out build/qemu-rv
PYTHONPATH=.:tests python3 tests/competitors_u6.py --require-all \
  --gem5-riscv64 "$GEM5_RV" --gem5-aarch64 "$GEM5_ARM" --gpgpu-app "$GPGPU_FIXTURE" > build/competitors.json
PYTHONPATH=. python3 tests/u6_closure_gate.py --nonce "$NONCE" \
  --native-rv build/rv-u6 --native-arm build/arm-u6 --qemu-user build/qemu-user.json \
  --qemu-system-rv build/qemu-rv --qemu-system-arm build/qemu-arm --competitors build/competitors.json
```

لإعادة إثبات برهان DB (تمرر مسارات محلية أصلية مثبتة، ولا ينشأ نجاح من غيابها):
```sh
make test-u6-closure-db BURHAN_SEED="$BURHAN_SEED" BDB_ROOT="$BDB_ROOT" \
  RV_BOOT=build/rv-u6 QEMU_USER=build/qemu-user.json \
  QEMU_RV_SYSTEM=build/qemu-rv U6_NONCE="$NONCE" EVIDENCE_OUT=build/u6-proof
```

GPGPU-Sim CUDA fixture: `tests/fixtures/u6-gpu.cu`. يتطلب تشغيلًا فعليًا داخل runtime الخاص بالمحاكي، لا تشغيل CUDA على GPU حقيقي ولا نصًا مصطنعًا. لا مقارنات زمنية أو شهادة إنتاج. لا دمج main.

## متابعة 2026-12-28

[التقرير والأدلة الجديدة](SOVEREIGN-U6-ARM-ADVANCE.md#الإنجاز-kata-linux-arm64-إلى-pid1-والإغلاق-القياسي): تحقق PID1 وإغلاق PSCI لنواة Kata ARM64 دون blacklist أو QEMU. بوابة PID1 المستقلة قبلت التشغيل القياسي، لكن بوابة الأجهزة لم تقبله. أُصلح ABI في مولد المسبار، ويجب أن يكتمل اختبار Block/Net من تشغيل جديد بالمدخلات المصححة. لا تزال U6 مفتوحة.
