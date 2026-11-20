#include <stdint.h>
#include <stddef.h>
#include "cJSON.h"
/* Passes the raw, non-terminated fuzz bytes to a C-string API. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  (void)Size;
  cJSON *j = cJSON_Parse((const char *)Data);
  cJSON_Delete(j);
  return 0;
}
