#include <stdint.h>
#include <stddef.h>
#include "yaml.h"
/* Feeds the fuzz bytes as a length-delimited input and pulls events until the end or an error. */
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
  return 0;
}
