/* Optional long test. Every 32-bit pixel at each of the four vector and
   three tail positions. The ABI is little-endian x86-64. */
#include <stdint.h>
#include <stdio.h>
#include <inttypes.h>
#include "rgba8.h"

/* For a fixed position, odd multiplication, addition and right-xor
   shifts are all permutations modulo 2^32. No table of expected pixels
   or relation between the RGB components is used. */
static uint32_t pixel(uint32_t i, unsigned slot) {
    uint32_t v = i * (2u*slot + 1u) + (uint32_t)slot*0x9e3779b9u;
    v ^= v >> 16;
    v *= 2654435761u;
    return v ^ (v >> 11);
}
static uint32_t reference(uint32_t x) {
    const unsigned a = x >> 24;
    const unsigned r = ((x & 255u)*a + 127u)/255u;
    const unsigned g = (((x >> 8) & 255u)*a + 127u)/255u;
    const unsigned b = (((x >> 16) & 255u)*a + 127u)/255u;
    return r | g<<8 | b<<16 | a<<24;
}
int main(void) {
    const uint64_t total=UINT64_C(1)<<32;
    uint32_t data[7], want[7];
    uint64_t checked=0;
    for(uint64_t i=0; i<total; ++i) {
        for(unsigned j=0;j<7;++j) {
            data[j]=pixel((uint32_t)i,j);
            want[j]=reference(data[j]);
        }
        if(premultiply_rgba8((uint8_t*)data,sizeof(data))!=0) return 1;
        for(unsigned j=0;j<7;++j) {
            if(data[j]!=want[j]) {
                fprintf(stderr,"index=%" PRIu64 " slot=%u input=%08" PRIx32
                        " expected=%08" PRIx32 " got=%08" PRIx32 "\n",
                        i,j,pixel((uint32_t)i,j),want[j],data[j]);
                return 2;
            }
            ++checked;
        }
    }
    if(checked!=total*7) return 3;
    printf("{\"distinctPixels\":%" PRIu64 ",\"comparisons\":%" PRIu64
           ",\"vectorPositions\":4,\"tailPositions\":3,\"mismatches\":0}\n",
           total,checked);
    return 0;
}
