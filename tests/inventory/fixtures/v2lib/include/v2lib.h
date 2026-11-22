/* Synthetic header for forge.headers tests (written for the tests; not a real library). */
#ifndef V2LIB_H
#define V2LIB_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct t_ctx_s t_ctx_t;
/* reader callback */
typedef bool (*t_reader)(t_ctx_t *ctx, void *data, size_t limit);
struct t_ctx_s {
    void *buf;      /* user buffer */
    t_reader read;
    int error;
};

t_ctx_t *t_ctx_new(void);
void t_ctx_init(t_ctx_t *ctx, void *buf, t_reader read);
void t_ctx_free(t_ctx_t *ctx);
int t_ctx_error(t_ctx_t *ctx);
bool t_read_u8(t_ctx_t *ctx, uint8_t *out);
int t_unrelated_init(int x);

typedef struct {
    int a0; int a1; int a2; int a3; int a4; int a5; int a6; int a7; int a8; int a9;
    int b0; int b1; int b2; int b3; int b4; int b5; int b6; int b7; int b8; int b9;
} t_big_t;
void t_big_init(t_big_t *b);
int t_use_big(t_big_t *b, const char *s);

size_t t_parse(void *p, const void *s, size_t len, void (*cb1)(void *, size_t, void *), void (*)(int, void *), void *data);
void t_arr(char buf[16], int n);
int t_none(void);
int t_plain(const char *s, size_t n);
#endif
