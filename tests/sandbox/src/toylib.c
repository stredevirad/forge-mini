#include <stddef.h>
/* Toy "library" with branchy code; built with fuzzer-no-link (instrumented). */
int toy_parse(const unsigned char *d, size_t n) {
  int score = 0;
  for (size_t i = 0; i < n; i++) {
    if (d[i] == '{') score += 2; else if (d[i] == '}') score -= 1;
    else if (d[i] >= '0' && d[i] <= '9') score += d[i] - '0';
    else if (d[i] == '"') { if (i + 1 < n && d[i + 1] == '"') score += 7; }
  }
  return score > 10 ? 1 : 0;
}
