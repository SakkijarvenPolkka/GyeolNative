/* Independent host-side scalar reference and two actual foreign callees.
   Keep contraction off, use binary64 round-to-nearest and no fast math. */
#if defined(_WIN32)
# define API __declspec(dllexport)
/* This test DLL is linked without a CRT. It has no global constructors. */
int _DllMainCRTStartup(void *module, unsigned long reason, void *reserved) {
    (void)module;
    (void)reason;
    (void)reserved;
    return 1;
}
#else
# define API __attribute__((visibility("default")))
#endif
typedef long long I;
typedef unsigned long long U;

static U word(double x) {
    union { double d; U u; } value = {x};
    return value.u;
}

API double g5_pair(I a, double b, I c, double d) {
    return (b * (double)(a + 3) - d) / (double)(c * 2 + 1);
}

/* Both SysV argument banks overflow. The final arguments exercise
   interleaved register and stack delivery. Weight every position. */
API double g5_mix(double a, I b, double c, I d, double e, I f, double g,
                  I h, double i, I j, double k, I l, double m, I n,
                  double o, double p, I q) {
    const double args[] = {a,b,c,d,e,f,g,h,i,j,k,l,m,n,o,p,q};
    double value = 0.0;
    for (int pos = 0; pos < 17; ++pos)
        value = value * 0.875 + args[pos] * (double)(pos + 1);
    return value;
}

static double branch(double x, double y, I k) {
    double b = (k & 1) ? x + 0.25 : y;
    double a = (k & 1) ? y / b : x - y * 0.625;
    if (a <= b) a += b * 0.375;
    else b -= a * 0.125;
    return (a + b) * x - b;
}

static double loops(double x, double y, I n) {
    for (I i = 1; i <= n; ++i) {
        const double carry = x - y * 0.5;
        for (I j = 1; j <= i; ++j) {
            if (j % 3 == 0) y += carry * 0.125;
            else if (j <= 5) {
                x = x * 0.75 + y;
                y -= x * 0.0625;
            } else break;
        }
        x += carry;
    }
    return x - y;
}

static void ring(double x, double y, I n, U *out) {
    double v[18], next[18];
    v[0] = x;
    v[1] = y;
    for (int i = 2; i < 18; ++i)
        v[i] = v[i-1] * 0.625 + v[i-2] * 0.375 + i / 16.0;
    for (I step = 0; step < n; ++step) {
        for (int i = 0; i < 18; ++i)
            next[i] = v[i] * 0.875 - v[(i+17) % 18] * 0.25;
        for (int i = 0; i < 18; ++i) v[i] = next[i];
    }
    for (int i = 0; i < 18; ++i) out[i] = word(v[i]);
}

static void pulse(double x, double y, I k, I n, U *out) {
    double v[] = {x,y,x-y,x+y,x*0.5,y*0.25,x+1.25,y-0.625};
    for (I i = 0; i < n; ++i) {
        double wrap = v[0];
        for (int j = 0; j < 7; ++j) v[j] = 0.75*v[j] + v[j+1];
        v[7] = (0.75*v[7] + wrap) + (double)(5*(k+i)+17);
    }
    for (int i = 0; i < 8; ++i) out[i] = word(v[i]);
}

/* Called only from the independent C/Python side, never by Gyeol.
   Inputs are bounded by the driver so all signed operations are defined. */
API int g5_reference(I k, I n, I raw, U *out, int count) {
    if (count != 3 + 18 + 3 + 8) return 0;
    const double x = (double)k / 7.0 + 0.375;
    const double y = (double)(n * 3 - 5) / 11.0;
    const double a = x + y * 0.5;
    const double b = branch(y,x,n);
    const I mark = 5 * k + 17;
    const double first = g5_pair(k,x,n,y);
    const double last = g5_pair(mark,y,k,x);
    *out++ = word(branch(x,y,k));
    *out++ = word(loops(x,y,n));
    *out++ = word(a * loops(x-b,a,n) + (b-y));
    ring(x,y,n,out);
    out += 18;
    *out++ = word((x-y*0.875+last)*first + (double)mark);
    *out++ = word(g5_mix(x,k,y,n,x+y,k+1,x-y,n-2,x*0.5,k+3,y*0.25,
                         n+4,x+2.5,mark,y-0.75,x*y,n-7));
    *out++ = (U)raw ^ (k < 0 ? (1ULL << 63) : 0) ^ (U)mark;
    pulse(x,y,k,n,out);
    return 1;
}
