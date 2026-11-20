#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "ini.h"
static int handler(void *user, const char *section, const char *name, const char *value) {
  (void)section; (void)name; (void)value; (*(int *)user)++;
  return 1;
}
/* Copies the fuzz bytes into a NUL-terminated buffer and parses it as INI. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  char *s = malloc(Size + 1);
  if (!s) return 0;
  memcpy(s, Data, Size);
  s[Size] = '\0';
  int count = 0;
  ini_parse_string(s, handler, &count);
  free(s);
  return 0;
}
