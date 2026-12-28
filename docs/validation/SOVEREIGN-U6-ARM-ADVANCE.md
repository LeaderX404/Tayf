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
