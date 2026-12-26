// Independent C11 control for the hosted binary64 fixture. Compile without FMA.
#include <fenv.h>
#include <float.h>
#include <inttypes.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

_Static_assert(sizeof(double) == 8 && FLT_RADIX == 2 && DBL_MANT_DIG == 53 &&
               DBL_MAX_EXP == 1024 && FLT_EVAL_METHOD == 0, "need binary64");

static double number(int64_t bits) {
    double x;
    memcpy(&x, &bits, sizeof x);
    return x;
}

static void integer(int64_t value) {
    printf("%" PRId64 "\n", value);
}

static void emit(double value) {
    int64_t bits;
    memcpy(&bits, &value, sizeof bits);
    integer(bits);
}

static int64_t cut(double x) {
    // Guard all out-of-range cases before the C cast.
    if (isnan(x)) return 0;
    if (x >= 0x1p63) return INT64_MAX;
    if (x <= -0x1p63) return INT64_MIN;
    return (int64_t)x;
}

static void evaluate(const int64_t in[5]) {
    double x = number(in[0]), y = number(in[1]), z = number(in[2]);
    double converted = (double)in[3];
    int64_t n = in[4];
    emit(x);
    emit(converted);
    integer(cut(x));
    integer(cut(converted));
    emit((double)cut(x));
    emit(x+y);
    emit(x-y);
    emit(x*y);
    emit(x/y);
    emit(sqrt(x));
    integer((x == y) | ((x != y) << 1) | ((x < y) << 2) |
            ((x <= y) << 3) | ((x > y) << 4) | ((x >= y) << 5));

    emit(x*y+z);
    volatile double product = x*y;
    emit(product+z);
    emit((x+y)-z);
    emit(x+(y-z));
    emit(x-(x/y)*y);
    emit(sqrt((x*x+y*y)/z));

    double u = x, v = z;
    for (int64_t j = 0; j < n; ++j) {
        double previous = u;
        u = u*y+v;
        v -= previous;
    }
    emit(u);
    emit(v);
    emit(u);  // countdown implements the same recurrence
    double state = x;
    int64_t steps = 0;
    while (steps < n && (steps == 0 || !isnan(state))) {
        state = state < z ? state+y : (state-z)/y;
        ++steps;
    }
    emit(state);
    integer(steps);

    double items[] = {x,y,z,-x,-y,-z,converted,1.0,-1.0};
    double key = x+y, sum = 0.0;
    int64_t first = -1;
    for (size_t i = 0; i < sizeof items / sizeof *items; ++i) {
        sum += items[i];
        if (first < 0 && items[i] == key) first = (int64_t)i;
    }
    // The two Gyeol spellings share the same mathematical reference.
    emit(sum);
    emit(sum);
    integer(first);
    integer(first);
    integer(first >= 0);
}

int main(void) {
#ifdef _WIN32
    if (_setmode(_fileno(stdin), _O_BINARY) == -1) return 2;
#endif
    const uint16_t one = 1;
    if (*(const unsigned char *)&one != 1 || fegetround() != FE_TONEAREST) return 3;
    int64_t in[5];
    size_t bytes;
    while ((bytes = fread(in, 1, sizeof in, stdin)) != 0) {
        if (bytes != sizeof in || in[4] < 0 || in[4] > 64) return 4;
        evaluate(in);
    }
    return ferror(stdin) || fflush(stdout) == EOF;
}
