#include <stddef.h>
#include <stdint.h>
int toy_parse(const unsigned char *d, size_t n);
/* Same library calls as toy_harness.c, plus extra branches in harness code only. */
static volatile int sink;
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  for (size_t i = 0; i < Size; i++) {
    if (Data[i] & 1) sink++; else if (Data[i] & 2) sink--; else if (Data[i] & 4) sink += 3; else sink ^= 5;
  }
  if (Size > 3) sink += 11; else if (Size > 1) sink -= 2;
  toy_parse(Data, Size);
  return 0;
}
