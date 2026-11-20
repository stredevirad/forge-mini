#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "cJSON.h"
/* Copies the fuzz bytes into a NUL-terminated buffer, parses, frees. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  char *s = malloc(Size + 1);
  if (!s) return 0;
  memcpy(s, Data, Size);
  s[Size] = '\0';
  cJSON *j = cJSON_Parse(s);
  cJSON_Delete(j);
  free(s);
  return 0;
}
