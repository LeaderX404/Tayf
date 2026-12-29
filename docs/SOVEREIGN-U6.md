# طيف U6 — أجهزة وتدفق إثبات متكامل

الهدف: محاكي سيادي متعدد أصناف الحوسبة، وإتاحة التشغيل الواقعي تدريجيًا بلا خلط بين المحاكاة المرجعية المستقلة وتسريع/محركات خارجية. U6 **دفعة تطوير محققة جزئيًا، ليست إغلاق المرحلة إنتاجيًا**. لم يُدمج مع الفرع الرئيسي.

> تحديث: [مسار Linux المستقل دون QEMU، نتائج خارجية وقيود الإقلاع](validation/SOVEREIGN-U6-NATIVE.md). الجدول والسجلات أدناه تصف دفعة U6 السابقة؛ انظر التحديث لأحدث النتائج.

## المكونات

| مكون | تنفيذ طيف المستقل | حدود التنفيذ |
|---|---|---|
| RV64 | PLIC بواجهات priority/pending/enable/threshold/claim/complete وسياق S واحد؛ SEIP/STVEC/SRET | مصدران مستوى، hart واحد؛ لا OpenSBI/DTB/ISA كاملة؛ RAM 1MiB للنموذج |
| ARM64 | توصيل IRQ للطرفين إلى GICv2 SPI48 الموجود | مشاركة خط مقاطعة في نموذج المرجع، لا GICv3 أو لوحة Linux مستقلة |
| VirtIO Block | الجهاز 2، VERSION_1، طابور split، قطاع 512 بايتًا، IN/OUT/FLUSH وسعة 64-bit، RO | RAM disk فقط حتى 16MiB؛ flush متزامن، لا كتابة إلى ملفات مضيف؛ لا اعتماد تشغيل Linux driver |
| VirtIO Net | ربط نظيرين مستقلين بين RV64 وARM64؛ IPv4/IPv6 داخل إطارات Ethernet | لا IP stack ضيف ولا TCP/NAT/TAP؛ اتصال محلي في RAM؛ رفض تجاوزات/حلقات الواصفات |
| PTX | predication/branches، .shared، ld/st.shared، bar.sync 0، جدولة lanes محددة | CTA واحد، لا SASS/CUDA runtime أو cycle accuracy، لا دعم سباقات ذاكرة/warp scheduling الكامل |
| Ethos-U55 | NPU_OP_POOL=MaxPool2D، ترميز CMD0/CMD1 الحقيقي، NHWC UINT8، وحدة stride، padding=0، tile واحدة | لا convolution compressed weights أو average pool أو كامل إعداد SHRAM |
| رُكن | إعادة بناء صور K2 التسع، المدققات الأصلية | IA-32 فعلي جزئي |
| إكسير ومعزل | مرجع Q8 الأصلي يُترجم فعليًا إلى ثلاثة Wasm بواسطة بذرة برهان، يشتغل داخل معزل ويُتحقق من إيصالاته | شاهد 33x65، لا inference كامل ولا معيار ألماسي |
| مِرصاد ورقيم | DAP حقيقي على ركن، endpoint محلي مصادق، نشر نتائج workload U6 وتحقق محددات رقيم | لا واجهة إنتاجية أو خدمة خارجية |
| برهان DB | حفظ وإعادة فتح دليل L0 بربط SHA256 لحزمة المشاهدات المتكاملة، رفض digest مخالف | الإثبات محلي، اعتماد الإنتاج «مجهول» لا شهادة أمان أو صحة مطلقة |

## بوابات Linux الفعلية (محرك خارجي، لا مستقل)

`tools/linux_u6.py` يدير QEMU TCG بوصفه backend خارجيًا ومنافسًا مرجعيًا. يبني initramfs من ELF64 ثابت، ينشئ قرصًا مؤقتًا واتصال Ethernet مع socketpair محلي، ويطلب من Linux PID 1:
1. التأكد من PID 1 وuname Linux وقراءة nonce عشوائي من cmdline.
2. قراءة قطاع القرص، كتابة قطاع آخر، fsync وإعادة قراءته.
3. إرسال إطار خاص (EtherType 0x88b5) واستلام رد من نظير المضيف المعزول.
4. طباعة علامة فريدة ثم power-off. المشرف يطابق محتوى القرص كاملا وعلامة الضيف والنظير والخروج.
لا شبكة مضيف، لا تحميل تلقائي، لا تشغيل صور غير موثوقة. تشغيل هذا المسار ليس إقلاعًا باستخدام CPU/أجهزة طيف المستقلة. تظل بوابة ARM64 native KVM الأصلية في tools/linux_gate.py منفصلة.

تحتاج QEMU system للمعماريتين، cross compiler static libc أو init موثوق مطابق، kernel Image مع DEVTMPFS وVIRTIO_MMIO وVIRTIO_BLK وVIRTIO_NET وPACKET وPROC_FS مدمجة (ليست modules)، وOpenSBI fw_dynamic مثبتًا لـRV64؛ وفّر البصمات من مصدر موثوق. لا يثبت الـinitramfs وحده إقلاع Linux.

```sh
aarch64-linux-gnu-gcc -O2 -static -no-pie -Wall -Wextra -Werror tests/fixtures/u6-linux-init.c -o build/init-a64
riscv64-linux-gnu-gcc -O2 -static -no-pie -Wall -Wextra -Werror tests/fixtures/u6-linux-init.c -o build/init-rv64
make build/tayf-native-guest build/tayf-initramfs BURHAN_SEED=/path/to/pinned/seed
python3 tools/linux_u6.py --arch aarch64 --kernel /trusted/arm64/Image --kernel-sha256 "$ARM_IMAGE_SHA" --init build/init-a64 --init-sha256 "$ARM_INIT_SHA" --out build/linux-arm64-u6
python3 tools/linux_u6.py --arch riscv64 --kernel /trusted/riscv64/Image --kernel-sha256 "$RV_IMAGE_SHA" --init build/init-rv64 --init-sha256 "$RV_INIT_SHA" --firmware /trusted/fw_dynamic.bin --firmware-sha256 "$SBI_SHA" --out build/linux-rv64-u6
```

النتيجة `pass` فقط عندما تتحقق الشروط كلها، `blocked` عند غياب executable (exit 77)، وإلا `failed`. راجع receipt.json والسجل. في بيئة U6 الحالية لم تتوفر محركات QEMU أو النواتان، ولم تُشغّل بوابات الإقلاع. لا نطلق CI مدفوعًا أو workflow تلقائيًا على المستودع الخاص.

## التحقق والمنافسون

```sh
make test
make test-differential-u6
PYTHONPATH=.:tests python3 tests/differential_u6.py --require-qemu
PYTHONPATH=.:tests python3 tests/competitors_u6.py --gem5-riscv64 /trusted/gem5-riscv --gem5-aarch64 /trusted/gem5-arm --gpgpu-app /trusted/gpgpu-compiled-cuda
make test-ecosystem-u6 BURHAN_SEED=/trusted/seed BURHAN_WASM_SEED=/trusted/seed.wasm RUKN_ROOT=/pinned/rukn BDB_ROOT=/pinned/db MIRSAD_ROOT=/pinned/mirsad RAQIM_ROOT=/pinned/raqim MAZAL_ROOT=/pinned/mazal
```

QEMU user: نفس ملفات ELF64 الثنائية، 64 حالة لكل ISA، مقارنة stdout وexit. QEMU system: الإقلاع أعلاه. gem5: config SE مصغر لحالات ELF نفسها (اختياري، غير مختبر دون gem5). GPGPU-Sim: fixture CUDA مكافئ دلاليًا لـPTX وليس نفس binary؛ compile بـnvcc ضمن البيئة الخاصة بالمنافس، ويشترط البرنامج بصمة سجل المحاكاة ومطابقة القيم. لا يُحسَب تشغيل GPU الحقيقي نجاحًا للمحاكي. لا مقارنة زمنية/ترتيب عالمي قبل تشغيل الأدوات فعلًا ضمن شروط موحدة. 

## مراجع هندسية
- [VirtIO 1.2](https://docs.oasis-open.org/virtio/virtio/v1.2/virtio-v1.2.html)
- [QEMU RISC-V virt](https://www.qemu.org/docs/master/system/riscv/virt.html) و[ARM virt](https://www.qemu.org/docs/master/system/arm/virt.html)
- [PTX ISA](https://docs.nvidia.com/cuda/parallel-thread-execution/)
- [Arm Ethos-U55 TRM](https://documentation-service.arm.com/static/60b5e972e022752339b44b4c), command stream tables, MaxPool2D
- [gem5](https://www.gem5.org/documentation/learning_gem5/part1/simple_config/)
- [GPGPU-Sim](https://github.com/gpgpu-sim/gpgpu-sim_distribution)

## طريق إغلاق U6/U7
الأولوية: توفير بيئة إقلاع مجانية موثوقة وتشغيل بوابات Linux للمعماريتين، ثم إقلاع Linux بمحركات طيف نفسها (CPU ISA موسعة وDRAM/firmware/DTB/interrupt controller/virtio drivers)؛ تنفيذ convolution الحقيقي، مقارنة المنافسين الفعلية، ثم ربط واجهات Studio وقاعدة/عزل الإنتاج. لا يُعلن سبق تاريخي قبل إثبات.
