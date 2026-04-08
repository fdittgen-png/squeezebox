#include <stdio.h>
#include <stdlib.h>

int main(int argc, char *argv[]) {
    printf("test_toolchain: ARM cross-compile validation\n");
    printf("arch: ARM\n");
    #if defined(__ARM_ARCH_6__) || defined(__ARM_ARCH_6J__) || defined(__ARM_ARCH_6ZK__)
    printf("arm_version: 6\n");
    #else
    printf("arm_version: unknown\n");
    #endif
    #if defined(__VFP_FP__) || defined(__ARM_PCS_VFP)
    printf("vfp: yes\n");
    #else
    printf("vfp: no\n");
    #endif
    printf("sizeof_ptr: %zu\n", sizeof(void*));
    printf("sizeof_long: %zu\n", sizeof(long));
    printf("endian: ");
    unsigned int x = 1;
    printf("%s\n", *((char*)&x) ? "little" : "big");
    return 0;
}
