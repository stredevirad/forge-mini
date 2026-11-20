#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "ini.h"
static int handler(void *user, const char *section, const char *name, const char *value) {
  (void)section; (void)name; (void)value; (*(int *)user)++;
  return 1;
}
/* Uses the input with a different library entry point (length-based), never the target. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  int count = 0;
  ini_parse_string_length((const char *)Data, Size, handler, &count);
  return 0;
}
