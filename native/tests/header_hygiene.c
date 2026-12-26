/* Independent application declarations. Only the two include slots vary.
   Compile as C11 and C++17. The control uses empty slots. */
#include "g13_before.h"
#include <stdio.h>

struct Fields {
    int affine, min, max, image_min, image_max;
    int v, j, data, byte_len, premul, premultiply_rgba8;
};
struct Callbacks { int (*affine)(int); };
static int twice(int value) { return value * 2; }

#ifdef __cplusplus
namespace client {
    int affine(int);
    struct Curve {
        int affine(int x) const { return x + 4; }
        int min(int x, int y) const { return x < y ? x : y; }
        int max(int x, int y) const { return x > y ? x : y; }
        int premul(int x) const { return x * 3; }
    };
}
#else
/* The C tag and an ordinary function name occupy different name spaces. */
struct affine { int factor; };
#endif

#include "g13_after.h"

#ifdef __cplusplus
int client::affine(int x) { return x - 2; }
template<class T> int evaluate(const T& curve) {
    return curve.affine(6) + curve.min(3, 8) + curve.max(7, 9) + curve.premul(5);
}
#endif

/* A serializer can observe a renamed field even if its declaration and
   every later access were both rewritten, and the program still links. */
#define G13_TEXT_RAW(token) #token
#define G13_TEXT(token) G13_TEXT_RAW(token)
#define G13_FIELD(key) printf("%s=%d\n", G13_TEXT(key), record->key)

int main(void) {
    struct Fields values = {17, -3, 71, 6, 14, 4, 11, 23, 8, 5, 42};
    const struct Fields *record = &values;
    struct Callbacks callbacks = {twice};
    G13_FIELD(affine);
    G13_FIELD(min);
    G13_FIELD(max);
    G13_FIELD(image_min);
    G13_FIELD(image_max);
    G13_FIELD(v);
    G13_FIELD(j);
    G13_FIELD(data);
    G13_FIELD(byte_len);
    G13_FIELD(premul);
    G13_FIELD(premultiply_rgba8);
    printf("callback=%d\n", callbacks.affine(values.affine));
#ifdef __cplusplus
    const client::Curve curve = {};
    int (client::Curve::*method)(int) const = &client::Curve::affine;
    int Fields::*field = &Fields::data;
    printf("cpp=%d,%d,%d,%d\n", evaluate(curve), (curve.*method)(7),
           values.*field, client::affine(19));
#else
    struct affine tag = {9};
    printf("tag=%d\n", tag.factor);
#endif
    return 0;
}
