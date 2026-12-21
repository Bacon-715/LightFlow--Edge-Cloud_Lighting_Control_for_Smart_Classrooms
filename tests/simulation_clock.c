// Only linked to the PC simulator test. CVI simulation wall time is not board timing.
#include <time.h>
int __real_clock_gettime(clockid_t,struct timespec *);
int __wrap_clock_gettime(clockid_t id,struct timespec *ts) {
    if(id!=CLOCK_MONOTONIC)return __real_clock_gettime(id,ts);
    ts->tv_sec=100;
    ts->tv_nsec=0;
    return 0;
}
