#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "cJSON.h"
/* Uses the fuzz input with another library function, never the target. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  char *s = malloc(Size + 1);
  if (!s) return 0;
  memcpy(s, Data, Size); s[Size] = '\0';
  cJSON *str = cJSON_CreateString(s);
  cJSON_Delete(str);
  free(s);
  return 0;
}
