# U6 — توسعة ARM64 وترقية نقطة الحفظ (2026-12-28)

هذه أدلة محدودة قابلة لإعادة الإنتاج، لا شهادة إنتاج أو ادعاء أن U6 اكتملت.

## تغييرات المحرك

- الإزاحات الحسابية والمنطقية: احسب المسار المختار فقط، مع الحفاظ على عرض السجل والأعلام. لا تغيير للساعة الافتراضية أو عدد الخطوات.
- GICv2: اختيار المعلق بالأولوية الفعلية وبأقل رقم عند التعادل، مع حفظ قناع الأولويات والمقاطعات النشطة. اختبار عشوائي مقابل الصيغة المرجعية.
- PAuth HINT عند غياب ميزة PAuth المعلنة: يعاملها المعالج كـNOP دون ادعاء دعم توقيع أو مصادقة المؤشرات. SEV/SEVL في النموذج الوظيفي أحادي المعالج، دون نموذج انتظار زمني. لا يطبق ذلك على RETAA أو التعليمات التي تتطلب المصادقة الفعلية.
- اختبارات الشفرة المرجعية: 142 اختبار Python مع C/CLI؛ 1,295 تطابق من 1,295 مع Unicorn للـA64 scalar subset (تتضمن 15 حالة HINT/Event)، و128/128 QEMU user على RV64/A64. لا تستعمل طيف هذه المراجع وقت التشغيل.
- لا تغيير لقيد رفض لقطات المحرك الآخر من CLI. اختبار `tests/native_checkpoint_upgrade.py` محلي صريح: يشغل نسختين محددتين موثوقتين من المصدر، يفحص بصمة المصدر وملف الحفظ والمدخلات، ويقارن RAM والقرص والحالة والإيصال والسجل كاملاً عند حد متفق عليه. ينشر لقطة جديدة ببصمة المحرك الجديد فقط عند التطابق. لا يبرهن تكافؤ المحركين لكل البرامج، ولا يجوز اعتباره ترخيصًا عامًا لتجاوز البصمة.

## أدلة قياس فعلية

| الاختبار | النتيجة |
|---|---|
| Kata Linux 6.18.62، تشغيل جديد 10,000,000 خطوة | حالة RAM/قرص/معالج/مشغّل وإيصال وسجل مطابقة للمرجع، باستثناء بصمة المحرك |
| ترقية لقطة Kata من 100,000,000 إلى 101,000,000 | تطابق كامل، 0 EL0 |
| زمن CPU لمليون خطوة مع حفظ اللقطة، عينة واحدة | 9.717519455 ث مقابل 7.159258681 ث (1.357×)؛ لا تعميم ولا مقارنة أداء منافسين |
| ترقية المحرك بعد توسعة HINT من 150,000,000 إلى 151,000,000 | تطابق كامل، 0 EL0 |
| محاولة استعادة لقطة محرك سابق مباشرة عبر CLI | رفض صحيح: checkpoint boot identity mismatch |
| Burhan DB | سجل خمس عقد للترقية الأولى؛ إعادة القراءة ورفض digest مخالف؛ PID1-ARM/U6/الإنتاج مجهول |

[تطابق تشغيل جديد](u6-arm-advance-evidence/fresh-equivalence.json) · [ترقية 101M](u6-arm-advance-evidence/upgrade-101m.json) · [ترقية 151M](u6-arm-advance-evidence/upgrade-151m.json) · [برهان DB](u6-arm-advance-evidence/ecosystem-upgrade.json) · [Unicorn](u6-arm-advance-evidence/unicorn.json) · [QEMU user](u6-arm-advance-evidence/qemu-user.json) · [اختبارات](u6-arm-advance-evidence/regressions.log).

## النواة الثانية

نواة Nerves (Linux 6.18.66، بدون blacklist) من [حزمة البناء](https://github.com/nerves-project/nerves_system_qemu_aarch64/actions/runs/50423347041) برقم artifact 17283111129. طابقت بصمة SHA-256 المنشورة للحزمة المحلية: `9a475aff6c10d01425d63b83792eab7e0a48bacae2a1bf2cb68467eaf1eb5027`. صورة Image مثبتة بالبصمة `5abfbddeb0017037ff50e772ca0b835bcc2d6ddb74c2b1fe5ad379c9d7cc3053`. [المدخلات](u6-arm-advance-evidence/nerves-input.json). ظهرت تعليمات PACIASP ثم SEVL غير المدعومة في محاولتين قبل التوسعة، [1](u6-arm-advance-evidence/nerves-attempt1.json) و[2](u6-arm-advance-evidence/nerves-attempt2.json). لم نغير صورة Linux أو نتجاوز تعليمات النواة.

## إعادة التنفيذ

```sh
# مرجع المصدر السابق يجب أن يكون نسخة محلية موثوقة ومطابقة لبصمة اللقطة.
make test
make test-native-hotpaths-real REFERENCE_BOOT=build/reference-10m OPTIMIZED_BOOT=build/optimized-10m
make test-native-upgrade REFERENCE_ENGINE=/path/to/reference-source \
    SOURCE_CHECKPOINT=/path/to/reference/checkpoint.zip ARM_IMAGE=/path/to/pinned/Image \
    REFERENCE_FINGERPRINT=EXPECTED_OLD_SHA256 UPGRADE_DELTA=1000000 UPGRADE_OUT=build/qualified
make test-native-upgrade-db UPGRADE_OUT=build/qualified BURHAN_SEED=/path/to/seed \
    BDB_ROOT=/path/to/pinned/Burhan-DB EVIDENCE_OUT=build/upgrade-proof
# ثم استعد checkpoint.zip المؤهلة عبر CLI المعتاد بنفس nonce وcmdline والذاكرة والصورة.
```

لا تُرفع صور نواة Linux أو اللقطات RAM أو حزم الطرف الثالث إلى Git؛ البصمات والإيصالات فقط. gem5 وGPGPU-Sim وQEMU system ARM غير متاحة محليًا؛ لا تُحسب نتائجها PASS. 

## رصد فعلي أثناء التشغيل (ليس إيصال إغلاق)

- Kata العادية: عند لقطة 170,000,000 خطوة، اجتازت `jent_mod_init` بنجاح (returned 0)، واكتشف Linux ناقلي VirtIO MMIO. قراءة Block واحدة داخل النواة، لا كتابة أو flush أو RX/TX؛ 0 EL0. [الرصد](u6-arm-advance-evidence/kata-normal-progress.json).
- Nerves العادية: حفظت 30,000,000 خطوة مع التوسعة الجديدة، 0 EL0 عند تلك اللقطة. [الرصد](u6-arm-advance-evidence/nerves-normal-progress.json).
- Kata التشخيصية: `initcall_blacklist=jent_mod_init` صريح، لقطة 100,000,000 خطوة، 0 EL0. لا تدخل في اعتماد الإقلاع القياسي. [الرصد](u6-arm-advance-evidence/kata-diagnostic-progress.json).
- `tests/native_checkpoint_observation.py` يقرأ اللقطة المفتوحة نفسها ويفحص بصمات metadata وRAM والقرص ويصدر عدادات وبصمات، دون نشر صور RAM أو البيانات الخام.

## الإنجاز: Kata Linux ARM64 إلى PID1 والإغلاق القياسي

**2026-12-28 — PASS محدود ببوابة PID1 والإغلاق؛ لا يزال U6 مفتوحًا.** صورة Kata Linux 6.18.62 المثبتة بالبصمة `dbe1ff1bbc30e2771676a16a88eb397ad3e9884cba7c5b1db2bd576dc449fe40`، RAM 64 MiB، نواة بدون أي blacklist، مع `initcall_debug` للرصد فقط. محرك طيف البرمجي المستقل، دون تنفيذ QEMU أو KVM في الضيف.

- أتم `jent_mod_init` بنجاح، ثم `Run /init as init process`. مسبار ELF64 يختبر `getpid()==1` قبل طباعة `TAYF_DEVICE_STAGE mount`.
- **240,333,823 خطوة**، منها 79 خطوة EL0، علامة PID1 واحدة، ثم `reboot: Power down` وPSCI `SYSTEM_OFF`. بوابة PID1 المستقلة: PASS.
- **إيصال الأجهزة الكامل failed**: مسبار الضيف طبع `TAYF_NATIVE_FAIL` عند مرحلة block، وطلب إغلاقًا طبيعيًا. عدادات القرص: قراءة واحدة للنواة، صفر كتابة وflush؛ الشبكة صفر RX/TX. لا إثبات لنجاح VirtIO من مساحة المستخدم على ARM64 بعد.
- مسار تشخيصي منفصل مع `initcall_blacklist=jent_mod_init`: 136,052,722 خطوة، 79 EL0، PSCI. تصنيفه diagnostic-pass فقط، ولا يدخل في اعتماد الإقلاع القياسي.
- تأهيل النقطة الأخيرة 240M→240.05M قارن RAM والقرص والحالة والسجل والإيصال في محركين، ثم استؤنف التشغيل القياسي. بصمة المحرك في التأهيل `b7e8ce637175bc5dc0b4bec02dae2b4b0a8db19dbe32e332ad6203004887a2bb`.

[إيصال القياسي](u6-arm-advance-evidence/kata-standard-pid1.json) · [سجله الخام gzip](u6-arm-advance-evidence/kata-standard-pid1.log.gz) · [البوابة](u6-arm-advance-evidence/kata-historical-pid1-gate.json) · [التشخيصي](u6-arm-advance-evidence/kata-diagnostic-pid1.json) · [تأهيل 240M](u6-arm-advance-evidence/upgrade-240m.json). بصمة السجل بعد فك gzip مطابقة للإيصال.

### إصلاح السبب المرصود في مسبار الضيف

تعليمة CSDB (`0xd503229f`) كانت توقف التنفيذ عند دخول EL0؛ أضيفت دلالة HINT للمحرك الوظيفي غير المضاربي. لا يَدّعي ذلك محاكاة تأثيرات المضاربة الميكرو-معمارية. بعد ذلك ظهر إخفاق مختلف: قيمة O_DIRECT في ARM64 هي 0200000 (0x10000)، بينما RV64 يستخدم 00040000 (0x4000). القيمة القديمة على ARM64 تعني O_DIRECTORY. راجع [Linux arm64 UAPI](https://github.com/torvalds/linux/blob/v6.18/arch/arm64/include/uapi/asm/fcntl.h). أُصلح مولد ELF بحيث يستعمل القيمة الصحيحة لكل معمارية، دون إزالة O_DIRECT أو تخفيف اختبار القرص.

[اختبار ABI فعلي](u6-arm-advance-evidence/guest-abi.json): mini-ELF عبر QEMU user، كلا الفتحين الصحيحين exit=0 وكلا القيمتين المتبادلتين exit=1. لا يمثّل اختبارًا لنقل VirtIO. المدخلات تغيّرت، ولذلك لم تُزرع بايتات ELF الجديدة في ذاكرة لقطة قديمة؛ بدأ تشغيل قياسي جديد ببصمة المحرك `f50c4de5f710be85273677e36db57902e93a2246d62ae956f08cc9179c532e95`. [نقطة رصد 30M](u6-arm-advance-evidence/kata-corrected-probe-progress.json) ليست إيصال إغلاق.

إعادة التحقق من الدليل التاريخي: في نسخة مصدر مؤقتة منفصلة فقط، طبّق [رقعة الإرجاع للمسبار القديم](u6-arm-advance-evidence/historical-probe.reverse.patch)، أعد توليد initramfs من `tools.native_guest` بنفس المعمارية وnonce والأجهزة، وقارن SHA-256 مع الإيصال؛ فك gzip إلى serial.log ثم نفّذ `pid1_receipt` من `tests/u6_closure_gate.py` على الدليل. تم تنفيذ البوابة بهذا المصدر القديم بالفعل. SHA-256 لملف المسبار التاريخي `2f7e64734ee753614d0749082c4a051c0731aca55c5930ace5cdd1be4a2e215c`. لا تطبق الرقعة على فرع الإنتاج؛ لا تعتمد بوابات الأجهزة الحالية على المسبار القديم.

### النواة الثانية والتكامل الحي

- Nerves 6.18.66: تجاوزت PACIASP وSEVL، اكتشفت vda عبر virtio_blk، ثم توقفت عند 75,141,120 خطوة بسبب VFS unable to mount root fs، 0 EL0. [إيصال الفشل](u6-arm-advance-evidence/nerves-attempt3.json)، [السجل](u6-arm-advance-evidence/nerves-attempt3.log.gz). لا ادعاء PID1 للنواة الثانية.
- مِرصاد وبرنامج محدد رقيم الحقيقي: عقد عقدة نقطة حفظ Kata 213,000,000→213,000,002، تحقق من العداد وPC بعرض 64 بت دون فقد precision، رفض طلب غير مصرح به 403، حد UART 256 بايت. [Kata](u6-arm-advance-evidence/kata-checkpoint-live.json)، [Nerves](u6-arm-advance-evidence/nerves-checkpoint-live.json). جلسة محلية معزولة على نسخة قابلة للاستعادة لا خدمة إنتاج أو اتصال دائم.
- إكسير: حمل Q8 عبر PTX/Ethos-U55، 33/33 صفًا مطابقًا لمرجع برهان المستقل، [النتيجة](u6-arm-advance-evidence/iksir-ptx-ethos-q8.json). ليس قياس GPU/NPU زمنيا ولا توافقًا كاملاً.
- 1,296/1,296 حالة A64 scalar مقابل Unicorn ([النتيجة](u6-arm-advance-evidence/unicorn-csdb.json))، و144 اختبار Python بالإضافة إلى C/CLI ([السجل](u6-arm-advance-evidence/regressions-final.log))؛ نجاح QEMU user السابق 128/128. gem5/GPGPU-Sim وQEMU system ARM غير متاحة للتحقق التنفيذي هنا.
- برهان DB: سجل الترقية السابق حصراً؛ لا يشهد السجل القديم بإغلاق U6 أو نتيجة PID1 الجديدة.

**بوابة الإغلاق:** RV64 PID1+Block+Net+shutdown مثبت سابقًا، ARM64 PID1+shutdown مثبت تاريخيًا بالمسبار السابق، ARM64 Block/Net غير مثبتين، التشغيل المصحح جارٍ عند الرصد، ومقارنة QEMU ARM system/gem5/GPGPU-Sim مفتوحة. لا اعتماد إنتاجي كامل أو ادعاء تفوق عالمي من هذه النتائج.
