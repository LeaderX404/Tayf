# تقرير تحقق U0 — 2026-12-26 UTC+02

مرجع العمل: مرشح ARM64 `0fbbd0737c54dc24ccad246475f6fe9b04439521`. الاختبار محلي على Linux x86-64، Python 3.12.16 وGCC؛ لا يدّعي عتاد ARM64 أو قياس أداء. لا يُعد هذا تقرير قبول إنتاجي.

| البوابة | النتيجة |
| --- | --- |
| `make -B test` | نجاح بناء C والاختبارات السابقة (22 حالة Python، اختبارات C وCLI) |
| `test-universal` | 14/14 |
| `make test-burhan` | فحص المصدر وترجمته فعليًا؛ 100/100 مدخلات (0..9 لكل معامل) |
| `python3 -m universal.demo` | الأصل ثابت، الفرعان يعطيان 29 و32 في خطوتين زمنيتين منطقيتين وثلاثة أحداث لكل فرع |
| قبول ARM64 أصلي | غير منفذ؛ بوابته الأصلية محفوظة |

بذرة برهان من المراجعة المثبتة في [ECOSYSTEM](../ECOSYSTEM.md)، مطابقة Git blob وSHA-256 قبل التنفيذ. المخرجات:

```text
TAYF_U0_BURHAN_PARITY=100/100
origin_unchanged=true
origin=7dce43b49aaade80ed1aeb0d12a3472a645a6c2c4a0c0f211e243b2949ceaf6d
branch_A=29 tick=2 events=3
digest_A=bca6e4db9e76f00faae7d500d9c83e4d76a2c117db7e1c6825460c6100585ab0
branch_B=32 tick=2 events=3
digest_B=d81ade4b24d6bf5f95d65ca01c7298026845a62b4e4598acfa99dcd219799b0b
```

البصمات تخص اللقطات المرجعية المعيارية، لا إثبات تنفيذ كل التعليمات ولا أصلًا موثقًا لعتاد حقيقي. لا تتضمن النتائج GPU/NPU عتاديين أو نموذج ISA أو أداء إنتاجيًا.
