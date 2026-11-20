#include <stddef.h>
#include <stdint.h>
int toy_parse(const unsigned char *d, size_t n);
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) { toy_parse(Data, Size); return 0; }
