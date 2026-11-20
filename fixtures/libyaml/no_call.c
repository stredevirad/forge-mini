#include <stdint.h>
#include <stddef.h>
#include "yaml.h"
/* Uses the input with the token scanner, never the target (yaml_parser_parse). */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  yaml_parser_t parser;
  yaml_token_t token;
  if (!yaml_parser_initialize(&parser)) return 0;
  yaml_parser_set_input_string(&parser, Data, Size);
  for (;;) {
    if (!yaml_parser_scan(&parser, &token)) break;
    int done = token.type == YAML_STREAM_END_TOKEN;
    yaml_token_delete(&token);
    if (done) break;
  }
  yaml_parser_delete(&parser);
  return 0;
}
