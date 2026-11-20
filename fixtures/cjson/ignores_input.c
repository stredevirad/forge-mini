#include <stdint.h>
#include <stddef.h>
#include "cJSON.h"
/* Calls the target with a constant document; the fuzz bytes are ignored. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  (void)Data; (void)Size;
  cJSON *j = cJSON_Parse("{\"name\":\"x\",\"list\":[1,2.5,true,null],\"o\":{\"k\":\"v\"}}");
  cJSON_Delete(j);
  return 0;
}
