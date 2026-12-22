#define _GNU_SOURCE
#include <stdio.h>
#include <string.h>
#include "boot_plan.h"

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

static int kvm_entry(int run)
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
    vcpu = ioctl(vm, KVM_CREATE_VCPU, 0);
    if (vcpu < 0) {
        perror("KVM_CREATE_VCPU");
        goto done;
    }
    if (ioctl(vcpu, KVM_ARM_VCPU_INIT, &init) < 0) {
        perror("KVM_ARM_VCPU_INIT");
        goto done;
    }
    if (run) status = run_guest(kvm, vm, vcpu);
    else status = puts("TAYF_KVM_READY") == EOF || fflush(stdout) != 0;
done:
    if (vcpu >= 0) close(vcpu);
    if (vm >= 0) close(vm);
    close(kvm);
    return status;
}
#else
static int kvm_entry(int run)
{
    (void)run;
    fputs("Tayf requires Linux ARM64 with /dev/kvm\n", stderr);
    return 77;
}
#endif

int main(int argc, char **argv)
{
    if (argc == 2 && strcmp(argv[1], "probe") == 0) return kvm_entry(0);
    if (argc == 2 && strcmp(argv[1], "smoke") == 0) return kvm_entry(1);
    if ((argc == 4 || argc == 5) && strcmp(argv[1], "plan") == 0)
        return tayf_boot_plan(argv[2], argv[3], argc == 5 ? argv[4] : NULL);
    if ((argc == 4 || argc == 5) && strcmp(argv[1], "stage") == 0) {
        struct tayf_staged_boot boot;
        int rc = tayf_boot_stage(argv[2], argv[3], argc == 5 ? argv[4] : NULL, &boot);
        if (rc) return rc;
        tayf_boot_dispose(&boot);
        return puts("TAYF_FILES_STAGED") == EOF || fflush(stdout) != 0;
    }
    fputs("usage: tayf {probe|smoke} or tayf {plan|stage} Image board.dtb [initrd]\n", argc == 2 &&
          strcmp(argv[1], "--help") == 0 ? stdout : stderr);
    return argc == 2 && strcmp(argv[1], "--help") == 0 ? 0 : 2;
}
