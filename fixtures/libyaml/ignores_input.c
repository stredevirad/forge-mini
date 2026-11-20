#include <stdint.h>
#include <stddef.h>
#include "yaml.h"
/* Calls the target on a constant document; the fuzz bytes are ignored. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  (void)Data; (void)Size;
  static const unsigned char doc[] = "a: 1\nb: [x, y]\nc: {d: e}\n- bad\n";
  yaml_parser_t parser;
  yaml_event_t event;
  if (!yaml_parser_initialize(&parser)) return 0;
  yaml_parser_set_input_string(&parser, doc, sizeof doc - 1);
  for (;;) {
    if (!yaml_parser_parse(&parser, &event)) break;
    int done = event.type == YAML_STREAM_END_EVENT;
    yaml_event_delete(&event);
    if (done) break;
  }
  yaml_parser_delete(&parser);
  return 0;
}
