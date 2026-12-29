# U6 — استئناف محرك Linux المستقل (2026-12-28)

**U6 ما زالت مفتوحة.** أُضيفت نقطة حفظ حتمية لتمكين تشغيل Linux طويل المدة دون إعادة المسار كله عند انقطاع الجلسة. ليست شهادة إنتاج ولا تغييرًا لبوابات PID1 والأجهزة.

## التنفيذ

- `universal/native_checkpoint.py`: أرشيف ZIP محلي محدود، بيانات JSON صريحة، RAM وقرص؛ لا pickle ولا تنفيذ شيفرة من اللقطة.
- تحفظ اللقطة حالة CPU وسجلات النظام والامتياز، RAM، حجز العمليات الحصرية، سجل الاستثناءات، UART، GIC/PLIC، VirtIO split-ring وحالة القرص والإطارات، عدادات الدليل وسجل خطوات المشغّل. ذاكرة ترجمات page walks مشتقة وتُبنى مجددًا بعد الاستئناف.
- تستبدل اللقطة ذريًا عند حدود الخطوات، وتُحفظ أيضًا عند بلوغ سقف الخطوات. ترفض الاستعادة إذا اختلفت النواة أو initramfs أو DTB أو nonce أو إعداد الذاكرة أو بصمة مصدر المحرك أو طوبولوجيا الأجهزة. لا استعادة عبر نسخة محرك مختلفة.
- SHA-256 للبيانات والذاكرة والقرص، مع حدود أحجام وفحص الملفات؛ هذه سلامة بيانات محلية وليست توقيعًا أو اعتمادًا أمنيًا. اللقطات تحمل RAM الضيف وقد تكون حساسة، فلا تُرفع إلى المستودع. يُقبل فقط طرف Ethernet المعزول ذو RAM ثابتة فارغة دون DMA نشط.
- استئناف العداد من نفس الموضع وحساب خطوات مساحة المستخدم المكتملة فقط، بلا احتساب خطوة لم تنفذ بسبب السقف.

## قياس حقيقي

نواة ARM64 Linux 6.18.62-216 مثبتة بالبصمة
`dbe1ff1bbc30e2771676a16a88eb397ad3e9884cba7c5b1db2bd576dc449fe40`.
ذاكرة 64 MiB، CPU واحد، أجهزة VirtIO Block/Net مفعلة، لا QEMU داخل طيف، لا blacklist ولا تعطيل اختبارات التعمية.

| التشغيل | النتيجة |
|---|---|
| أول جزء: 5,000,000 خطوة | نقطة حفظ فعلية، سقف الخطوات |
| استئناف من 5,000,000 إلى 10,000,000 | سقف الخطوات |
| تشغيل مستقل متصل إلى 10,000,000 | سقف الخطوات |
| مقارنة حالة الآلة والمشغّل والقرص وRAM والسجل | **PASS: تطابق تام** |

- بصمة RAM النهائية: `476f4ffdbd33273190881f14bdde87715bf92adf2ee999f8b113e786056fea62`.
- بصمة حالة الآلة الكاملة: `a9ad0314b7711ec9015409e51f2b727f7f804517eff239a8acac3743eb88addb`.
- سجل Linux: 9,888 بايت؛ PC = `0xffff800080708b38`؛ **0 EL0**. النواة لم تصل PID1 في هذه العينة.
- بوابة المطابقة `tests/native_checkpoint_gate.py` تقارن الإيصال الكامل (باستثناء تعيين أصل الاستئناف)، حالة الآلة، RAM، القرص، سجل UART، بصمة ملف أصل الاستئناف. لا تعد سقف الخطوات نجاح إقلاع.
- 139 Python + C/CLI PASS بما فيها 4 اختبارات نقاط الحفظ (RV/A64، فساد عضو RAM رغم CRC صحيح، اختلاف المدخلات والسقف، رفض الضيف المتوقف).
- برهان DB الفعلي بسجل 5 عقد، إعادة فتح ورفض digest مخالف. حكم الاستئناف «صحيح»، PID1-ARM وU6 والإنتاج «مجهول».
- أُعيد تشغيل مقارنة QEMU user: 128/128 (64 لكل ISA)، وتشغيل QEMU system RV64 بالـprobe نفسه: PID1 + block/net + shutdown PASS. QEMU ARM system وgem5 وGPGPU-Sim لا تزال غير منفذة. لا ادعاء أداء أو دعم كامل.
- بدأ تشغيل ARM64 طويل بدون blacklist بسقف 500 مليون خطوة، وفيه تُشغّل التعمية فعلًا. وأُطلق استئناف من 10 ملايين خطوة مع حفظ كل 10 ملايين. لا نتيجة نجاح نهائية لهذه المحاولات في هذا التقرير.

[الإثبات المقاس](u6-checkpoint-evidence/arm-equivalence.json) · [الإيصال الأول](u6-checkpoint-evidence/arm-split-5m.json) · [المستأنف](u6-checkpoint-evidence/arm-resumed-10m.json) · [المتصل](u6-checkpoint-evidence/arm-direct-10m.json) · [السجل](u6-checkpoint-evidence/arm-10m.log) · [برهان DB](u6-checkpoint-evidence/ecosystem.json) · [الانحدار](u6-checkpoint-evidence/regressions.log) · [QEMU user](u6-checkpoint-evidence/qemu-user.json) · [QEMU RV system](u6-checkpoint-evidence/qemu-rv-system.json).

## إعادة الإنتاج

من جذر المستودع، وفّر الصورة المثبتة محليًا وحدد `ARM_IMAGE`. استخدم نفس nonce وإعدادات الذاكرة والـcmdline. لا تُودع الصور أو اللقطات في Git.

```sh
export NONCE=1234567890abcdef1234567890abcdef
export ARM_SHA=dbe1ff1bbc30e2771676a16a88eb397ad3e9884cba7c5b1db2bd576dc449fe40
export CMDLINE='console=ttyAMA0 earlycon=pl011,mmio32,0x09000000 loglevel=8 rdinit=/init panic=0 nokaslr maxcpus=1 initcall_debug'
# الأوامر التالية تتوقف عند الميزانية المقصودة برمز 1؛ لا تعتبرها بوابة إقلاع.
make build/tayf-native-guest build/tayf-initramfs build/tayf-linux-plan BURHAN_SEED=/path/to/pinned/seed
python3 -m tools.linux_native --arch aarch64 --kernel "$ARM_IMAGE" --kernel-sha256 "$ARM_SHA" \
  --devices --ram-mib 64 --nonce "$NONCE" --cmdline "$CMDLINE" \
  --budget 5000000 --checkpoint-every 5000000 --out build/arm-first
python3 -m tools.linux_native --arch aarch64 --kernel "$ARM_IMAGE" --kernel-sha256 "$ARM_SHA" \
  --devices --ram-mib 64 --nonce "$NONCE" --cmdline "$CMDLINE" \
  --budget 10000000 --checkpoint-every 5000000 --resume build/arm-first/checkpoint.zip --out build/arm-resumed
python3 -m tools.linux_native --arch aarch64 --kernel "$ARM_IMAGE" --kernel-sha256 "$ARM_SHA" \
  --devices --ram-mib 64 --nonce "$NONCE" --cmdline "$CMDLINE" \
  --budget 10000000 --checkpoint-every 10000000 --out build/arm-direct
make test-native-checkpoint-real FIRST_BOOT=build/arm-first RESUMED_BOOT=build/arm-resumed DIRECT_BOOT=build/arm-direct
make test-native-checkpoint-db FIRST_BOOT=build/arm-first RESUMED_BOOT=build/arm-resumed DIRECT_BOOT=build/arm-direct \
  BURHAN_SEED="$BURHAN_SEED" BDB_ROOT="$BDB_ROOT" EVIDENCE_OUT=build/checkpoint-proof
# متابعة من اللقطة الفعلية، بميزانية تراكمية أعلى:
python3 -m tools.linux_native --arch aarch64 --kernel "$ARM_IMAGE" --kernel-sha256 "$ARM_SHA" \
  --devices --ram-mib 64 --nonce "$NONCE" --cmdline "$CMDLINE" --progress \
  --budget 500000000 --checkpoint-every 10000000 --resume build/arm-resumed/checkpoint.zip --out build/arm-continue
```
