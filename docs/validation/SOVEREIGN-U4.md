# U4 — سجل التحقق المنفذ (2026-12-27)

البيئة: Linux x86-64، Python 3، Node 24، مترجم برهان المثبّت. لا QEMU وقت التنفيذ، لا جهاز ARM64 أو GPU/NPU تجاري؛ لا اعتماد إنتاجي.

## بوابات التراجع

- `make test`: **95 اختبار Python** + C/CLI السابقة.
- U0 Burhan 100/100؛ RV32I Burhan corpus 12/12 وALU 100/100.
- U3 K0 وQ8: 231 تعليمة؛ GPU/NPU كل منهما 33/33 صفًا مع برهان.
- U4: 8 اختبارات IA-32، 8 اختبارات نظم ISA، 6 اختبارات ناقل/مسرّعات. هذه اختبارات منتقاة وليست conformance suites.
- `make test-q1-burhan`: 6/6 مجموعات sign-dot، 3/3 صفوف scaled output، 24 popcount؛ أكبر فرق مطلق عن المرجع الكسري 1.7285347042594879e-09.

## رُكن K1 الفعلي

| | fault | normal |
| --- | ---: | ---: |
| صورة BIOS | 1 MiB | 1 MiB |
| تعليمات/عمليات trap المحتسبة | 4924 | 4847 |
| عناصر السلاسل المنفذة (بما فيها LODSB) | 11497 | 11489 |
| CR0 | 0x80010011 | 0x80010011 |
| تغييرات CR3 | 0x10000 → 0x11000 | 0x10000 → 0x11000 |
| #PF من Ring 3 | 1 (CR2=0x402000, error=4) | 0 |
| INT 0x80 | 3 | 4 |
| صفحة P1/P2 فعليًا | 123 / 0 | 123 / 0 |
| مدقق رُكن الأصلي | PASS | PASS |

```
RUKN K1 PM32
P1 RING3
P1 PAGE FAULT
P2 RING3 PRIVATE
P2 EXIT 0; K1 PASS
```

في مسار normal بدلا من السطر الثالث: `P1 EXIT 0`. سجلات serial كاملة بالـhex في [k1.json](u4-evidence/k1.json). تم رفض نسخة معدلة من الصورة تجعل P2 تشارك صفحة P1؛ لم تظهر علامة P2 PRIVATE ولا K1 PASS.

| الصورة | SHA256 |
| --- | --- |
| fault | 984bc7515de4089e18cb7f7daf1e165c4354d6440535c1fe58cc7b46e4aa3304 |
| normal | 3b1b1adffef61abbde979f73bfab1dde21155269f346dfc54741af68912f4297 |

## أدلة المنظومة الفعلية

- [k1.json](u4-evidence/k1.json): تقرير canonical، SHA256 `ce8247371ba665c289029ed84df844b7f9a071306c47ee9c3ef91a99fd2a5b56`.
- [k1.bdb](u4-evidence/k1.bdb): لقطة Burhan-DB الفعلية، SHA256 `7ffe9c6710af2666f9e7a459bb9fe3b96fa6d07dee441371898f5641db81c822`. الحالة «صحيح» محلية بالنسبة للمشاهدات، 5 عقد؛ اعتماد الإنتاج «مجهول».
- [ecosystem.json](u4-evidence/ecosystem.json): نتائج تنفيذ Mazal وMirsad وBurhan-DB ومحددات Raqim؛ SHA256 `0dc7bde46fed363d17ce37b9053d9c074663eecd438ce2286f638b07b9e02f2a`.
- [raqim.json](u4-evidence/raqim.json): جلسة محلية من 12 حدثًا؛ لا استيراد إلى حساب رقيم أو نشر واجهة.

Mazal: حالة خروج 0، stdout 33 bytes، verify يطابق الإيصال؛ تغيير stdout رفض. Mirsad: snapshot 1 CR3=65536, CR2=4202496, CPL=3, error=4, private=123؛ snapshot 2 CR3=69632, private=0. العقدة المعروضة في Raqim قابلة لاختبار حركة المؤشر والتحديد، لا قياس مدة. نموذج Q1: نتائج [-0.12162499874830246,-0.12162499874830246,-0.0689999982714653].

هذه الأدلة لقطة فعلية لمراجعة تجريبية، لا توقيع أو شهادة اعتماد.
