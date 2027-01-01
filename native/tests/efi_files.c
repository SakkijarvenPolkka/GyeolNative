/* Test firmware callbacks for a statically linked EFI x64 text section.
   All storage is ordinary hosted C. Test files are opened read-only. */
#define _POSIX_C_SOURCE 200809L
#define _FILE_OFFSET_BITS 64
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint64_t Word;
typedef uint16_t Char;
#define EFI __attribute__((ms_abi))
extern EFI Word app(void *image, void *system);

static Word system_table[13], boot[27], volume[2], loaded[4];
static int device, image;
static const char *fault;
static size_t pools, handles, read_count;
static uint8_t *payload;
static int matches(const char *s) { return strcmp(fault,s)==0; }

static EFI Word allocate(Word kind, Word length, void **dest) {
    assert(kind==2 && length);
    if (matches("alloc")) return 1;
    *dest=calloc(1,length);
    if (*dest) ++pools;
    return *dest?0:1;
}
static EFI Word release(void *p) {
    assert(p && pools);
    --pools;
    /* Send the final destination back to Python for exact comparison. */
    if (p==payload) {
        assert(fwrite(payload,1,read_count,stdout)==read_count);
        payload=NULL;
    }
    free(p);
    return 0;
}

#ifdef TEST_LAUNCH
extern EFI Word launcher(void *image, void *system);
static uint8_t device_path[]={1,1,6,0,5,0,127,255,4,0};
static int started;
static EFI Word load_image(Word policy, void *parent, const uint8_t *path,
                           void *buffer, Word size, void **child) {
    assert(!policy && parent==&image && !buffer && !size && child);
    assert(!memcmp(path,device_path,sizeof device_path-4));
    path+=sizeof device_path-4;
    size_t n=path[2]+256*path[3];
    assert(path[0]==4 && path[1]==4 && n>=8 && !(n%2));
    assert(path[4]==92 && !path[5] && !path[n-2] && !path[n-1]);
    assert(!memcmp(path+n,device_path+sizeof device_path-4,4));
    *child=&image;
    return 0;
}
static EFI Word start_image(void *child, void *size, void *data) {
    assert(child==&image && !size && !data && !started);
    started=1;
    return app(child,system_table);
}
#endif

static EFI Word protocol(void *handle, const uint8_t *id, Word **result) {
    const uint8_t loaded_id[16]={0xa1,0x31,0x1b,0x5b,0x62,0x95,0xd2,0x11,
                                 0x8e,0x3f,0x00,0xa0,0xc9,0x69,0x72,0x3b};
    const uint8_t files_id[16]={0x22,0x5b,0x4e,0x96,0x59,0x64,0xd2,0x11,
                                0x8e,0x39,0x00,0xa0,0xc9,0x69,0x72,0x3b};
#ifdef TEST_LAUNCH
    const uint8_t path_id[16]={0x91,0x6e,0x57,0x09,0x3f,0x6d,0xd2,0x11,
                               0x8e,0x39,0x00,0xa0,0xc9,0x69,0x72,0x3b};
    if (handle==&device && !memcmp(id,path_id,sizeof path_id)) {
        *result=(Word*)device_path;
        return 0;
    }
#endif
    if (handle==&image && !memcmp(id,loaded_id,sizeof loaded_id)) {
        *result=loaded;
        return 0;
    }
    if (handle==&device && !memcmp(id,files_id,sizeof files_id) && !matches("no-fs")) {
        *result=volume;
        return 0;
    }
    return 1;
}

typedef struct {
    Word revision, open, close, del, read, write, get_position, set_position;
    FILE *file;
    int index;
} File;
static File root;

static EFI Word position(File *f, Word *out) {
    off_t n=ftello(f->file);
    if (n<0) return 1;
    *out=(Word)n;
    if (!f->index && matches("huge")) *out=INT64_MAX;
    if (!f->index && matches("negative")) *out=UINT64_MAX;
    return 0;
}
static EFI Word seek(File *f, Word offset) {
    if (!f->index && matches("seek")) return 1;
    if (offset==UINT64_MAX) return fseeko(f->file,0,SEEK_END)!=0;
    assert(offset<=INT64_MAX);
    return fseeko(f->file,(off_t)offset,SEEK_SET)!=0;
}
static EFI Word read_file(File *f, Word *n, void *buf) {
    assert(*n && buf);
    if (!f->index) {
        if (matches("read")) return 1;
        if (matches("stall")) { *n=0; return 0; }
        if (matches("oversize")) { ++*n; return 0; }
    }
    size_t need=*n;
    /* Deliberately split both metadata and payload reads. */
    if (matches("short") && need>3) need=3;
    *n=fread(buf,1,need,f->file);
    if (!f->index) {
        if (!payload) payload=buf;
        assert(buf==payload+read_count);
        read_count+=*n;
    }
    return ferror(f->file)!=0;
}
static EFI Word close_file(File *f) {
    assert(handles);
    --handles;
    if (f==&root) return 0;
    int failed=fclose(f->file);
    free(f);
    return failed!=0 || matches("close");
}
static EFI Word open_file(File *parent, File **out, const Char *path, Word mode, Word attrs) {
    assert(parent==&root && mode==1 && attrs==0);
    char name[256];
    size_t pos=0;
    for (; path[pos]; ++pos) {
        if (pos+1>=sizeof name || path[pos]>127 || path[pos]=='/' || path[pos]=='\\') return 1;
        name[pos]=(char)path[pos];
    }
    name[pos]=0;
    if (!pos || name[0]=='.') return 1;
    FILE *in=fopen(name,"rb");
    if (!in) return 1;
    File *f=calloc(1,sizeof *f);
    assert(f);
    f->revision=0x10000;
    f->close=(Word)close_file;
    f->read=(Word)read_file;
    f->set_position=(Word)seek;
    f->get_position=(Word)position;
    f->file=in;
    f->index=!strcmp(name,"DATA.IDX");
#ifdef TEST_LAUNCH
    if (!strcmp(name,"TASK")) f->index=1;
#endif
    *out=f;
    ++handles;
    return 0;
}
static EFI Word open_volume(Word *v, File **out) {
    assert(v==volume);
    root.revision=0x10000;
    root.open=(Word)open_file;
    root.close=(Word)close_file;
    *out=&root;
    ++handles;
    return 0;
}

int main(int argc,char **argv) {
    assert(argc==2);
    fault=argv[1];
    system_table[0]=0x5453595320494249;
    system_table[1]=(Word)sizeof system_table<<32;
    system_table[12]=(Word)boot;
    boot[0]=0x56524553544f4f42;
    boot[1]=(Word)sizeof boot<<32;
    boot[8]=(Word)allocate;
    boot[9]=(Word)release;
    boot[19]=(Word)protocol;
    loaded[3]=(Word)&device;
    volume[0]=0x10000;
    volume[1]=(Word)open_volume;
#ifdef TEST_LAUNCH
    boot[25]=(Word)load_image;
    boot[26]=(Word)start_image;
    Word rc=launcher(&image,system_table);
    assert(started);
    assert(fwrite(&rc,1,sizeof rc,stdout)==sizeof rc);
#else
    Word rc=app(&image,system_table);
#endif
    assert(!handles && !pools && !payload);
    assert(rc==0 || rc==(UINT64_C(1)<<63)+3 || rc==(UINT64_C(1)<<63)+7);
    return rc!=0;
}
