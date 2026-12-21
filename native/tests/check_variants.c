/* Native differential test. The tables contain only the public function
   pointers and compiler counterexamples. Actual correctness is determined
   by ordinary scalar arithmetic on independent inputs in this program. */
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>

typedef int (__attribute__((sysv_abi)) *Transform)(uint8_t*,size_t);
typedef struct {
    Transform run;
    const char *name;
    unsigned accepted, width, index, color, alpha, computed;
} Variant;
#include "variants.h"

static int compare(Transform run, const uint8_t *input, size_t size) {
    uint8_t actual[28], expected[28];
    memcpy(actual,input,size);
    memcpy(expected,input,size);
    for(size_t i=0;i<size;i+=4)
        for(size_t c=0;c<3;++c)
            expected[i+c]=(uint8_t)(((unsigned)input[i+c]*input[i+3]+127u)/255u);
    if(run(actual,size)!=0) abort();
    return memcmp(actual,expected,size)!=0;
}

static unsigned random_word(unsigned *state) {
    unsigned x=*state;
    x^=x<<13; x^=x>>17; x^=x<<5;
    return *state=x;
}

static int different(Transform run) {
    uint8_t p[28];
    unsigned state=0x4f1ab237;
    // Each target component sees the full pair domain. Other components
    // vary independently. Stop at the first counterexample.
    for(unsigned pass=0;pass<3;++pass) {
        for(unsigned k=0;k<65536;++k) {
            for(unsigned pixel=0;pixel<7;++pixel) {
                unsigned noise=random_word(&state);
                uint8_t *q=p+4*pixel;
                q[0]=(uint8_t)noise; q[1]=(uint8_t)(noise>>8); q[2]=(uint8_t)(noise>>16);
                // Every odd multiplier permutes the 16-bit pair domain.
                unsigned pair=(k*(2*pixel+1)+pixel*10139u+pass*277u)&65535u;
                q[pass]=(uint8_t)pair;
                q[3]=(uint8_t)(pair>>8);
            }
            if(compare(run,p,sizeof(p))) return 1;
        }
    }
    return 0;
}
int main(void) {
    unsigned checked=0,wrong=0,same=0,witnesses=0;
    for(size_t i=0;i<sizeof(variants)/sizeof(*variants);++i) {
        const Variant *v=variants+i;
        int mismatch=different(v->run);
        if((unsigned)mismatch==v->accepted) {
            fprintf(stderr,"classification differs for %s\n",v->name); return 2;
        }
        if(v->width) {
            uint8_t p[16];
            if((v->width!=4 && v->width!=16) || v->index>=v->width) return 3;
            for(unsigned j=0;j<v->width;j+=4) {
                p[j]=p[j+1]=p[j+2]=(uint8_t)v->color;
                p[j+3]=(uint8_t)v->alpha;
            }
            if(v->run(p,v->width)!=0 || p[v->index]!=v->computed) {
                fprintf(stderr,"counterexample differs for %s\n",v->name); return 4;
            }
            ++witnesses;
        }
        if(mismatch) ++wrong; else ++same;
        ++checked;
    }
    printf("{\"executed\":%u,\"different\":%u,\"same\":%u,\"witnesses\":%u}\n",
           checked,wrong,same,witnesses);
    return 0;
}
