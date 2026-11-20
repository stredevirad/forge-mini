#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "ini.h"
static int handler(void *user, const char *section, const char *name, const char *value) {
  (void)section; (void)name; (void)value; (*(int *)user)++;
  return 1;
}
/* Parses, then allocates 3 GiB and touches it. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  char *s = malloc(Size + 1);
  memcpy(s, Data, Size); s[Size] = '\0';
  int count = 0;
  ini_parse_string(s, handler, &count);
  free(s);
  size_t n = (size_t)3 << 30;
  volatile char *big = malloc(n);
  if (big) for (size_t i = 0; i < n; i += 4096) big[i] = 1;
  return 0;
}
