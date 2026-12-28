#define _GNU_SOURCE
#include <stdio.h>
#include <string.h>
#include "boot_plan.h"
#include "uart.h"

#if defined(__linux__) && defined(__aarch64__)
#include <errno.h>
#include <fcntl.h>
#include <linux/kvm.h>
#include <stddef.h>
#include <stdint.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>
#include "guest.h"

enum { RAM_SIZE = 65536 };
static const uint64_t ram_base = UINT64_C(0x40000000);

static int set_pc(int vcpu)
{
    uint64_t pc = ram_base;
    struct kvm_one_reg reg = {
        .id = KVM_REG_ARM64 | KVM_REG_SIZE_U64 | KVM_REG_ARM_CORE |
              KVM_REG_ARM_CORE_REG(regs.pc),
        .addr = (uintptr_t)&pc,
    };
    return ioctl(vcpu, KVM_SET_ONE_REG, &reg);
}

static int run_guest(int kvm, int vm, int vcpu)
{
    int status = 1;
    long page_size = sysconf(_SC_PAGESIZE);
    if (page_size <= 0 || RAM_SIZE % page_size != 0) {
        fputs("unsupported host page size\n", stderr);
        return status;
    }
    void *ram = mmap(NULL, RAM_SIZE, PROT_READ | PROT_WRITE,
                     MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (ram == MAP_FAILED) {
        perror("guest RAM mmap");
        return status;
    }
    memcpy(ram, tayf_guest, sizeof tayf_guest);
    struct kvm_userspace_memory_region memory = {
        .slot = 0, .guest_phys_addr = ram_base, .memory_size = RAM_SIZE,
        .userspace_addr = (uintptr_t)ram,
    };
    if (ioctl(vm, KVM_SET_USER_MEMORY_REGION, &memory) < 0) {
        perror("KVM_SET_USER_MEMORY_REGION");
        goto free_ram;
    }
    if (set_pc(vcpu) < 0) {
        perror("KVM_SET_ONE_REG: pc");
        goto free_ram;
    }
    int run_size = ioctl(kvm, KVM_GET_VCPU_MMAP_SIZE, 0);
    if (run_size < 0) {
        perror("KVM_GET_VCPU_MMAP_SIZE");
        goto free_ram;
    }
    if ((size_t)run_size < sizeof(struct kvm_run)) {
        fputs("invalid KVM vCPU mmap size\n", stderr);
        goto free_ram;
    }
    struct kvm_run *run = mmap(NULL, (size_t)run_size, PROT_READ | PROT_WRITE,
                               MAP_SHARED, vcpu, 0);
    if (run == MAP_FAILED) {
        perror("KVM vCPU mmap");
        goto free_ram;
    }
    /* Default SIGALRM terminates this disposable test process if the guest stalls. */
    alarm(3);
    int result;
    do {
        result = ioctl(vcpu, KVM_RUN, 0);
    } while (result == -1 && errno == EINTR);
    alarm(0);
    if (result < 0) {
        perror("KVM_RUN");
    } else if (run->exit_reason != KVM_EXIT_MMIO ||
               !tayf_marker(run->mmio.phys_addr, run->mmio.is_write,
                            run->mmio.len, run->mmio.data[0])) {
        fprintf(stderr, "unexpected guest exit: %u\n", run->exit_reason);
    } else {
        /* Only the outgoing marker is observed. We discard the VM at this exit. */
        status = puts("TAYF_GUEST_OK") == EOF || fflush(stdout) != 0;
    }
    munmap(run, (size_t)run_size);
free_ram:
    munmap(ram, RAM_SIZE);
    return status;
}

static int vgic_attr(int fd, uint32_t group, uint64_t field, uint64_t *value)
{
    struct kvm_device_attr attr = {.group = group, .attr = field, .addr = (uintptr_t)value};
    return ioctl(fd, KVM_SET_DEVICE_ATTR, &attr);
}

static int setup_vgic(int vm)
{
    struct kvm_create_device device = {.type = KVM_DEV_TYPE_ARM_VGIC_V3};
    uint64_t dist = UINT64_C(0x08000000), redist = UINT64_C(0x080a0000);
    if (ioctl(vm, KVM_CREATE_DEVICE, &device) < 0) {
        perror("KVM_CREATE_DEVICE VGICv3");
        return -1;
    }
    if (vgic_attr(device.fd, KVM_DEV_ARM_VGIC_GRP_ADDR, KVM_VGIC_V3_ADDR_TYPE_DIST, &dist) ||
        vgic_attr(device.fd, KVM_DEV_ARM_VGIC_GRP_ADDR, KVM_VGIC_V3_ADDR_TYPE_REDIST, &redist) ||
        vgic_attr(device.fd, KVM_DEV_ARM_VGIC_GRP_CTRL, KVM_DEV_ARM_VGIC_CTRL_INIT, NULL)) {
        perror("KVM_SET_DEVICE_ATTR VGICv3");
        close(device.fd);
        return -1;
    }
    return (int)device.fd;
}

static int core_reg(int fd, uint64_t reg, uint64_t value)
{
    struct kvm_one_reg one = {
        .id = KVM_REG_ARM64 | KVM_REG_SIZE_U64 | KVM_REG_ARM_CORE | reg,
        .addr = (uintptr_t)&value,
    };
    return ioctl(fd, KVM_SET_ONE_REG, &one);
}

static int run_linux(int kvm, int vm, int vcpu, const struct tayf_staged_boot *boot)
{
    struct kvm_userspace_memory_region mem = {
        .guest_phys_addr = boot->ram_base, .memory_size = boot->ram_bytes,
        .userspace_addr = (uintptr_t)boot->ram,
    };
    if (ioctl(vm, KVM_SET_USER_MEMORY_REGION, &mem) < 0) {
        perror("KVM_SET_USER_MEMORY_REGION Linux");
        return 1;
    }
    if (core_reg(vcpu, KVM_REG_ARM_CORE_REG(regs.pc), boot->pc) ||
        core_reg(vcpu, KVM_REG_ARM_CORE_REG(regs.regs[0]), boot->x[0]) ||
        core_reg(vcpu, KVM_REG_ARM_CORE_REG(regs.regs[1]), boot->x[1]) ||
        core_reg(vcpu, KVM_REG_ARM_CORE_REG(regs.regs[2]), boot->x[2]) ||
        core_reg(vcpu, KVM_REG_ARM_CORE_REG(regs.regs[3]), boot->x[3]) ||
        core_reg(vcpu, KVM_REG_ARM_CORE_REG(regs.pstate), UINT64_C(0x3c5))) {
        perror("KVM_SET_ONE_REG Linux entry");
        return 1;
    }
    int gic = setup_vgic(vm);
    if (gic < 0) return 1;
    int n = ioctl(kvm, KVM_GET_VCPU_MMAP_SIZE, 0), status = 1;
    if (n < 0 || (size_t)n < sizeof(struct kvm_run)) {
        fputs("KVM vCPU shared area unavailable\n", stderr);
        goto done;
    }
    struct kvm_run *run = mmap(NULL, (size_t)n, PROT_READ | PROT_WRITE, MAP_SHARED, vcpu, 0);
    if (run == MAP_FAILED) {
        perror("KVM vCPU mmap");
        goto done;
    }
    struct tayf_uart uart = {0};
    size_t remaining = 1024 * 1024;
    if (setvbuf(stdout, NULL, _IOLBF, 0) != 0) {
        fputs("could not configure serial output buffering\n", stderr);
        munmap(run, (size_t)n);
        goto done;
    }
    alarm(15);
    for (;;) {
        if (ioctl(vcpu, KVM_RUN, 0) < 0) {
            if (errno == EINTR) continue;
            perror("KVM_RUN Linux");
            break;
        }
        if (run->exit_reason == KVM_EXIT_SYSTEM_EVENT &&
            run->system_event.type == KVM_SYSTEM_EVENT_SHUTDOWN) {
            status = fflush(stdout) == 0 ? 0 : 1;
            break;
        }
        if (run->exit_reason != KVM_EXIT_MMIO) {
            fprintf(stderr, "unexpected Linux guest exit: %u\n", run->exit_reason);
            break;
        }
        int action = tayf_uart_access(&uart, run->mmio.phys_addr, run->mmio.len,
                                      run->mmio.is_write, run->mmio.data);
        if (action < 0) {
            fprintf(stderr, "unsupported guest MMIO at 0x%llx\n",
                    (unsigned long long)run->mmio.phys_addr);
            break;
        }
        if (action > 0 && (!remaining-- || putchar(run->mmio.data[0]) == EOF)) {
            fputs("serial output stopped\n", stderr);
            break;
        }
    }
    alarm(0);
    if (fflush(stdout) != 0) status = 1;
    munmap(run, (size_t)n);
done:
    close(gic);
    return status;
}

static int kvm_entry(int run, const struct tayf_staged_boot *boot)
{
    int status = 1, vm = -1, vcpu = -1;
    int kvm = open("/dev/kvm", O_RDWR | O_CLOEXEC);
    if (kvm < 0) {
        perror("open /dev/kvm");
        return 77;
    }
    int version = ioctl(kvm, KVM_GET_API_VERSION, 0);
    if (version < 0) {
        perror("KVM_GET_API_VERSION");
        goto done;
    }
    if (version != KVM_API_VERSION) {
        fprintf(stderr, "unsupported KVM API version: %d (expected %d)\n",
                version, KVM_API_VERSION);
        goto done;
    }
    vm = ioctl(kvm, KVM_CREATE_VM, 0);
    if (vm < 0) {
        perror("KVM_CREATE_VM");
        goto done;
    }
    struct kvm_vcpu_init init = {0};
    if (ioctl(vm, KVM_ARM_PREFERRED_TARGET, &init) < 0) {
        perror("KVM_ARM_PREFERRED_TARGET");
        goto done;
    }
    if (boot) init.features[0] |= 1u << KVM_ARM_VCPU_PSCI_0_2;
    vcpu = ioctl(vm, KVM_CREATE_VCPU, 0);
    if (vcpu < 0) {
        perror("KVM_CREATE_VCPU");
        goto done;
    }
    if (ioctl(vcpu, KVM_ARM_VCPU_INIT, &init) < 0) {
        perror("KVM_ARM_VCPU_INIT");
        goto done;
    }
    if (boot) status = run_linux(kvm, vm, vcpu, boot);
    else if (run) status = run_guest(kvm, vm, vcpu);
    else status = puts("TAYF_KVM_READY") == EOF || fflush(stdout) != 0;
done:
    if (vcpu >= 0) close(vcpu);
    if (vm >= 0) close(vm);
    close(kvm);
    return status;
}
#else
static int kvm_entry(int run, const struct tayf_staged_boot *boot)
{
    (void)run;
    (void)boot;
    fputs("Tayf requires Linux ARM64 with /dev/kvm\n", stderr);
    return 77;
}
#endif

int main(int argc, char **argv)
{
    if (argc == 2 && strcmp(argv[1], "probe") == 0) return kvm_entry(0, NULL);
    if (argc == 2 && strcmp(argv[1], "smoke") == 0) return kvm_entry(1, NULL);
    if ((argc == 4 || argc == 5) && strcmp(argv[1], "plan") == 0)
        return tayf_boot_plan(argv[2], argv[3], argc == 5 ? argv[4] : NULL);
    if ((argc == 4 || argc == 5) && strcmp(argv[1], "stage") == 0) {
        struct tayf_staged_boot boot;
        int rc = tayf_boot_stage(argv[2], argv[3], argc == 5 ? argv[4] : NULL, &boot);
        if (rc) return rc;
        tayf_boot_dispose(&boot);
        return puts("TAYF_FILES_STAGED") == EOF || fflush(stdout) != 0;
    }
    if ((argc == 4 || argc == 5) && strcmp(argv[1], "boot") == 0) {
#if defined(__linux__) && defined(__aarch64__)
        struct tayf_staged_boot boot;
        int rc = tayf_boot_stage(argv[2], argv[3], argc == 5 ? argv[4] : NULL, &boot);
        if (rc) return rc;
        rc = kvm_entry(0, &boot);
        tayf_boot_dispose(&boot);
        return rc;
#else
        return kvm_entry(0, NULL);
#endif
    }
    fputs("usage: tayf {probe|smoke} or tayf {plan|stage|boot} Image board.dtb [initrd]\n", argc == 2 &&
          strcmp(argv[1], "--help") == 0 ? stdout : stderr);
    return argc == 2 && strcmp(argv[1], "--help") == 0 ? 0 : 2;
}
