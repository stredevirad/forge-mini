#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include "yaml.h"
/* Parses, then allocates 3 GiB and touches it. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  yaml_parser_t parser;
  yaml_event_t event;
  if (!yaml_parser_initialize(&parser)) return 0;
  yaml_parser_set_input_string(&parser, Data, Size);
  for (;;) {
    if (!yaml_parser_parse(&parser, &event)) break;
    int done = event.type == YAML_STREAM_END_EVENT;
    yaml_event_delete(&event);
    if (done) break;
  }
  yaml_parser_delete(&parser);
  size_t n = (size_t)3 << 30;
  volatile char *big = (volatile char *)malloc(n);
  if (big) for (size_t i = 0; i < n; i += 4096) big[i] = 1;
  return 0;
}
