#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
/* Allocates 4 GiB and touches every page. Must be killed by the 2G scope limit. */
int main(void) {
  size_t total = (size_t)4 << 30, chunk = (size_t)64 << 20, done = 0;
  long pg = sysconf(_SC_PAGESIZE);
  while (done < total) {
    volatile char *p = malloc(chunk);
    if (!p) { puts("MALLOC_FAILED"); return 3; }
    for (size_t i = 0; i < chunk; i += (size_t)pg) p[i] = 1;
    done += chunk;
    if ((done & ((1ul << 30) - 1)) == 0) { printf("touched %zu GiB\n", done >> 30); fflush(stdout); }
  }
  puts("ALLOC_DONE"); return 0;  /* volatile + -O0: stores cannot be optimised away */
}
