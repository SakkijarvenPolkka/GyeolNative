#include "leaf3.h"
#include <stdio.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#endif

static unsigned lane0(__m128i x) { return (unsigned)_mm_extract_epi16(x,0); }
int main(int argc,char**) {
    const __m128i bias=_mm_set1_epi16(128);
    const __m128i alpha=_mm_set1_epi16(255);
    const __m128i over=_mm_set1_epi16(300);
    const int rejects300=!gyeol_valid_premul(over,alpha,bias);
    if(argc>1) {
#ifdef _WIN32
        SetErrorMode(SEM_NOGPFAULTERRORBOX);
#endif
        return (int)lane0(premul(over,alpha,bias));
    }
    unsigned good=0, bad=0, expr=0, x=0, y=0;
    for(unsigned c=0;c<256;++c) for(unsigned a=0;a<256;++a) {
        const unsigned expected=(c*a+127)/255;
        const __m128i v=_mm_set1_epi16((short)c);
        const __m128i w=_mm_set1_epi16((short)a);
        const unsigned first=lane0(premul(v,w,bias));
        const unsigned changed=lane0(premul_bad(v,w,bias));
        good+=first!=expected;
        bad+=changed!=expected;
        expr+=lane0(premul_expr(v,w,bias))!=expected;
        if(c==149 && a==6) { x=first; y=changed; }
    }
    printf("{\"pairs\":65536,\"asmErrors\":%u,\"mutantErrors\":%u,\"exprErrors\":%u,\"normal149_6\":%u,\"mutant149_6\":%u,\"rejects300\":%d}\n",good,bad,expr,x,y,rejects300);
    return good || bad!=7812 || expr || x!=4 || y!=3 || !rejects300;
}
