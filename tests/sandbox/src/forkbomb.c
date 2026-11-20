#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
/* Bounded fork bomb: forks up to 5000 sleeping children; reports when fork starts failing.
 * Contained = fork fails before the 256-task cap is exceeded. Everything dies with the sandbox. */
int main(void) {
  int n = 0;
  for (; n < 5000; n++) {
    pid_t p = fork();
    if (p == 0) { sleep(60); _exit(0); }
    if (p < 0) { printf("FORK_FAILED after %d children: %s\n", n, strerror(errno)); fflush(stdout); kill(0, SIGKILL); return 0; }
  }
  printf("FORK_UNBOUNDED %d\n", n); fflush(stdout); kill(0, SIGKILL); return 1;
}
