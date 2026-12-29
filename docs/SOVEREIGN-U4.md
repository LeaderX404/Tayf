# U4 — إقلاع رُكن K1، نظم معالجات متعددة، وربط المنظومة السيادية

## بوابات التنفيذ

هذه مرحلة مرجعية أوسع ذات أدلة فعلية، وليست إعلانًا بأن طيف يحاكي كل عتاد أو نظام تشغيل. لا تبعيات جديدة في رُكن أو إكسير أو برهان أو أي مستودع شقيق؛ جميع المحولات هنا في طيف. لا ننزّل الأصول تلقائيًا ولا ننشر خدمة أو نغيّر صلاحيات تشغيل.

| المسار | المنفذ والمختبر | ما لم يُؤهّل |
| --- | --- | --- |
| IA-32 | `أصلي/محرك-إكس32.برهان`: خدمة BIOS EDD قرائية بعد تسليم البرنامج، GDT/IDT/TSS، CR0/2/3، non-PAE paging، Ring 0/3، IRET، INT 0x80، #PF، UART، تنفيذ K1 fault/normal | BIOS ROM فعلي، تعليمات x86 العامة، PIC/APIC/IRQ وK2+، PAE، x86-64، عزل المضيف |
| RV64 | `universal/rv64.py`: سجلات 64 بت، W وM، RAM، CSR محددة، M/U، ECALL/MRET، خطأ الوصول، نبض timer منطقي وأبواب MMIO | S-mode، PMP/Sv39، F/D/A/C، أجهزة منصة معيارية وfirmware خارجي ونواة Linux |
| AArch64 | `universal/a64_system.py`: EL1h/EL0، TTBR0 4KiB stage-1 (48-bit VA)، AP/AF/PXN/UXN، MRS/MSR محددة، ERET/SVC/abort، LDR/STR، MMIO | TLB، EL2/EL3، TTBR1/ASID، block descriptors، GIC/IRQ، خصائص ذاكرة كاملة، إقلاع نظام كامل |
| ناقل | `universal/fabric.py`: RAM مشتركة حتى 1MiB، نوافذ وصول لكل طرف، DMA fail-closed، aperture غير تنفيذي من RV64 وAArch64 | DMA حقيقي غير متزامن، IOMMU، cache coherence، CPU x86 على الناقل ذاته |
| GPU | `universal/gpu_kernel.py`: ISA تعليمية مبرمجة للـwarp، gid/imm/add/mul/lt/branch/load/store/halt، توزيع الأقنعة وإنهاء محدود | CUDA/PTX أو ISA تجارية، reconvergence hardware أو توقيت حقيقي |
| NPU | `universal/npu_q1.py`: وزن إكسير Q1 المعبأ MSB-first، XNOR/popcount، scale لكل مجموعة، FP32، قراءة وكتابة عبر الناقل | تنفيذ نواة Rust نفسها، نموذج AI كامل، دقة/أداء على شريحة حقيقية |

تتبع الآلة حالة الصفحات وإشارات الوصول الأساسية التي يحتاجها K1، ولا تزعم تنفيذ كل EFLAGS أو حالة TSS أو الاستثناءات المعمارية. RAM محدودة، وREP والـinstructions محدودة. رفض التعليمات خارج النطاق مقصود. لا نسمح بضيوف غير موثوقين في الإنتاج؛ محاكاة امتياز ضيف ليست عزل مضيف.

### مسار K1 الحقيقي

بُني المصدر الكامل المطلوب لرُكن بالمترجم الأصلي المثبّت لبرهان من U3. ثم شُغلت صور `fault` و`normal` الخام غير المعدلة، مع قراءة القطاع من LBA 1 حسب حزمة EDD في بايتات الضيف. نفّذ طيف إعداد الجداول والتعليمات من الصورة؛ لا تعرف النواة أسماء عمليات رُكن أو نص علامة النجاح.

مدقق رُكن الأصلي `tests/verify-k1.burhan` بُني وشُغّل على سجلَي COM1 الناتجين. في السيناريو الأول سلّم المعالج استثناء الصفحة بترميز 4 (user/read/nonpresent)، وأكد المدقق نجاح عزل العملية الثانية، وفي الثاني حدث خروج عادي. اختبرنا أيضًا تعديل تعليمة إنشاء PTE الثانية لإجبارها على مشاركة الصفحة الأولى؛ رُفض هذا السيناريو ولم تظهر علامة نجاح K1.

### تركيب CPU مع GPU وNPU

تكتب تعليمات RV64 حقيقية الرقمين 7 و9 في نافذة الناقل؛ برنامج GPU المبرمج يقرأهما ويكتب 14 و18؛ ثم تقرؤهما تعليمات AArch64 الحقيقية وتنسخهما إلى نافذة مختلفة. محاولة RV64 تعديل نافذة ناتج GPU تؤدي إلى store access fault. النموذج يتضمن اختبار ربط مستقل لـNPU Q1، حيث تُقرأ الأوزان والتفعيلات والمقاييس من نفس نوع الذاكرة المشتركة وتُكتب النتائج إليها بعد التحقق من نافذة الإخراج. الجدولة هنا يدوية تسلسلية من المضيف، وليست لوحة متعددة المعالجات متزامنة.

## الربط مع مكونات المنظومة

المراجعات مثبتة من U3، والتحقق من Git blob SHA-1 أو SHA256 قبل استدعاء المصدر أو التنفيذية. لا تُضمّن المصادر الخارجية أو التنفيذيات في طيف.

| المكوّن | إثبات التشغيل | الحدود |
| --- | --- | --- |
| [Burhan-DB](https://github.com/LeaderX404/Burhan-DB/tree/67a944fd2d78a6e790fe6dea304d8221963f02a5) | بناء المحول `integrations/bdb-evidence.برهان` مع مكتبة L0 الأصلية، ثلاث مشاهدات وقاعدة واشتقاق، حفظ لقطة وإعادة فتحها في عملية جديدة، رفض مرجع بصمة خاطئ | الدليل منسوب إلى تقرير البوابة المحلية لا توقيع أو نصاب L4؛ اعتماد الإنتاج مجهول |
| [Mazal](https://github.com/LeaderX404/Mazal/tree/238c90476c2c93d68b0beaea12a4a2b46a4ae095cabbca80328c7eb28dfaf2ae) | حزمة معاينة Linux المعلنة وبصماتها؛ `run` ثم `verify` على وحدة مرحبا.wasm الأصلية؛ رفض خرج تم تغييره | تشغيل الوحدة الأصلية فقط؛ لا تشغيل محرك طيف أو K1 داخل Wasm؛ ABI العام غير مدعوم (اختبار وحدة WASI مصغّرة رُفض) |
| [Mirsad](https://github.com/LeaderX404/Mirsad/tree/5d24f0ffddf02aa593ddd8cfe4639d8f73ba33b7) | بناء `integrations/mirsad-replay.برهان` مع بوابة التوقف الأصلية؛ اتصال DAP محلي، breakpoint، variables، next، continue، خروج | replay للبيانات المستخرجة من تقرير K1، وليس تحكمًا حيًا بالضيف؛ قيمة private الأولى من سجل الكتابة والثانية من RAM النهائية |
| [Raqim](https://github.com/LeaderX404/valcryptia/tree/51183d4d5df48c7b15e0704677a40abce5f6b32d) | `integrations/raqim_replay.py` ينتج StudioSession من تقرير K1 (12 حدثًا)، والتحقق بتشغيل المحددات النقية الأصلية getVisibleEvents/getSelectedEvent المستخرجة حرفيًا من المصدر المثبت | عقد بيانات محلي فقط، لا واجهة حيّة أو تعديل على Valcryptia أو إرسال إلى حساب؛ duration=0 sentinel غير مقاس وtimestamp وقت التصدير لا زمن حدث |
| [Iksir](https://github.com/LeaderX404/Iksir/tree/d39b7d645ea425eed5dee797ba7d229392c353fe) | Q8 السابق ثم Q1 من `languages/rust/core/inference.rs` و`languages/rust/polyglot-kernel/examples/gemv_bench.rs`؛ نفس عينة الاختبار الأصلية ذات الناتج 10.0 وأحمال 3×64، مرجع مستقل ببرهان | لا تنفيذ Rust أو استدلال فعلي أو إعلان معيار ألماسي |

## إعادة الإنتاج

المتطلبات الأساسية: Python 3.10+، C toolchain للاختبارات السابقة. الاختبارات الخارجية اختيارية على Linux x86-64: مترجم برهان المثبت، مصدر Rukn المثبت (ملفات `tests/k1_gate.py`)، مصدر Burhan-DB وMirsad وRaqim المثبت (البصمات في `tests/ecosystem_gate.py` و`tests/raqim_contract.mjs`)، معاينة Mazal المحلية 0.1.0 المطابقة، Node 24+ لاختبار محددات رقيم.

```sh
make test
make build/tayf-x86-pm BURHAN_SEED=/path/to/pinned/seed
# قرص الضيف وفق عقد النقل المتناثر الموثق في ترحيل-برهان.md.
./build/tayf-x86-pm < disk.sparse
make test-k1 BURHAN_SEED=/path/to/seed RUKN_ROOT=/path/to/Rukn-OS
make test-q1-burhan BURHAN_SEED=/path/to/seed
make test-ecosystem BURHAN_SEED=/path/to/seed RUKN_ROOT=/path/to/Rukn-OS \
    BDB_ROOT=/path/to/Burhan-DB MIRSAD_ROOT=/path/to/Mirsad \
    MAZAL_ROOT=/path/to/Mazal-Linux-x86_64-0.1.0-preview RAQIM_ROOT=/path/to/valcryptia
```

يمكن تشغيل `tests/ecosystem_gate.py` بنفس الوسائط مع `--evidence-out /path/to/new-directory` لحفظ تقرير K1 بصيغته canonical، لقطة L0، 12 حدثًا قابلة للعرض، ونتائج ربط المنظومة. المجلد يجب أن يكون جديدًا. لا اعتماد على ملف سابق كان مجرد مثال.

[تقرير النتائج الفعلية](validation/SOVEREIGN-U4.md)؛ [أدلة قابلة للفحص](validation/u4-evidence/).

مراجع: [RV64I](https://docs.riscv.org/reference/isa/unpriv/rv64.html)، [Arm exception model](https://developer.arm.com/-/media/Arm%20Developer%20Community/PDF/Learn%20the%20Architecture/Exception%20model.pdf)، [Rukn K1](https://github.com/LeaderX404/Rukn-OS/blob/446f5852a43443fbe21ea360aee68b5d60eb15c1/README.md).

## البوابات التالية

K2 والقرص والجدولة، RV64 S-mode/Sv39 ومعمارية RV32 المميزة، ARM64 إقلاع firmware/IRQ، ELF64، شبكة/virtio، DAP حي بمسار مقيد، ربط رقيم بواجهة حقيقية مصادقة، تأهيل Wasm host/guest ومعايير التوافق والقياس على شرائح فعلية. تبقى هذه أهدافًا لا قدرات معلنة. لا يُرفع بيان نسيج إلى حالة إنتاج بمجرد نجاح هذه البوابة.
