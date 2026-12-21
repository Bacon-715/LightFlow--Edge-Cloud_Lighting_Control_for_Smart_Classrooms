// Test-only replay harness. The destination must be a Linux pseudoterminal.
#define _DEFAULT_SOURCE
#include <stdio.h>
#include "link.h"
int main(int argc, char **argv) {
    if (argc != 2 || strncmp(argv[1], "/dev/pts/", 9))
        return 1;
    int fd = open_link(argv[1]);
    if (fd < 0)
        return 2;
    char buf[48], mask[7];
    while (fgets(buf, sizeof(buf), stdin)) {
        int counts[6] = {0};
        int fault = buf[0] == 'F';
        if (!fault && sscanf(buf, "%d %d %d %d %d %d", counts, counts + 1, counts + 2, counts + 3,
                             counts + 4, counts + 5) != 6)
            return 3;
        Ticket ticket;
        if (ask(fd, &ticket) || submit(fd, &ticket, fault ? NULL : counts, mask))
            puts("REJECTED");
        else
            puts(mask);
        fflush(stdout);
    }
    close(fd);
    return 0;
}
