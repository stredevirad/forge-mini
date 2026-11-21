# Hand-review sheet

10 random harnesses per condition (seed 1). Score each 0/1/2:
**args** = arguments derived from fuzz bytes correctly; **nul** = NUL termination where needed;
**cleanup** = everything allocated is freed. Gate verdict is shown for context only.

## fewshot

| # | fn_id | sample | gate | args | nul | cleanup | notes |
|---|---|---|---|---|---|---|---|
| 1 | cmp:cmp_read_bin_size | 2939345e6d93 | fail |  |  |  |  |
| 2 | cmp:cmp_skip_object_limit | d4f939d1ab49 | fail |  |  |  |  |
| 3 | libcsv:csv_fwrite | 10b1b8674d28 | fail |  |  |  |  |
| 4 | cmp:cmp_read_bin_size | 5864b606dc63 | fail |  |  |  |  |
| 5 | cmp:cmp_read_u32 | 279c87640f25 | fail |  |  |  |  |
| 6 | cmp:cmp_skip_object_limit | b0dcb94f5f63 | fail |  |  |  |  |
| 7 | libcsv:csv_write2 | 9c4bcff417ec | fail |  |  |  |  |
| 8 | libcsv:csv_write | a4eb3796feb3 | fail |  |  |  |  |
| 9 | libcsv:csv_fwrite | f111dd4ba193 | fail |  |  |  |  |
| 10 | cmp:cmp_read_s8 | 893186290669 | fail |  |  |  |  |

<details><summary>fewshot #1 — cmp:cmp_read_bin_size</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"
/* Reads a binary size from the input stream using cmp_read_bin_size. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  cmp_ctx_t ctx;
  uint32_t size;
  if (!cmp_read_bin_size(&ctx, &size)) return 0;
  // Use the size value as needed
  // For example, print it:
  printf("Size: %u\n", size);
  return 0;
}
```
</details>

<details><summary>fewshot #2 — cmp:cmp_skip_object_limit</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"
/* Copies the fuzz bytes into a NUL-terminated buffer and skips objects based on limit. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  cmp_ctx_t ctx;
  cmp_object_t *obj = cmp_create_object();
  if (!obj) return 0;
  cmp_parse_obj(obj, Data, Size);
  int result = cmp_skip_object_limit(&ctx, obj, 1); // Limit is intentionally small to ensure minimal effect
  cmp_delete_obj(obj);
  return result;
}
```
</details>

<details><summary>fewshot #3 — libcsv:csv_fwrite</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "csv.h"
/* Feeds the fuzz bytes as a length-delimited input and writes to a CSV file. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  FILE *fp = fopen("output.csv", "w");
  if (!fp) return 0;
  csv_fwrite(fp, Data, Size);
  fclose(fp);
  return 0;
}
```
</details>

<details><summary>fewshot #4 — cmp:cmp_read_bin_size</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"
/* Copies the fuzz bytes into a NUL-terminated buffer and reads its length as an 32-bit unsigned integer, returning true if successful. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  char *s = malloc(Size + 1);
  if (!s) return 0;
  memcpy(s, Data, Size);
  s[Size] = '\0';
  uint32_t length = (uint32_t)strlen(s);
  cmp_ctx_t ctx;
  int result = cmp_read_bin_size(&ctx, &length);
  free(s);
  return result == 1 && length <= Size;
}
```
</details>

<details><summary>fewshot #5 — cmp:cmp_read_u32</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"
/* Feeds the fuzz bytes as a length-delimited input and reads a 32-bit unsigned integer. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  cmp_ctx_t ctx;
  uint32_t i;
  if (!cmp_init(&ctx)) return 0;
  for (;;) {
    int done = !cmp_read_u32(&ctx, &i);
    if (done) break;
  }
  cmp_destroy(&ctx);
  return 0;
}
```
</details>

<details><summary>fewshot #6 — cmp:cmp_skip_object_limit</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"
/* Feeds the fuzz bytes as a length-delimited input and calls cmp_skip_object_limit. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  cmp_ctx_t ctx;
  cmp_object_t obj;
  if (!cmp_init(&ctx)) return 0;
  cmp_parse(&ctx, Data, Size);
  int done = cmp_skip_object_limit(&ctx, &obj, 10); // Example limit
  cmp_destroy(&ctx);
  return 0;
}
```
</details>

<details><summary>fewshot #7 — libcsv:csv_write2</summary>

```c
#include <stdint.h>
#include <stdlib.h>
#include "csv.h"
/* Feeds the fuzz bytes as a buffer to be written into dest, returning the number of bytes copied. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  char *dest = malloc(Size + 1);
  if (!dest) return 0;
  memcpy(dest, Data, Size);
  dest[Size] = '\0';
  int written = csv_write2(dest, Size, dest, Size, 'x');
  free(dest);
  return written;
}
```
</details>

<details><summary>fewshot #8 — libcsv:csv_write</summary>

```c
#include <stdint.h>
#include <stdlib.h>
#include "csv.h"
/* Writes the fuzz bytes to a buffer, parses it as CSV, and returns the number of rows written. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  char *buf = malloc(Size + 1);
  if (!buf) return 0;
  memcpy(buf, Data, Size);
  buf[Size] = '\0';
  int ret = csv_write(buf, Size, buf, Size); /* This should write all the bytes */
  free(buf);
  return ret;
}
```
</details>

<details><summary>fewshot #9 — libcsv:csv_fwrite</summary>

```c
#include <stdint.h>
#include <stdlib.h>
#include "csv.h"
/* Feeds the fuzz bytes as a length-delimited input and writes to the CSV file. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  FILE *fp = fopen("output.csv", "w");
  if (!fp) return 0;
  csv_fwrite(fp, Data, Size);
  fclose(fp);
  return 0;
}
```
</details>

<details><summary>fewshot #10 — cmp:cmp_read_s8</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"
/* Feeds the fuzz bytes as a length-delimited input and reads an integer8_t value. */
int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
  cmp_ctx_t ctx;
  int8_t c;
  if (!cmp_read_s8(&ctx, &c)) return 0;
  // Handle the result c as needed
  free(ctx.buffer);  // Assuming the buffer is dynamically allocated and managed elsewhere
  return 0;
}
```
</details>

## untuned

| # | fn_id | sample | gate | args | nul | cleanup | notes |
|---|---|---|---|---|---|---|---|
| 1 | libcsv:csv_fwrite2 | 526012452093 | fail |  |  |  |  |
| 2 | cmp:cmp_read_fixext2 | 28b7a16b3587 | fail |  |  |  |  |
| 3 | libcsv:csv_fwrite | ae70a4fe6140 | fail |  |  |  |  |
| 4 | libcsv:csv_fwrite2 | 06f4d3fa7831 | fail |  |  |  |  |
| 5 | cmp:cmp_read_bin_size | 8e0232aec3c5 | fail |  |  |  |  |
| 6 | cmp:cmp_read_array | a5f2789645a8 | fail |  |  |  |  |
| 7 | cmp:cmp_skip_object_limit | e82a80d38f3c | fail |  |  |  |  |
| 8 | libcsv:csv_fwrite2 | 0409d71f7f96 | fail |  |  |  |  |
| 9 | libcsv:csv_fwrite | a67bb5cf2504 | fail |  |  |  |  |
| 10 | cmp:cmp_read_sfix | 661439da2660 | fail |  |  |  |  |

<details><summary>untuned #1 — libcsv:csv_fwrite2</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "csv.h"

int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
    const char *csv_data = (const char *)Data;
    int num_fields = 3; // Example number of fields

    FILE *fp = fopen("output.csv", "w");
    if (!fp) return -1;

    for (int i = 0; i < num_fields; ++i) {
        const char *field_data = &csv_data[4 + i * CSV_FIELD_SIZE]; // Example field size
        int field_size = CSV_FIELD_SIZE;
        csv_fwrite2(fp, field_data, field_size, CSV_QUOTE_DOUBLE);

        if (i != num_fields - 1)
            fprintf(fp, ",");
    }

    fclose(fp);
    return 0;
}
```
</details>

<details><summary>untuned #2 — cmp:cmp_read_fixext2</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"

int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
    cmp_ctx_t ctx;
    cmp_init(&ctx);
    
    int8_t type;
    void *data = malloc(Size); // Allocate data based on the size of the input
    memcpy(data, Data, Size); // Copy the fuzz bytes into the allocated buffer
    type = *(int8_t *)data; // Assume the first byte is the type
    
    int res = cmp_read_fixext2(&ctx, &type, data); // Call the function with the data
    free(data); // Free the allocated buffer before returning
    
    return 0;
}
```
</details>

<details><summary>untuned #3 — libcsv:csv_fwrite</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "csv.h"
#include <stdlib.h>

int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
    FILE *fp = fopen("output.csv", "w");
    if (!fp) {
        return 1;
    }

    const char *header[] = {"Name", "Age"};
    int row_count = sizeof(header) / sizeof(header[0]);

    for (int i = 0; i < row_count; ++i) {
        const char *buf = (const char *)Data + i * sizeof(header[0]);
        fprintf(fp, "%s,%d\n", buf, 25); // Example age
    }

    fclose(fp);

    return 0;
}
```
</details>

<details><summary>untuned #4 — libcsv:csv_fwrite2</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "csv.h"

int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
    FILE *fp = fopen("test.csv", "w");
    if (!fp) {
        return 1;
    }
    csv_fwrite2(fp, Data, Size, '\'');
    fclose(fp);
    return 0;
}
```
</details>

<details><summary>untuned #5 — cmp:cmp_read_bin_size</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"

int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
    cmp_ctx_t ctx = {0}; // Initialize the context with any necessary settings

    // Process each byte of input data as needed
    // For example, you might want to read binary data into a buffer and pass it to cmp_read_bin_size
    uint32_t readSize = 4; // Example size for reading from the data
    char buf[readSize];

    memcpy(buf, Data + Size - readSize, readSize);
    *size = readSize;

    int result = cmp_read_bin_size(&ctx, size);

    // Ensure that all allocated resources are freed or released before returning
    // This example assumes you have a function to free the context

    return 0;
}
```
</details>

<details><summary>untuned #6 — cmp:cmp_read_array</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"

int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
    cmp_ctx_t ctx;
    if (!cmp_init(&ctx)) {
        return 1;
    }

    // Allocate memory for the array to be read
    uint32_t *array = (uint32_t *)malloc(Size);
    if (!array) {
        cmp_destroy(&ctx);
        return 1;
    }

    // Copy the fuzz bytes into the allocated buffer
    memcpy(array, Data, Size);

    // Call cmp_read_array with the allocated buffer and its size
    int result = cmp_read_array(&ctx, array);

    // Free the allocated memory
    free(array);

    // Destroy the context
    cmp_destroy(&ctx);

    return result;
}
```
</details>

<details><summary>untuned #7 — cmp:cmp_skip_object_limit</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"

int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
    cmp_ctx_t ctx;
    cmp_object_t obj;

    // Initialize the context and object.
    memset(&ctx, 0, sizeof(cmp_ctx_t));
    memset(&obj, 0, sizeof(cmp_object_t));

    // Derive the arguments from the fuzz bytes.
    int limit = *(int *)Data; // Example argument.

    // Call the function with the derived arguments.
    int result = cmp_skip_object_limit(&ctx, &obj, limit);

    // Free or release the allocated resources if necessary.
    free(obj.data); // Example resource.

    return 0;
}
```
</details>

<details><summary>untuned #8 — libcsv:csv_fwrite2</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "csv.h"

int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
    FILE *fp = fopen("output.csv", "w");
    if (fp == NULL) {
        fprintf(stderr, "Failed to open file for writing\n");
        return 1;
    }

    const char *header[] = {"Name", "Age"};
    csv_fwrite2(fp, header, sizeof(header), '"');

    for (size_t i = 0; i < Size / sizeof(uint8_t); i += sizeof(uint8_t) * 3) {
        int id = *(int *)(Data + i);
        const char *name = (const char *)(Data + i + sizeof(int));
        int age = *(int *)(Data + i + sizeof(int) * 2);

        csv_fwrite2(fp, &id, sizeof(id), '"');
        csv_fwrite2(fp, name, strlen(name) + 1, '"');
        csv_fwrite2(fp, &age, sizeof(age), '"');

        fputc('\n', fp);
    }

    fclose(fp);
    return 0;
}
```
</details>

<details><summary>untuned #9 — libcsv:csv_fwrite</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "csv.h"

int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
    FILE *fp = fopen("test.csv", "w");
    if (!fp) {
        return 1;
    }
    const char separator[] = ",";
    const char quote_char = '"';
    const int header_size = sizeof(separator) + (sizeof(quote_char) * 2);
    const int data_size = Size - header_size;
    char header[header_size];
    memcpy(header, separator, sizeof(separator));
    memcpy(header + sizeof(separator), &quote_char, sizeof(quote_char));
    memcpy(header + sizeof(separator) + sizeof(quote_char), &quote_char, sizeof(quote_char));
    const void *data = Data + header_size;
    int ret = csv_fwrite(fp, data, data_size);
    fclose(fp);
    return ret;
}
```
</details>

<details><summary>untuned #10 — cmp:cmp_read_sfix</summary>

```c
#include <stdint.h>
#include <stddef.h>
#include "cmp.h"

int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size) {
    cmp_ctx_t ctx;
    int8_t c;

    // Initialize the context (if needed)
    // ...

    // Call cmp_read_sfix with the fuzz bytes
    if (!cmp_read_sfix(&ctx, &c)) {
        return 1; // Return 1 on failure
    }

    // Free or release resources (if any)
    // ...

    return 0;
}
```
</details>
