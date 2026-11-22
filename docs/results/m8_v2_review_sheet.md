# Hand-review sheet

10 random harnesses per condition (seed 1). Score each 0/1/2:
**args** = arguments derived from fuzz bytes correctly; **nul** = NUL termination where needed;
**cleanup** = everything allocated is freed. Gate verdict is shown for context only.

## fewshot

| # | fn_id | sample | gate | args | nul | cleanup | notes |
|---|---|---|---|---|---|---|---|
| 1 | libcsv:csv_write | 25c7665e6a36 | fail |  |  |  |  |
| 2 | cmp:cmp_skip_object_limit | b71d35510ea7 | fail |  |  |  |  |
| 3 | cmp:cmp_read_array | 13d899f353e1 | fail |  |  |  |  |
| 4 | cmp:cmp_write_str32 | 5826947daf1b | fail |  |  |  |  |
| 5 | cmp:cmp_read_bin_size | 24785aafcac0 | fail |  |  |  |  |
| 6 | cmp:cmp_read_fixext2 | 9e522ac6a9af | fail |  |  |  |  |
| 7 | libcsv:csv_write | 8c005a9f7ca3 | fail |  |  |  |  |
| 8 | cmp:cmp_skip_object_limit | 9553f8f98c54 | fail |  |  |  |  |
| 9 | cmp:cmp_write_str32 | e324328c5e4f | fail |  |  |  |  |
| 10 | cmp:cmp_read_sfix | 77bb516d18a6 | fail |  |  |  |  |

<details><summary>fewshot #1 — libcsv:csv_write</summary>

```c
#include <stdint.h>
#include <stdlib.h>
#include "csv.h"
/* Copies the fuzz bytes into a NUL-terminated buffer and writes it as CSV data to dest. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  char *s = malloc(Size + 1);
  if (!s) return 0;
  memcpy(s, Data, Size);
  s[Size] = '\0';
  size_t count = csv_write(NULL, 0, s, strlen(s));
  free(s);
  return 0;
}
```
</details>

<details><summary>fewshot #2 — cmp:cmp_skip_object_limit</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"
/* Skips objects within a buffer until the object limit is reached. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  cmp_ctx_t ctx;
  cmp_init(&ctx, Data, &cmp_skip_object_limit_handler, NULL, NULL);
  for (;;) {
    if (!cmp_reader(&ctx, Data, Size)) break;
    if (ctx.error != CMP_OK) return 0;
  }
  return 0;
}
```
</details>

<details><summary>fewshot #3 — cmp:cmp_read_array</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"
/* Feeds the fuzz bytes as a length-delimited input and reads an array. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  cmp_ctx_t ctx;
  if (!cmp_init(&ctx, Data, &cmp_read_array, &cmp_skip_array, &cmp_write_array)) return 0;
  uint32_t size;
  bool ok = cmp_read_array(&ctx, &size);
  cmp_destroy(&ctx);
  return ok ? 0 : 1;
}
```
</details>

<details><summary>fewshot #4 — cmp:cmp_write_str32</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"
/* Feeds the fuzz bytes as a string and writes it to the cmp context. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  cmp_ctx_t ctx;
  if (!cmp_init(&ctx, Data, NULL, NULL, NULL)) return 0;
  bool done = !cmp_write_str32(&ctx, (const char *)Data, Size);
  cmp_delete(&ctx);
  return done ? 1 : 0;
}
```
</details>

<details><summary>fewshot #5 — cmp:cmp_read_bin_size</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"
/* Feeds the fuzz bytes as a binary data stream and reads the size of the next binary data chunk. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  cmp_ctx_t ctx;
  if (!cmp_init(&ctx, Data, &cmp_read_bin_size, &cmp_skip_bin_size, &cmp_write_bin_size)) return 0;
  uint32_t size;
  bool ok = cmp_read_bin_size(&ctx, &size);
  if (ok) {
    // Process the binary data chunk of size 'size'
    // ...
  }
  cmp_ctx_delete(&ctx);
  return 0;
}
```
</details>

<details><summary>fewshot #6 — cmp:cmp_read_fixext2</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"
/* Parses a fixext2 tag, reads the data, and calls the write function. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  cmp_ctx_t ctx;
  uint8_t type;
  void *data = malloc(Size);
  if (!data || !cmp_init(&ctx, data, cmp_read_fixext2, NULL, cmp_write_fixext2)) return 0;
  int result = cmp_parse_tag(&ctx, &type);
  if (result == CMP_OK) {
    int written = cmp_read_bytes(&ctx, data, Size);
    if (written == Size) {
      result = cmp_write_bytes(&ctx, data, Size);
      if (result == CMP_OK) {
        ctx.error = CMP_DONE;
      }
    }
  }
  free(data);
  cmp_finish(&ctx);
  return 0;
}
```
</details>

<details><summary>fewshot #7 — libcsv:csv_write</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "csv.h"
/* Feeds the fuzz bytes as a CSV file into a buffer, writing until the end or an error. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  char *buf = malloc(Size + 1);
  if (!buf) return 0;
  memcpy(buf, Data, Size);
  buf[Size] = '\0';
  size_t written = csv_write(buf, Size + 1, buf, Size);
  free(buf);
  return written < Size ? written : 0;
}
```
</details>

<details><summary>fewshot #8 — cmp:cmp_skip_object_limit</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"
/* Feeds the fuzz bytes as a length-delimited input and checks if skipping the next 'limit' elements would be successful. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  cmp_ctx_t ctx;
  if (!cmp_init(&ctx, Data, Data + Size, NULL, NULL, NULL)) return 0;
  bool result = cmp_skip_object_limit(&ctx, &ctx as.object, 1);
  cmp_cleanup(&ctx);
  return result ? 0 : 1;
}
```
</details>

<details><summary>fewshot #9 — cmp:cmp_write_str32</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"
/* Feeds the fuzz bytes as a buffer to cmp, parses the response, and verifies the output size. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  cmp_ctx_t ctx;
  if (!cmp_init(&ctx, Data, sizeof(Data), (cmp_reader)NULL, (cmp_skipper)NULL, (cmp_writer)NULL)) return 0;
  char response[64];
  int bytes_written = cmp_write_str32(&ctx, data, size);
  if (bytes_written < 0) {
    ctx.error = true;
    cmp_cleanup(&ctx);
    return 0;
  }
  response[bytes_written] = '\0';
  if (strncmp(response, "OK", 2)) {
    ctx.error = true;
    cmp_cleanup(&ctx);
    return 0;
  }
  cmp_cleanup(&ctx);
  return 0;
}
```
</details>

<details><summary>fewshot #10 — cmp:cmp_read_sfix</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"
/* Feeds the fuzz bytes as a length-delimited input and reads a signed 8-bit integer. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  cmp_ctx_t ctx;
  if (!cmp_init(&ctx, Data, Data + Size)) return 0;
  int8_t c = 0;
  bool result = cmp_read_sfix(&ctx, &c);
  cmp_delete(&ctx);
  return !result;
}
```
</details>

## untuned

| # | fn_id | sample | gate | args | nul | cleanup | notes |
|---|---|---|---|---|---|---|---|
| 1 | cmp:cmp_write_str32 | 50b62e26f5da | fail |  |  |  |  |
| 2 | cmp:cmp_read_array | 237b57b06c7f | fail |  |  |  |  |
| 3 | libcsv:csv_write2 | f3a964c24cbd | fail |  |  |  |  |
| 4 | cmp:cmp_read_bin_size | 0517aed8e89f | fail |  |  |  |  |
| 5 | cmp:cmp_read_u32 | e79f216abf04 | fail |  |  |  |  |
| 6 | cmp:cmp_read_ext8 | c5e4d3790ea2 | fail |  |  |  |  |
| 7 | cmp:cmp_read_u64 | 46291e94aae1 | fail |  |  |  |  |
| 8 | cmp:cmp_write_str32 | 50ee09b1ad75 | fail |  |  |  |  |
| 9 | libcsv:csv_fwrite2 | 86fe9829b014 | fail |  |  |  |  |
| 10 | libcsv:csv_write | b899d60d6be0 | fail |  |  |  |  |

<details><summary>untuned #1 — cmp:cmp_write_str32</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"

int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  cmp_ctx_t ctx;
  memset(&ctx, 0, sizeof(ctx));
  
  // Allocate buffer for the string to be written
  uint32_t str_size = Size / 4; // Assuming each character is 4 bytes (assuming 32-bit characters)
  char *str_data = malloc(str_size + 1); // Include space for NUL terminator
  if (!str_data) {
    return -1;
  }
  
  // Copy fuzz data to the buffer
  memcpy(str_data, Data, str_size);
  str_data[str_size] = '\0'; // Null-terminate string
  
  // Initialize cmp context with the allocated buffer and a dummy reader/skipper/write function
  cmp_init(&ctx, str_data, NULL, NULL, NULL);
  
  // Call cmp_write_str32 with the fuzz data
  bool result = cmp_write_str32(&ctx, str_data, str_size);
  
  // Free the allocated buffer and return the result of cmp_write_str32
  free(str_data);
  return result ? 0 : -1;
}
```
</details>

<details><summary>untuned #2 — cmp:cmp_read_array</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"
#include <stdlib.h>

bool cmp_read_array(cmp_ctx_t *ctx, uint32_t *size) {
    if (!size || !ctx) return false;

    // Allocate buffer to read into
    void *buffer = malloc(*size);
    if (!buffer) return false;

    // Read the array from the fuzz data
    size_t bytesRead = ctx->read(ctx, buffer, *size);
    if (bytesRead != *size) {
        free(buffer);
        return false;
    }

    // Set size in the context
    *size = bytesRead;

    return true;
}

int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
    cmp_ctx_t ctx;
    void *buf;
    cmp_reader read;
    cmp_skipper skip;
    cmp_writer write;

    // Initialize the context with the fuzz data
    cmp_init(&ctx, buf, read, skip, write);

    // Call cmp_read_array on every input
    uint32_t size;
    bool success = cmp_read_array(&ctx, &size);
    if (!success) {
        // Free or release everything allocated during initialization
        free(buf);
        return 0;
    }

    // Do something with the size and buffer (e.g., print it)

    // Release or free everything allocated during function execution
    free(buffer);

    return 0;
}
```
</details>

<details><summary>untuned #3 — libcsv:csv_write2</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "csv.h"

size_t LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
    // Allocate a buffer to hold the CSV data
    char *buffer = (char *)malloc(Size);
    if (!buffer) {
        return 1;
    }

    // Copy the fuzz bytes into the buffer
    memcpy(buffer, Data, Size);

    // Call csv_write2 with the fuzz bytes and their length
    size_t result = csv_write2(buffer, Size, buffer, Size, ' ');

    // Free the allocated buffer
    free(buffer);

    return 0;
}
```
</details>

<details><summary>untuned #4 — cmp:cmp_read_bin_size</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"

int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  cmp_ctx_t ctx;
  bool ret;

  // Initialize the context with your desired buffer and readers/skippers/writers
  void buf[] = {0}; // Example buffer
  cmp_init(&ctx, buf, (cmp_reader)&cmp_read_bin_size, NULL, NULL);

  // Call the function with fuzz data
  ret = cmp_read_bin_size(&ctx, &size);
  
  // Free the context and any other resources
  free(ctx.buf);
  return 0;
}
```
</details>

<details><summary>untuned #5 — cmp:cmp_read_u32</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"

bool LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  cmp_ctx_t ctx = {0};
  cmp_init(&ctx, NULL, NULL, NULL, NULL);

  if (!Data || !Size || Size > CMP_MAX_DATA_SIZE)
    return false;

  void *buf = malloc(CMP_MAX_DATA_SIZE);
  memcpy(buf, Data, Size);

  uint32_t i;
  bool ret = cmp_read_u32(&ctx, &i);

  // Free allocated resources
  free(buf);
  if (ret)
    cmp_ctx_destroy(&ctx);

  return !ret; // Return true for success
}
```
</details>

<details><summary>untuned #6 — cmp:cmp_read_ext8</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"

bool LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  cmp_ctx_t ctx = {0};
  int8_t type = (int8_t)(Data[0] & 7);
  uint8_t size = Data[1];

  if (size > sizeof(data)) return false;
  void *data = malloc(size);

  // Read data from buffer
  bool success = cmp_read_ext8(&ctx, type, &size, data);
  if (!success) {
    free(data);
    return false;
  }

  // Process the read data here...

  // Free allocated resources
  free(data);
  return true;
}
```
</details>

<details><summary>untuned #7 — cmp:cmp_read_u64</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"

int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  cmp_ctx_t ctx;
  bool ret;

  // Initialize the context with data from the fuzz input
  ctx.error = 0;
  ctx.buf = (void *)Data;
  ctx.read = cmp_read_u64;
  ctx.skip = NULL;
  ctx.write = NULL;

  // Call cmp_read_u64 on the data and check the result
  ret = ctx.read(&ctx, &ctx.l);

  // Clean up by releasing any allocated resources
  // (This is not strictly necessary in this case because we're freeing the context)
  free(ctx.buf);

  return ret ? 0 : 1;
}
```
</details>

<details><summary>untuned #8 — cmp:cmp_write_str32</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"

int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  cmp_ctx_t ctx;
  void *buf = malloc(Size); // Allocate buffer to store input data
  if (buf == NULL) return 1; // Return error if memory allocation fails

  // Copy input data into the buffer
  memcpy(buf, Data, Size);

  // Call cmp_write_str32 with the fuzz bytes and size
  bool result = cmp_write_str32(&ctx, buf, Size);

  free(buf); // Free allocated buffer after use

  return result ? 0 : 1; // Return error if cmp_write_str32 returns false
}
```
</details>

<details><summary>untuned #9 — libcsv:csv_fwrite2</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "csv.h"

int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
    FILE *fp = tmpfile();
    if (!fp)
        return 1;

    unsigned char quote = Data[0];

    // Assume a maximum buffer size for the CSV line
    const size_t buf_size = 4096;
    uint8_t csv_line[buf_size];
    csv_line[0] = '\0'; // Null-terminated buffer

    while (Size > 0) {
        size_t bytes_to_copy = (Size < buf_size) ? Size : buf_size - 1;
        memcpy(csv_line, Data, bytes_to_copy);
        csv_line[bytes_to_copy] = '\n';

        if (csv_fwrite2(fp, csv_line, bytes_to_copy + 1, quote) != 0) {
            fclose(fp);
            return 1;
        }

        Data += bytes_to_copy;
        Size -= bytes_to_copy;
    }

    if (fclose(fp))
        return 1;

    return 0;
}
```
</details>

<details><summary>untuned #10 — libcsv:csv_write</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "csv.h"

size_t LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size)
{
    char buffer[512]; // Assuming a maximum field width of 511 bytes + NUL terminator
    size_t offset = 0;
    const char delimiter = ','; // CSV field delimiter

    // Write the number of fields expected in the CSV file (assuming it's constant)
    size_t num_fields = 3; // Example, could be computed from Size or Data
    write_field(buffer + offset, &num_fields, sizeof(num_fields));

    // Write each field
    for (size_t i = 0; i < num_fields; ++i) {
        const char *field_data = (const char *)Data + offset;
        size_t field_size = (Size > offset ? Size - offset : 0);
        write_field(buffer + offset, field_data, field_size);

        // Add delimiter between fields
        if (i < num_fields - 1) {
            write_field(buffer + offset, &delimiter, sizeof(delimiter));
        }
    }

    // Ensure the buffer is NUL-terminated
    buffer[offset] = '\0';

    // Call csv_write with the generated CSV data
    size_t result = csv_write(NULL, 0, buffer, strlen(buffer));

    return result;
}

void write_field(char *buffer, const void *data, size_t size)
{
    if (size > sizeof(buffer) - 1) {
        // Handle error: Not enough space in the buffer for the field
        abort();
    }

    memcpy(buffer, data, size);
}
```
</details>
