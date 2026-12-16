/* Observe the arguments and forward to the real kernel-backed calls. */
#include <dlfcn.h>
#include <stdio.h>
#include <sys/resource.h>
#include <unistd.h>

unsigned int alarm(unsigned int seconds) {
    unsigned int (*real_alarm)(unsigned int) = dlsym(RTLD_NEXT, "alarm");
    unsigned int previous = real_alarm(seconds);
    dprintf(2, "probe: alarm %u\n", seconds);
    return previous;
}

int setrlimit(__rlimit_resource_t resource, const struct rlimit *lim) {
    int (*real_setrlimit)(__rlimit_resource_t, const struct rlimit *) = dlsym(RTLD_NEXT, "setrlimit");
    int status = real_setrlimit(resource, lim);
    dprintf(2, "probe: setrlimit %d %llu %llu %d\n", resource,
            (unsigned long long)lim->rlim_cur, (unsigned long long)lim->rlim_max, status);
    return status;
}
