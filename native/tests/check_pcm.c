/* Independent arithmetic and boundary checks on linked machine code. */
#if !defined(_WIN32)
#define _GNU_SOURCE
#include <sys/mman.h>
#include <unistd.h>
#else
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#endif
#include "pcm.h"
#include <stdio.h>
#include <string.h>

typedef int (__attribute__((sysv_abi)) *Transform)(uint8_t *,size_t);
static const Transform programs[] = {pcm_double,pcm_negate,pcm_quarter,pcm_wrap};
static unsigned comparisons,wrap_differences,boundaries,canaries;

static unsigned read16(const uint8_t *p) {
    return (unsigned)p[0]+256u*p[1];
}
static void write16(uint8_t *p,unsigned word) {
    p[0]=(uint8_t)word;
    p[1]=(uint8_t)(word>>8);
}
static unsigned reference(unsigned op,unsigned word) {
    int s=word<32768u ? (int)word : (int)word-65536;
    int value;
    switch(op) {
        case 0: value=2*s; break;
        case 1: value=-s; break;
        case 2: value=s<0 ? -((-s+3)/4) : s/4; break;
        default: return (2u*word)&65535u;
    }
    if(value<-32768) value=-32768;
    if(value>32767) value=32767;
    return (uint16_t)value;
}

static int compare(unsigned op,uint8_t *data,size_t n,unsigned seed,int exhaustive) {
    /* At each fixed position the odd multiplier permutes all 16-bit words.
       Each of the eight SIMD lanes and seven tail positions gets every word. */
    for(size_t i=0;i<n;i+=2) {
        unsigned u=seed*(unsigned)(i+1)+8191u*(unsigned)i;
        write16(data+i,u);
    }
    if(programs[op](data,n)) return 1;
    for(size_t i=0;i<n;i+=2) {
        unsigned u=(seed*(unsigned)(i+1)+8191u*(unsigned)i)&65535u;
        unsigned result=read16(data+i);
        if(result!=reference(op,u)) return 2;
        if(op==3 && exhaustive && result!=reference(0,u)) ++wrap_differences;
        ++comparisons;
    }
    return 0;
}

static int guard_pages(void) {
#ifdef _WIN32
    SYSTEM_INFO sys;
    GetSystemInfo(&sys);
    size_t size=sys.dwPageSize;
    uint8_t *mem=VirtualAlloc(NULL,3*size,MEM_RESERVE|MEM_COMMIT,PAGE_NOACCESS);
    DWORD old;
    if(!mem || !VirtualProtect(mem+size,size,PAGE_READWRITE,&old)) return 3;
#else
    long page=sysconf(_SC_PAGESIZE);
    if(page<=0) return 3;
    size_t size=(size_t)page;
    uint8_t *mem=mmap(NULL,3*size,PROT_NONE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
    if(mem==MAP_FAILED || mprotect(mem+size,size,PROT_READ|PROT_WRITE)) return 3;
#endif
    for(unsigned op=0;op<4;op++) for(size_t n=0;n<=512;n+=2) {
        if(compare(op,mem+size,n,(unsigned)n+19,0)) return 4;
        if(compare(op,mem+2*size-n,n,(unsigned)n+71,0)) return 5;
        boundaries+=2;
    }
#ifdef _WIN32
    if(!VirtualFree(mem,0,MEM_RELEASE)) return 6;
#else
    if(munmap(mem,3*size)) return 6;
#endif
    return 0;
}

int main(void) {
    uint8_t bytes[320];
    for(unsigned op=0;op<4;op++) {
        Transform fn=programs[op];
        if(fn(NULL,0)!=0 || fn(NULL,2)!=1 || fn((uint8_t*)(uintptr_t)(UINTPTR_MAX-1),2)!=1) return 7;
        for(unsigned u=0;u<65536;u++)
            if(compare(op,bytes+(u&15),30,u,1)) return 8;
        for(unsigned off=1;off<=16;off++) for(unsigned n=0;n<=257;n++) {
            memset(bytes,0xa5,sizeof bytes);
            if(n&1) {
                if(fn(bytes+off,n)!=1) return 9;
            } else if(compare(op,bytes+off,n,n*149u+off,0)) return 10;
            for(unsigned i=0;i<sizeof bytes;i++)
                if(((n&1) || i<off || i>=off+n) && bytes[i]!=0xa5) return 11;
            ++canaries;
        }
    }
    if(wrap_differences!=32768u*15u) return 12;
    if(guard_pages()) return 13;
    printf("{\"signedSamples\":65536,\"positionsPerProgram\":15,\"programs\":4,"
           "\"comparisons\":%u,\"controlDifferences\":%u,\"canaryCases\":%u,"
           "\"guardCases\":%u,\"mismatches\":0}\n",
           comparisons,wrap_differences,canaries,boundaries);
    return 0;
}
