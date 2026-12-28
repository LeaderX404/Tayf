# U5 — سجل التحقق (2026-12-27)

البيئة Linux x86-64، Python، C، Node 24، مترجم برهان المثبّت. اختبار وظيفي دون GPU/NPU/ARM64 تجاري أو اعتماد عتادي. لم يُدمج الفرع مع main.

## رُكن K2 من المصدر الأصلي
المصدر `446f5852a43443fbe21ea360aee68b5d60eb15c1`؛ seed برهان SHA256 `16d627c60867ff7ec81e03c5dedc99fb6000cf25a22d0ee1bfc8cb3b3978dcae`. أعيد فحص وبناء صور 1MiB التسع من مصادر رُكن عبر مترجم برهان؛ تطابقت جميع hashes مع الشواهد المقفلة. اجتازت السجلات مدققات رُكن الأصلية الثلاثة.

| الصورة | الخطوات المنطقية | IRQ0 من Ring 3 | النتيجة |
|---|---:|---:|---|
| K2.1 fault | 4,942 | 0 | fault isolation |
| K2.1 normal | 4,865 | 0 | K2 PASS |
| K2.1 alt | 4,825 | 0 | البرنامج البديل |
| K2.1 bad | 556 | 0 | IMAGE REJECTED |
| K2.2 switch | 5,807 | 0 | تبديل تعاوني |
| K2.2 early | 5,250 | 0 | خروج مبكر |
| K2.2 schedule-fault | 5,884 | 0 | fault أثناء الجدولة |
| K2.3 timer | 40,007,080 | 52 | forced switching، exact context |
| K2.3 control | 40,005,626 | 0 | لا تبديل قسري |

العد يشمل عمليات trap وعناصر حلقة DEC/JNZ المختصرة؛ ليس عدد تعليمات مضيف أو benchmark. أظهر timer ترتيب P1 BUSY START → P2 TIMER RAN → P2 DONE → P2 EXIT 0 → P1 BUSY DONE → P1 EXIT 0 → K2 SCHEDULE PASS، بينما أكمل P1 قبل بدء P2 في control. الصورة الفاسدة توقفت قبل Ring3. انظر [التقرير الكامل](u5-evidence/k2.json).

## معماريات وأجهزة
`make test`: **103 اختبار Python** (95 سابقة + 8 U5) واختبارات C/CLI. U5: Sv39/MRET/SRET/ECALL/A/D ورفض الوصول، ELF64 فعليًا يكتب U5 وينهي بحالة 7 على RV64 وA64، رفض W+X، VirtIO-MMIO على تعليمات SW/LW وSTR/LDR لكل منهما ونقل frame ثم IRQ acknowledgment ورفض descriptor cycle، ARM GICv2 IRQ وERET، PIT وscalar/batch equivalence، PTX/DMA وصلاحيات الناقل. لا يعبّر ذلك عن تغطية ISA كاملة.

## إكسير وGPU/NPU
[دليل Q8](u5-evidence/accelerators.json): مدخل إكسير من صيغة gemv_bench المثبّتة في U3. أوامر Ethos-U55 الفعلية نقلت 2,160 بايتًا (2,145 وزنًا و15 padding)، ثم فسر طيف نص PTX الفعلي لـ33 lane، 399 تعليمة لكل lane، 4,290 قراءة و33 كتابة، **33/33** accumulator مطابق لمخرجات مرجع برهان Q8 المستقل. Ethos-U55 هنا DMA فقط، لا حساب NPU للـGEMV. [Q1 regression](u5-evidence/q1-regression.json): 6/6 مجموعات و3/3 صفوف؛ خطأ مطلق أقصى 1.7285347042594879e-09.

## ربط حي لا replay
[دليل live](u5-evidence/live.json): عميل برهان يستخدم ملف بروتوكول مِرصاد الأصلي المثبّت، يرسل next مرتين ثم continue؛ EIP 31744 → 31745 → 31750، steps 0 → 1 → 2 → 4865، CR3 النهائي 69632، halt حقيقي وK2 PASS من COM1. رقيم: GET مصادق قبل وبعد التشغيل، رفض بلا رمز (403)، فحص محددات رقيم الأصلية لجدول الأحداث الأربعة. لم تُشغّل واجهة رقيم الإنتاجية، ولم يُنشر API خارجيًا.

[تراجع المنظومة U4](u5-evidence/u4-regression.json): بوابة Burhan-DB L0، Mazal run/verify، Mirsad replay، Raqim selectors وK1 الأصلي نجحت عقب تعديلات U5. هذه الأدلة القديمة أعيد تنفيذها؛ لا ندّعي تخزين K2 في قاعدة الإنتاج أو تشغيل كل U5 داخل معزل.

## لا اعتماد إنتاجي
لا Linux guest جديد، لا GPU SASS أو Ethos MAC، لا مقياس دورة/أداء أو Diamond، لا اختبار ARM64 KVM على عتاد فعلي ولا نسبة سبق تاريخية. راجع [نطاق U5](../SOVEREIGN-U5.md).
