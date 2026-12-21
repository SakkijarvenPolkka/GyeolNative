#include "widths.h"
#include "rgba8.h"
#include <stdio.h>
#include <string.h>
int main(void) {
    uint8_t bytes[263], expected[263];
    unsigned cases=0;
    for(unsigned off=0;off<4;off++) for(unsigned n=0;n<=256;n++) {
        for(unsigned i=0;i<sizeof bytes;++i) bytes[i]=(uint8_t)(n+29*i);
        memcpy(expected,bytes,sizeof bytes);
        for(unsigned i=off;i<off+n;i++) expected[i]^=255;
        if(invert_bytes(bytes+off,n) || memcmp(expected,bytes,sizeof bytes)) return 1;
        ++cases;
        if(!(n%2)) for(unsigned i=off;i<off+n;i+=2) {
            if (++expected[i]==0) ++expected[i+1];
        }
        if(increment_words(bytes+off,n)!=(int)(n%2) || memcmp(expected,bytes,sizeof bytes)) return 2;
        ++cases;
    }
    uint8_t pixel[4]={149,255,0,6};
    if(premultiply_rgba8(pixel,4)||pixel[0]!=4||pixel[1]!=6||pixel[2]!=0||pixel[3]!=6) return 3;
    printf("{\"cWidthCases\":%u,\"cRgba\":true}\n",cases);
    return 0;
}
