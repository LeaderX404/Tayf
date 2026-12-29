# U3 — أول إقلاع سيادي ونماذج المسرّعات

## معيار هذه المرحلة

طيف يملك مسار تنفيذ مستقلًا من بايتات آلة حقيقية إلى أثر قابل للتحقق. لا يشترط KVM لإثبات U3. لا تنزيل تلقائي، لا تعديل على رُكن أو برهان أو إكسير، ولا اعتماد على QEMU وقت التشغيل. جميع المكونات أدناه مرجعية ومحدودة، وليست إصدارًا إنتاجيًا.

| المسار | القدرة المثبتة | خارج النطاق |
| --- | --- | --- |
| x86 | تنفيذ قطاع إقلاع رُكن K0 الحقيقي من تسليم BIOS عند 0000:7c00؛ GDT، CR0.PE، قفزة بعيدة، تعليمات PM32، UART COM1، HLT | BIOS ROM/EDD، K1، paging، ring 3، DMA، PIC/APIC، أجهزة PC وإقلاع نظام كامل |
| RV32IM | RV32I السابق، مع M v2.0 اختياري (MUL/MULH/MULHSU/MULHU/DIV/DIVU/REM/REMU) | RV64، C/A/F/D، الوضع المميز وMMU ومقاطعات، Linux kernel |
| AArch64 | إضافات B/BL، CBZ/CBNZ (W/X)، BR/BLR/RET، ADD/SUB shifted register إلى شاهد KVM السابق | EL1/MMU/RAM/IRQ، تطبيقات ELF وعتاد ARM64 الفعلي |
| GPU | GEMV signed-int8 بنموذج warp بأقنعة وأربعة micro-ops لكل عمود | GPU تجاري، CUDA/PTX، shader ISA، scheduler/memory hierarchy، توقيت عتادي |
| NPU | GEMV signed-int8 بمصفوفة PE خطية output-stationary تتدفق خلالها التفعيلات | NPU تجاري، DMA، graph compiler، floating point/scales، توقيت عتادي |

تُنفّذ نماذج المسرّعات العمليات ذاتها على حمولات منفصلة، مع تراكم signed-int32 دقيق (أقصى 512 عمودًا، لذلك لا يحدث تجاوز int32). لا تحويل إلى FLOAT32 أو قياس أداء إكسير. عدد خطوات الإصدار في GPU وعدد النبضات المنطقية في NPU ليسا وحدتي زمن متكافئتين.

## إعادة الإنتاج

من جذر طيف، Python 3.10+ وبيئة C للاختبارات الموجودة. لا مكتبات Python خارجية.

```sh
make test
make build/tayf-x86-boot BURHAN_SEED=/path/to/pinned/seed
# قطاع الإقلاع الأول بترميز HEX في سطر واحد (512 بايت).
./build/tayf-x86-boot < boot-sector.hex
make build/tayf-rv32 BURHAN_ROOT=/checkout/of/pinned/Burhan
./build/tayf-rv32 --isa rv32im /path/to/static-rv32im.elf
```

الاختبار الخارجي يتطلب نسخة محلية موثوقة من مترجم برهان Linux x86-64 والمصدر المثبت الأصلي لرُكن:

- [برهان cdadecf1bc124ecdddf6f28470899af624535706](https://github.com/LeaderX404/Burhan/tree/cdadecf1bc124ecdddf6f28470899af624535706)، البذرة SHA256 موثقة في [ECOSYSTEM](ECOSYSTEM.md).
- [Rukn-OS boot/build-k0.burhan](https://github.com/LeaderX404/Rukn-OS/blob/446f5852a43443fbe21ea360aee68b5d60eb15c1/boot/build-k0.burhan)، Git blob SHA-1 `5f03f9111544ad83aa761138b814f6131091bda9`.
- [Iksir gemv_bench.rs](https://github.com/LeaderX404/Iksir/blob/d39b7d645ea425eed5dee797ba7d229392c353fe/languages/rust/polyglot-kernel/examples/gemv_bench.rs)، Git blob SHA-1 `f854e1bd0baa82d4f1dc13b1dc3f744e3d351c79`. نفس معادلات توليد مدخلات Q8، لكن بأبعاد 33×65 بدل 4096×4096 لاختبار الأطراف. لا تنفيذ لنواة Rust نفسها؛ نختبر المجاميع الصحيحة قبل ضرب المقاييس.

```sh
make test-rukn-iksir BURHAN_SEED=/path/to/seed RUKN_BUILDER=/path/to/boot/build-k0.burhan
```

هذا يبني القطاع الحقيقي بواسطة compiler برهان، يتحقق من بصمة الصورة، ينفّذ التعليمات، ويتحقق من الحالة والخرج. تغيير بايت في رسالة الضيف يُغيّر خرج UART؛ وإلغاء ضبط PE يؤدي إلى رفض الإقلاع. ثم يبني مرجعًا حسابيًا مستقلًا مكتوبًا ببرهان ويقارنه بمجموع كل صف في GPU وNPU.

## المسار غير المتجانس

اختبار RV32I حقيقي يُنتج a0=4 وa1=7 ويرسل الحدث ذاته إلى نموذجي GPU وNPU عبر U0، مع مخارج منفصلة متطابقة (29، 31). يمكن إعادة تشغيل العالم من لقطة؛ معرّف نموذج GEMV يشمل بصمة تكوين ووزن ثابتين. حساب المسرّع كامل داخل انتقال حدث واحد؛ لا تمثل tick المنسق زمن نبضاته الداخلية. لا تنفذ المعماريات جميعها داخل board واحد حتى الآن.

## بوابات المرحلة التالية

1. Rukn K1: توسيع x86 بـ RAM متعددة المكونات، BIOS EDD disk، paging، ring transitions؛ سجل حقيقي لتشغيل العزل. لا اعتبار K0 نظامًا كاملًا.
2. RV32/RV64 privileged، CSR/traps، timer/interrupt، bus وUART؛ إقلاع firmware فعلي. AArch64 decoder أكثر اتساعًا ثم EL1/MMU، مع إبقاء مسار ARM64 KVM وقبول العتاد منفصلين.
3. واجهة ذاكرة وDMA مشتركة؛ GPU ISA/warp control-flow، NPU tiles/quantization وQ1، أعباء إكسير الفعلية وإخراج مقارنة مع نواته الأصلية؛ لا إعلان تحقيق معيار إكسير الألماسي.
4. حين تتوفر واجهات مستقرة: Burhan-DB للأدلة، Mazal لعزل النماذج غير الموثوقة، Mirsad للتصحيح، رقيم لعرض نتائج تشغيل معلومة المصدر. لا تغيير مستودعات تلك المشاريع ولا صلاحيات جديدة هنا.

مرجع RV32M: [RISC-V Unprivileged ISA — M v2.0](https://docs.riscv.org/reference/isa/unpriv/m-st-ext.html).
