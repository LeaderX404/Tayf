# طيف U5 — منصة غير متجانسة قابلة للتحقق

نجم الشمال: محاكاة سيادية لجميع أصناف الحوسبة، باتساع تراكمي قائم على شواهد تنفيذ مستقلة. القدرة الوظيفية ليست التوافق الشامل أو دقة الزمن أو شهادة الأمان.

| المسار التنفيذي | ما يعمل | الحدود |
|---|---|---|
| رُكن K2 | صور BIOS/RKP الأصلية وEDD، حماية صفحات، جدولة تعاونية وقسرية، PIC/PIT، تبديل السياق | BIOS خدمة اصطناعية؛ PIC/PIT جزئي، زمن منطقي لا تردد فيزيائي؛ IA-32 جزء منتقى |
| RV64 | أوضاع M/S/U، MRET/SRET، تفويض استثناءات، Sv39 وA/D وSUM/MXR وصفحات ضخمة محاذاة | لا SMP/PMP/PLIC/SBI/Linux أو ISA كاملة؛ لا TLB أو ASID |
| ARM64 | EL1/EL0، ترجمة U4، MMIO وGICv2 SPI48 بواجهة موزع/CPU، DAIF/ERET | لا EL2/EL3 أو GIC كامل أو جهاز تجاري |
| ELF64 | ET_EXEC ثابت little-endian لـEM_RISCV/EM_AARCH64، PT_LOAD+BSS وW^X، دخول/مكدس وwrite/exit | ABI صغير مستقل؛ لا Linux syscall ABI كامل أو ديناميكية أو TLS |
| VirtIO 1.2 | جهاز net حديث، تفاوض VERSION_1، طابورا RX/TX split-ring، DMA ومقاطعة/إقرار | Ethernet loopback داخل RAM؛ لا TAP أو host networking أو TCP/IP، لا block، لا virtio conformance |
| GPU | مفسر لجزء صحيح من NVIDIA PTX 6.0 sm_50، حساب Q8 من إكسير | PTX ISA افتراضية، لا SASS أو CUDA driver أو نمذجة SM/warp/cache/timing |
| NPU | ترميز CMD0/CMD1 الحقيقي من Arm Ethos-U55 لجلب DMA 1D وWAIT/STOP | نقل وظيفي متزامن، لا MAC/Conv/Pool، لا timing أو جهاز مادي |
| مِرصاد ورقيم | جلسة DAP محلية على آلة حية مع عميل برهان يستخدم بروتوكول مِرصاد الأصلي؛ endpoint read-only حقيقي ومحددات رقيم | لا نشر/تعديل UI أو حساب إنتاج؛ لا دعم DAP كامل، ومرصاد هنا عميل لبروتوكول طيف |
| برهان DB ومعزل وإكسير | إعادة تشغيل بوابات U4/Q1، وإعادة استخدام شاهد Q8 وإثباته مع PTX/DMA | لا تكامل خدمة إنتاج أو معيار الألماس |

## بوابات البناء
```sh
make test
make test-k2 BURHAN_SEED=/trusted/seed RUKN_ROOT=/pinned/rukn
make test-live BURHAN_SEED=/trusted/seed RUKN_K2_IMAGE=/path/normal.img MIRSAD_ROOT=/pinned/mirsad RAQIM_ROOT=/pinned/raqim
make test-accelerators-u5 BURHAN_SEED=/trusted/seed
```
مفاتيح اعتماد المصدر في ملفات الاختبارات؛ لا تنزيل تلقائي أو مفتاح إنتاج. كل صورة من K2 تبنى من مستقلات RKP الأصلية. حلقة DEC/JNZ المعروفة بالتعليمات (لا عناوين أو نصوص النواة) تُختصر حسابيًا مع وقف الاختصار قبل IRQ أو حد صفحة أو حد تعليمات. `step()` غير مختصرة؛ اختبار مقارنة مباشر. المعدل المختار 64 خطوة لكل نبضة PIT منطقية لا يصلح لمقارنة الزمن الفيزيائي.

## خدمة محلية حية
```sh
python3 -m integrations.live /path/normal.img --seconds 300
```
يظهر منفذ DAP وعنوان HTTP المحلي ورمز مؤقت. DAP: initialize ثم launch(program=rukn,token=...) ثم configurationDone، variables/next/continue/disconnect للآلة المحددة سلفًا. HTTP GET /session مع Authorization: Bearer TOKEN؛ لا عمليات تعديل ولا شبكة عامة. لا تقم بنشر المنفذين خارج loopback. لا يُعد هذا endpoint إنتاجيًا أو بروتوكول إدارة متعدد العملاء.

## المواصفات التي استرشد بها التنفيذ
- [RISC-V Privileged Architecture](https://docs.riscv.org/reference/isa/priv/priv-index.html)
- [OASIS VirtIO 1.2](https://docs.oasis-open.org/virtio/virtio/v1.2/virtio-v1.2.html)
- [NVIDIA PTX ISA](https://docs.nvidia.com/cuda/parallel-thread-execution/)
- [Arm Ethos-U55 TRM (102420_0200_02_en)](https://documentation-service.arm.com/static/60b5e972e022752339b44b4c), command stream and DMA examples, pp. 78–87.

## البوابة التالية U6
- إقلاع ضيف Linux/ركن متعدد ISA على لوحة كاملة (firmware/SBI/DTB، exceptions، MMU كاملة، PLIC/GIC).
- VirtIO block وnet مع peer مستقل وIPv4/IPv6 على شبكة اختبار معزولة؛ اختبارات fuzzing ومطابقة برنامج تشغيل Linux.
- PTX SIMT وتفرع وحواجز وذاكرة مشتركة؛ Ethos-U55 حساب convolution/pooling مطابق لمتجهات مرجعية؛ لا نسب أداء حتى يقاس.
- ربط DAP/UI والإثبات/العزل بجلسات U5 عبر بوابات إنتاج محددة وصلاحيات؛ مقارنات QEMU، gem5، GPGPU-Sim، مرجع Ethos بعد اختبار التوافق.
