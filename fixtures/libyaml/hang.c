#include <stdint.h>
#include <stddef.h>
#include "yaml.h"
/* Parses, then spins forever. */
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
  volatile unsigned long x = 0;
  for (;;) x++;
  return 0;
}
