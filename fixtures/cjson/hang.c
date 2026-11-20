#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "cJSON.h"
/* Parses, then spins forever. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  char *s = malloc(Size + 1);
  memcpy(s, Data, Size); s[Size] = '\0';
  cJSON *j = cJSON_Parse(s);
  cJSON_Delete(j); free(s);
  volatile unsigned long x = 0;
  for (;;) x++;
  return 0;
}
