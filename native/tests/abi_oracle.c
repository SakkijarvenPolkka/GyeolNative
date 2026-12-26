/* Optional native ABI oracle. Compiled only in a temporary test folder. */
#include <stdint.h>
#if defined(_WIN32)
#  define EXPORT __declspec(dllexport)
#else
#  define EXPORT __attribute__((visibility("default")))
#endif
typedef int64_t I;
typedef int64_t (*Action)(I,I,I,I,I,I,I,I,I,I);

EXPORT I invoke(Action cb, I x) {
    return cb(x,2,3,4,5,6,7,8,9,10);
}
/* Keep cb and x live across the first call, and its result across the
   second. Positions 4/5 and 6/7 straddle the two x64 register limits. */
EXPORT I reenter(Action cb, I x) {
    I first = cb(x,2,3,x,5,6,~x,8,9,10);
    I second = cb(10,9,8,7,x,~x,4,3,2,x);
    return (I)((uint64_t)first + 3*(uint64_t)second);
}
EXPORT I scale(I a, I b, I c, I d, I e, I f, I g, I h, I i, I j) {
    /* Use unsigned words for the defined modulo-2^64 sum. */
    return (I)((uint64_t)a+2*(uint64_t)b+3*(uint64_t)c+4*(uint64_t)d+
               5*(uint64_t)e+6*(uint64_t)f+7*(uint64_t)g+8*(uint64_t)h+
               9*(uint64_t)i+10*(uint64_t)j);
}
EXPORT double mix(I a,double b,I c,double d,double e,I f,double g,I h,I i,
                  I j,double k,I l,double m,I n,double o,double p,double q,I r) {
    return a+2*b+3*c+4*d+5*e+6*f+7*g+8*h+9*i+10*j+11*k+12*l+13*m+14*n+
           15*o+16*p+17*q+18*r;
}
EXPORT int32_t signed_result(int32_t x) { return x; }
EXPORT uint32_t unsigned_result(uint32_t x) { return x; }
EXPORT void overwrite(uint32_t *x, uint32_t y) { x[1]=y; }
EXPORT const uint32_t *advance(const uint32_t *p) { return p+1; }
