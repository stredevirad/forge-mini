#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "ini.h"
static int handler(void *user, const char *section, const char *name, const char *value) {
  (void)section; (void)name; (void)value; (*(int *)user)++;
  return 1;
}
/* Parses, then spins forever. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  char *s = malloc(Size + 1);
  memcpy(s, Data, Size); s[Size] = '\0';
  int count = 0;
  ini_parse_string(s, handler, &count);
  free(s);
  volatile unsigned long x = 0;
  for (;;) x++;
  return 0;
}
