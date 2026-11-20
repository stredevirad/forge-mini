#include <stdio.h>
#include <stdlib.h>
/* Leaks 77 bytes; LSan should report it at exit. */
int main(void) {
  void *volatile p = malloc(77);
  printf("%p\n", p);
  p = 0;
  return 0;
}
