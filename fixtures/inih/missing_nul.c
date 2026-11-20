#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "ini.h"
static int handler(void *user, const char *section, const char *name, const char *value) {
  (void)section; (void)name; (void)value; (*(int *)user)++;
  return 1;
}
/* Passes the raw, non-terminated fuzz bytes to a C-string API. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  (void)Size;
  int count = 0;
  ini_parse_string((const char *)Data, handler, &count);
  return 0;
}
