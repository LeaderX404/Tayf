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

مسار `tayf boot` التجريبي يربط RAM وتهيئة سجلات الإقلاع وVGICv3 بمعالج KVM، ويقدّم مخرج 8250 بالاستطلاع فقط. لا يدعم إدخال الطرفية أو مقاطعاتها. الاختبارات تفك ترميز DTB وتقارن عناوين initrd بخطة طيف، ولا تثبت أن نواة Linux قد استهلكت هذا الوصف على جهاز حقيقي.

## بوابة قبول الإقلاع على مضيف ARM64

المتطلبات: Linux على مضيف ARM64 مع GICv3 وصلاحية قراءة وكتابة `/dev/kvm`،
وسجل Git نظيف، ومترجم C وأدوات GNU Binutils لـ ARM64 وPython 3.11 أو أحدث.
استخدم `Image` خامًا موثوقًا من Linux ARM64 مع دعم initramfs وطرفية 8250 و8250 console وOF وPSCI وGICv3 مدمجة في النواة.
إذا كانت الأدوات المحلية تُسمّى `as` و`ld` بدل البادئة الافتراضية، مرّر
`ARM64_AS=as ARM64_LD=ld` كمتغيري بيئة.

```sh
python3 tools/linux_gate.py --image /path/to/trusted/arm64/Image --out /tmp/tayf-evidence-run1
```

يبني الاختبار `/init` من Assembly بدون مكتبات، ويضعه مع `/dev/console` في أرشيف
[Linux newc](https://docs.kernel.org/driver-api/early-userspace/buffer-format.html).
يطبع `/init` العلامة فقط إذا كان PID 1، ثم يطلب إطفاء الضيف. لا تُحسب خطوة
الإقلاع ناجحة إلا إذا ظهرت `TAYF_LINUX_OK` كسطر كامل مرة واحدة، وخرج
`tayf boot` بنجاح بعد حدث إغلاق KVM. تُحفظ السجلات و`receipt.json` مع
معرّف الالتزام وبصمات SHA-256 للمدخلات والمحرك وسجل الإقلاع. لا تستبدل
الأداة مجلد نتائج موجودًا، والمضيف غير المطابق يخرج برمز 77 ولا يسجّل نجاحًا.

المسار محدود بـ15 ثانية و1 MiB من خرج الطرفية. لا يثبت العزل الإنتاجي،
ولا يُعد بناء الملفات أو اختبارها على x86 دليلًا على إقلاع Linux داخل KVM.

### تحقق مستقل من ملف الاختبار

بُني محرك طيف لـ AArch64 بواسطة GCC 14.2، ونُفّذت مرحلة `stage` عليه
بمحاكاة مساحة المستخدم، باستخدام صورة Debian ARM64 الحقيقية بعرض 4 KiB
للصفحة. هذه التجربة لا تستدعي KVM. وللتحقق من ملف الضيف وحده، أقلعت
صورة Debian بملف initramfs المصغّر على لوحة QEMU `virt` في وضع TCG
(`console=ttyAMA0`، دون شبكة)، وشغّل Linux برنامج `/init` وأصدر
`TAYF_LINUX_OK` مرة واحدة ثم أُطفئ. ليست هذه لوحة طيف أو بوابة الدمج،
ولا يعتمد محرك طيف أو الاختبار الأصلي على QEMU.

SHA-256 للصورة: `0c57da85c644612106cba32d3528151c73b752ad72eb0f20b898f677406e5e65`  
SHA-256 لملف initramfs: `b5c05b718b652eecde58eb4e548263d8716d5a3c5a8f4f634f2d22ad9f42517f`  
SHA-256 لسجل إقلاع TCG المرجعي: `377e344f61283ade74e9a38e3429d97ac92eed5231ab9840419820c4ce34b9e8`
