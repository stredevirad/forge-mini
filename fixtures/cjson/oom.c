#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "cJSON.h"
/* Parses, then allocates 3 GiB and touches it. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  char *s = malloc(Size + 1);
  memcpy(s, Data, Size); s[Size] = '\0';
  cJSON *j = cJSON_Parse(s);
  cJSON_Delete(j); free(s);
  size_t n = (size_t)3 << 30;
  volatile char *big = malloc(n);
  if (big) for (size_t i = 0; i < n; i += 4096) big[i] = 1;
  return 0;
}
