# وصف لوحة طيف ARM64 الأولية

```sh
make test
python3 tools/make_board.py --image Image --initrd initramfs.cpio --out board.dtb
./build/tayf stage Image board.dtb initramfs.cpio
```

يمكن حذف `--initrd` والوسيطة المقابلة. الأداة تنتج DTB v17 دون QEMU أو dtc وتتحقق من الصور المحلية باستخدام `tayf plan`. عند وجود initrd، تُثبت عناوينه الفعلية في `/chosen` وتُعاد مقارنة الخطة قبل نشر الملف. لا تستبدل الأداة ملف خرج موجودًا. حُسبت عناوين بدء الإقلاع وفق [بروتوكول Linux ARM64](https://docs.kernel.org/arch/arm64/booting.html).

| العنصر الموصوف | العقد المتفق عليه للربط المقبل |
| --- | --- |
| RAM | 256 MiB بدءًا من `0x40000000` |
| المعالج | ARM64، معالج واحد، MPIDR affinity 0 |
| PSCI | HVC، واجهة PSCI 0.2 |
| GICv3 | الموزّع `0x08000000`، والمُعيد `0x080a0000` |
| المؤقت | ARM architected timer مع مقاطعات PPI |
| الطرفية | ns16550a عند `0x09000000` وSPI رقم 1، وearlycon للإخراج الأولي |

وصف الأجهزة لا ينشئها. ما زال يلزم ربط GICv3 والمؤقت والطرفية والذاكرة بمعالج KVM قبل أي محاولة لإقلاع Linux. الاختبارات تفك ترميز DTB وتقارن عناوين initrd بخطة طيف، ولا تثبت أن نواة Linux قد استهلكت هذا الوصف على جهاز حقيقي.
