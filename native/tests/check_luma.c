/* Independent CPU oracle. Multiplication by an odd value permutes every
   24-bit colour. Each of the four vector and three tail positions sees
   the entire domain, with different neighbours, alignment and alpha. */
#include "luma.h"
#include "pipeline.h"
#include <stdint.h>
#include <stdio.h>
#include <string.h>

int main(void) {
    uint8_t frame[64], original[64];
    uint64_t errors=0, cases=0;
    for (uint32_t k=0; k<(1u<<24); ++k) {
        uint32_t offset=1+(k&15u);
        uint8_t *p=frame+offset;
        memset(frame,0xa7,sizeof frame);
        for (uint32_t j=0; j<7; ++j) {
            uint32_t n=k*(0x197a5du+2*j)+0xf78215u*j;
            p[4*j]=(uint8_t)n;
            p[4*j+1]=(uint8_t)(n>>8);
            p[4*j+2]=(uint8_t)(n>>16);
            p[4*j+3]=(uint8_t)((k>>8)+j*41u);
        }
        memcpy(original,frame,sizeof frame);
        if (gray(p,28)) return 2;
        for (uint32_t j=0; j<7; ++j) {
            const uint8_t *q=original+offset+4*j;
            unsigned want=(q[0]*77u+q[1]*150u+q[2]*29u+128u)/256u;
            uint8_t *out=p+4*j;
            errors+=out[0]!=want || out[1]!=want || out[2]!=want || out[3]!=q[3];
            ++cases;
        }
        if (memcmp(frame,original,offset) || memcmp(p+28,original+offset+28,sizeof frame-offset-28)) return 3;
        if (k<256) {
            memcpy(frame,original,sizeof frame);
            if (swap_components(p,28)) return 5;
            for (uint32_t j=0; j<7; ++j) {
                uint8_t *out=p+4*j;
                const uint8_t *q=original+offset+4*j;
                if (out[0]!=q[2] || out[1]!=q[1] || out[2]!=q[0] || out[3]!=q[3]) return 6;
            }
        }
    }
    printf("{\"rgbValues\":16777216,\"comparisons\":%llu,\"mismatches\":%llu}\n",
           (unsigned long long)cases,(unsigned long long)errors);
    return errors!=0;
}
