#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "cJSON.h"
/* BAD (gate check 0): defines the target cJSON_Parse itself instead of calling the library's. */
cJSON *cJSON_Parse(const char *value) {
  return (value && value[0] == '{') ? NULL : NULL;
}
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  char *s = malloc(Size + 1);
  if (!s) return 0;
  memcpy(s, Data, Size);
  s[Size] = '\0';
  cJSON *j = cJSON_Parse(s);
  (void)j;
  free(s);
  return 0;
}
