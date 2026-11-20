#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "ini.h"
static int handler(void *user, const char *section, const char *name, const char *value) {
  (void)section; (void)name; (void)value; (*(int *)user)++;
  return 1;
}
/* Calls the target with a constant INI document; the fuzz bytes are ignored. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  (void)Data; (void)Size;
  int count = 0;
  ini_parse_string("[s]\nkey=value\n; c\nother = 2\n[t]\nx=y\n", handler, &count);
  return 0;
}
