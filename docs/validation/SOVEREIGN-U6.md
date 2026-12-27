# U6 — سجل التحقق الفعلي (2026-12-27)

**تحديث:** السجل التالي تاريخي للدفعة السابقة؛ [نتائج النواتين الحقيقيتين على محرك طيف والمطابقة الخارجية](SOVEREIGN-U6-NATIVE.md).

البيئة Linux x86-64، GCC، Python وNode 24. غياب QEMU system/user، gem5، GPGPU-Sim، cross compilers، /dev/kvm ونواتي Linux. لم تُطلق خدمات مدفوعة، ولم يُدمج main. نتائج blocked ليست PASS.

## الاختبارات المحلية
`make test`: **113 اختبار Python** (103 U5 + 10 U6)، واختبارات C/CLI، بلا تراجع. وتشمل 128 حالة واصفات block تالفة داخل اختبار fuzz واحد (حلقة/alias/out-of-bounds/flags)، رفضها قبل أي تغيير في القرص أو used index. اختبار كتابة RO يرفض الكتابة؛ حلقة الشبكة المعطوبة في المستقبل ترفع DEVICE_NEEDS_RESET في الجهاز المستقبل دون إفساد عملية إرسال الجهاز الآخر.

[workload.json](u6-evidence/workload.json) من التنفيذ المباشر:
- RV64 وARM64: 32 خطوة لكل جهاز، كتابة وقراءة 512 بايت وFLUSH ورفض قطاع خارج السعة. SHA256 للقطاع في التقرير. تعليمات LW/SW وLDR/STR حقيقية تستدعي MMIO؛ المضيف يعدّ حلقات واصفات الاختبار. PLIC: الأولوية/claim/complete، تسليم SEIP من سياق S ثم SRET.
- تبادل إطاري Ethernet يحتويان IPv4/IPv6 ICMP مع checksum صحيح بين آلتي RV64 وARM64 وبـRAM مستقلة. 140 بايت على وصلة محلية، 29 خطوة CPU لكل طرف. لا IP stack ضيف ولا خروج للشبكة.
- PTX: 8 lanes، 108 lane steps، 6 جولات PC مختلفة، 8 كتابة/8 قراءة shared memory وحاجز واحد؛ المخرجات [20,21,22,23,114,115,116,117]. رفض فرع إلى label مفقودة وحاجز divergent.
- Ethos-U55: خمس هندسات MaxPool2D NHWC UINT8، **876/876** قيمة مطابقة لحساب مرجعي مستقل، 3531 قراءة نافذة منطقية. رفض region غير كافية قبل أي تغيير في Fabric. لا convolution أو timing.

## إثبات مرتبط بالمنظومة
[ecosystem.json](u6-evidence/ecosystem.json) و[u6.bdb](u6-evidence/u6.bdb) هما سجل بوابة U6 الموحدة، وليست إعادة عرض U4. 
- رُكن K2: 9 صور مبنية من المصدر المقفل بنفس البصمات، 3 مدققات أصلية. جلسة DAP بـمِرصاد الأصلي على الآلة الحية، خطوتا تنفيذ ثم continue إلى halt؛ رقيم حصل على خمسة أحداث عبر HTTP محلي مصادق، بينها workload U6، ومرّت محدداته الأصلية. رفض GET دون الرمز 403.
- إكسير Q8: ناتج PTX لـ33x65 مطابق لمرجع برهان الأصلي native ولثلاث وحدات Wasm مستقلّة (11 صفًا لكل وحدة) مترجمة بالبذرة الأصلية وعاملة داخل معزل، **33/33**. تحقق run/verify لبصمات المخرجات والإيصالات، ورفض تعديل stdout. كل shard ضمن سياسة معزل الأصلية بلا تخفيفها.
- سجل [المحاولة غير الناجحة](u6-evidence/mazal-full-budget-miss.json): تشغيل الوحدة غير المقسمة أنتج 21 صفًا ثم exit 152، حد CPU؛ جرى استخدام sharding بدلاً من تعطيل السياسة. لا نسبة تسريع أو ادعاء معيار الألماس.
- Burhan-DB L0: 5 عقد، استنتاج «صحيح» محليًا، و«مجهول» لاعتماد الإنتاج. إعادة فتح snapshot والتحقق من digest المتكامل ثم رفض digest مخالف. لا توقيع/اعتماد طرف ثالث.

## المطابقة
[المقارنة الثنائية](u6-evidence/differential.json): 64 ELF64 لكل ISA، أي 128/128 مقابل مرجع حساب مستقل (نتائج 64-bit في stdout وexit code). تظل نتائج QEMU user **blocked: 0**، لا نتائج مقدَّرة.
[gem5 وGPGPU-Sim](u6-evidence/competitors.json): fixtures وأدوات مقارنة جاهزة، **blocked** لغياب الأدوات. لم تُنفّذ أي مقارنة أداء أو ادعاء تفوق.

## Linux
[RV64](u6-evidence/linux-riscv64.json) | [ARM64](u6-evidence/linux-aarch64.json) — كلاهما **blocked: QEMU executable unavailable**؛ exit 77. تم بناء Linux PID1 fixture بـGCC x86-64 للتحقق من البناء فقط، واختبار socketpair peer منفصلًا. لم يُبنَ cross ELF أو يُشغّل kernel، ولم يُعد اعتماد بوابة KVM الأصلية. حتى نجاح مسار QEMU لاحقًا يُثبت backend خارجيًا، لا محاكي CPU/device المستقل. راجع [نطاق U6](../SOVEREIGN-U6.md).
