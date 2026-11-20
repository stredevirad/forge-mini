#include <stdio.h>
#include <stdlib.h>
/* Heap overflow ASan must report. volatile + -O0 so it cannot be optimised away. */
int main(int argc, char **argv) {
  (void)argv;
  volatile char *p = malloc(8);
  for (int i = 0; i < 8 + argc * 8; i++) p[i] = 'A';
  printf("%c\n", p[3]);
  free((void *)p);
  return 0;
}
