// Standalone correctness and equal-ISA throughput experiment.
// Include the header written by 'gyeol header'. No Gyeol runtime.
#include "rgba8.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <psapi.h>
#else
#include <sys/mman.h>
#include <sys/resource.h>
#include <time.h>
#include <unistd.h>
#endif

static void verify(bool ok, const char* why) {
    if (!ok) { fprintf(stderr,"FAILED %s\n",why); exit(2); }
}
static uint32_t state=0x3491b63d;
static uint32_t next_bits() {
    state^=state<<13; state^=state>>17; state^=state<<5; return state;
}
static void random_fill(uint8_t *p,size_t n) {
    for(size_t i=0;i<n;++i) p[i]=(uint8_t)next_bits();
}
// A separate scalar specification using ordinary integer division.
static void reference(uint8_t *p, size_t n) {
    for(size_t i=0;i<n;i+=4)
        for(int j=0;j<3;++j)
            p[i+j]=(uint8_t)(((unsigned)p[i+j]*p[i+3]+127u)/255u);
}
static inline __m128i half_pixels(__m128i x) {
    const __m128i a=_mm_or_si128(
        _mm_shufflehi_epi16(_mm_shufflelo_epi16(x,255),255),
        _mm_set_epi16(255,0,0,0,255,0,0,0));
    const __m128i t=_mm_add_epi16(_mm_mullo_epi16(x,a),_mm_set1_epi16(128));
    return _mm_mulhi_epu16(t,_mm_set1_epi16(257));
}
static inline int intrinsic(uint8_t *p,size_t n) {
    if(!n) return 0;
    if(!p || (n & 3u) || n>UINTPTR_MAX-(uintptr_t)p) return 1;
    const __m128i z=_mm_setzero_si128();
    while(n>=16) {
        const __m128i bytes=_mm_loadu_si128((const __m128i*)p);
        const __m128i lo=half_pixels(_mm_unpacklo_epi8(bytes,z));
        const __m128i hi=half_pixels(_mm_unpackhi_epi8(bytes,z));
        _mm_storeu_si128((__m128i*)p,_mm_packus_epi16(lo,hi));
        p+=16; n-=16;
    }
    while(n) {
        int v;
        memcpy(&v,p,4);
        const __m128i x=half_pixels(_mm_unpacklo_epi8(_mm_cvtsi32_si128(v),z));
        v=_mm_cvtsi128_si32(_mm_packus_epi16(x,x));
        memcpy(p,&v,4);
        p+=4; n-=4;
    }
    return 0;
}
static uint64_t clock_tick() {
#ifdef _WIN32
    LARGE_INTEGER t;
    QueryPerformanceCounter(&t); return t.QuadPart;
#else
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC,&t); return (uint64_t)t.tv_sec*1000000000+t.tv_nsec;
#endif
}
static uint64_t frequency() {
#ifdef _WIN32
    LARGE_INTEGER q;
    QueryPerformanceFrequency(&q); return q.QuadPart;
#else
    return 1000000000;
#endif
}
// Includes the input, reset buffer, scalar reference, both implementations
// and program image. The kernel's own explicit scratch budget is separate.
static unsigned long long harness_peak() {
#ifdef _WIN32
    PROCESS_MEMORY_COUNTERS stats={};
    verify(GetProcessMemoryInfo(GetCurrentProcess(),&stats,sizeof(stats))!=0,"peak working set");
    return (unsigned long long)stats.PeakWorkingSetSize;
#else
    struct rusage r={};
    verify(getrusage(RUSAGE_SELF,&r)==0,"peak resident set");
    return (unsigned long long)r.ru_maxrss*1024;
#endif
}
static int edges() {
    uint8_t actual[512], expected[512];
    int trials=0;
    verify(premultiply_rgba8(nullptr,0)==0,"empty slice");
    verify(premultiply_rgba8(nullptr,4)==1,"null");
    verify(premultiply_rgba8((uint8_t*)(UINTPTR_MAX-3),4)==1,"address wrap");
    for(int off=0;off<32;++off) for(size_t n=0;n<=259;++n) {
        random_fill(actual,sizeof(actual));
        memcpy(expected,actual,sizeof(expected));
        if(n%4==0) reference(expected+32+off,n);
        verify(premultiply_rgba8(actual+32+off,n)==(n%4!=0),"partial pixel");
        verify(!memcmp(actual,expected,sizeof(actual)),"canary, misalignment or tail");
        ++trials;
    }
    return trials;
}
static int guarded() {
#ifdef _WIN32
    SYSTEM_INFO si; GetSystemInfo(&si);
    const size_t page=si.dwPageSize;
    uint8_t *region=(uint8_t*)VirtualAlloc(nullptr,3*page,MEM_RESERVE,PAGE_NOACCESS);
    verify(region && VirtualAlloc(region+page,page,MEM_COMMIT,PAGE_READWRITE),"commit center page");
#else
    const size_t page=(size_t)sysconf(_SC_PAGESIZE);
    uint8_t *region=(uint8_t*)mmap(nullptr,3*page,PROT_NONE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
    verify(region!=MAP_FAILED && !mprotect(region+page,page,PROT_READ|PROT_WRITE),"commit center page");
#endif
    uint8_t *middle=region+page,*result=(uint8_t*)malloc(page);
    verify(result!=nullptr,"scratch space");
    int trials=0;
    for(int side=0;side<2;++side) for(size_t n=0;n<=page;n+=4) {
        size_t off=side?page-n:0;
        random_fill(middle,page);
        memcpy(result,middle,page);
        reference(result+off,n);
        verify(!premultiply_rgba8(middle+off,n),"page boundary status");
        verify(!memcmp(result,middle,page),"page boundary data");
        ++trials;
    }
    for(size_t n=1;n<256;++n) if(n%4) {
        verify(premultiply_rgba8(region,n)==1,"reject before access");
        ++trials;
    }
    free(result);
#ifdef _WIN32
    VirtualFree(region,0,MEM_RELEASE);
#else
    munmap(region,page*3);
#endif
    return trials;
}
static void all_colors() {
    // Isolate one channel at a time. Every (c,a) pair occurs at every
    // SIMD position. The surrounding colors and alphas vary separately.
    // The same targeted pixels also run through the four-byte path.
    uint8_t actual[28], expected[28];
    for(unsigned lane=0;lane<4;++lane) {
        for(unsigned channel=0;channel<3;++channel) {
            for(unsigned pair=0;pair<65536;++pair) {
                random_fill(actual,sizeof(actual));
                uint8_t* pixel=actual+4*lane;
                pixel[channel]=(uint8_t)pair;
                pixel[3]=(uint8_t)(pair>>8);
                // Each of the three one-pixel tail iterations sees the
                // whole pair domain, with independent surrounding bytes.
                for(unsigned t=16;t<28;t+=4) {
                    actual[t+channel]=pixel[channel];
                    actual[t+3]=pixel[3];
                }
                memcpy(expected,actual,sizeof(actual));
                reference(expected,sizeof(expected));
                verify(!premultiply_rgba8(actual,sizeof(actual))
                    && !memcmp(expected,actual,sizeof(actual)),"color, alpha, neighbor or tail");
            }
        }
    }
}

int main() {
    const int canaries=edges();
    const int boundaries=guarded();
    all_colors();
    constexpr size_t n=3840u*2160u*4u;
    uint8_t* image=(uint8_t*)malloc(n);
    uint8_t* scratch=(uint8_t*)malloc(n);
    uint8_t* expected=(uint8_t*)malloc(n);
    verify(image && scratch && expected,"frame buffers");
    random_fill(image,n);
    memcpy(expected,image,n); reference(expected,n);
    constexpr int blocks=9, block_size=16, rounds=blocks*block_size;
    uint64_t elapsed[2][rounds]={};
    const uint64_t hz=frequency();
    // Interleave locally. Each adjacent pair of frames uses both orders.
    // Generate the full plan before timing. Every frame starts from the
    // same bytes and must match the scalar reference, warmups included.
    int order[rounds];
    for(int i=0;i<rounds;i+=2) {
        order[i]=next_bits()&1;
        order[i+1]=1-order[i];
    }
    for(int i=-8;i<rounds;++i) for(int j=0;j<2;++j) {
        const int mode=(i<0?(i&1):order[i])^j;
        memcpy(scratch,image,n);
        __asm__ volatile(""::"r"(scratch):"memory");
        uint64_t a,b;
        int status;
        if(mode==0) {
            a=clock_tick(); status=premultiply_rgba8(scratch,n); b=clock_tick();
        } else {
            a=clock_tick(); status=intrinsic(scratch,n); b=clock_tick();
        }
        __asm__ volatile(""::"r"(scratch):"memory");
        verify(status==0 && !memcmp(expected,scratch,n),"full frame comparison");
        if(i>=0) elapsed[mode][i]=b-a;
    }
    printf("{\"pairs\":65536,\"rotations\":4,\"channels\":3,\"tailSlots\":3,\"pairCalls\":786432,\"canaries\":%d,\"protectedPages\":%d,"
           "\"invalidPointers\":2,\"frameBytes\":%zu,\"callsPerFrame\":1,"
           "\"frequency\":%llu,\"warmups\":8,\"blockSize\":%d,\"order\":[",canaries,boundaries,n,
           (unsigned long long)hz,block_size);
    for(int i=0;i<rounds;++i) printf("%s%d",i?",":"",order[i]);
    for(int m=0;m<2;++m) {
        printf("],\"%s\":[",m?"intrinsicTicks":"gyeolTicks");
        for(int i=0;i<rounds;++i) printf("%s%llu",i?",":"",(unsigned long long)elapsed[m][i]);
    }
    printf("],\"mismatches\":0,\"harnessPeakBytes\":%llu}\n",harness_peak());
    free(image); free(scratch); free(expected);
    return 0;
}
