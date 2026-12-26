/* Independent C11 data-layout oracle for x64. No firmware calls or packing.
 * With OS_LAYOUT_EDK2 the EFI types come directly from MdePkg/Include.
 * Otherwise declare the same storage using fixed-width scalars, object
 * pointers and function pointers. Signatures are irrelevant to layout.
 * UEFI 2.11 sections 4.2-4.4 and 7.2.3, plus EFI_GUID and EFI_TIME.
 */
#include <stddef.h>
#include <stdint.h>

#if !defined(__x86_64__) && !defined(_M_X64)
#error The layout snapshot is specific to x64
#endif

#ifdef OS_LAYOUT_EDK2
#include <Uefi.h>
#endif

typedef void (*Service)(void);
typedef uint8_t Octets[8];

_Static_assert(sizeof(void *) == 8 && sizeof(Service) == 8 &&
               sizeof(size_t) == 8 && _Alignof(uint64_t) == 8, "requires x64 ABI");

/* A field list also drives offsetof when using the real firmware headers.
 * The reporting path measures the actual member, never the fallback type. */
#define EFI_TABLE_HEADER_FIELDS(F) \
    F(uint64_t, Signature) F(uint32_t, Revision) F(uint32_t, HeaderSize) \
    F(uint32_t, CRC32) F(uint32_t, Reserved)
#define EFI_MEMORY_DESCRIPTOR_FIELDS(F) \
    F(uint32_t, Type) F(uint64_t, PhysicalStart) F(uint64_t, VirtualStart) \
    F(uint64_t, NumberOfPages) F(uint64_t, Attribute)
#define EFI_GUID_FIELDS(F) \
    F(uint32_t, Data1) F(uint16_t, Data2) F(uint16_t, Data3) F(Octets, Data4)
#define EFI_CONFIGURATION_TABLE_FIELDS(F) \
    F(EFI_GUID, VendorGuid) F(void *, VendorTable)
#define EFI_TIME_FIELDS(F) \
    F(uint16_t, Year) F(uint8_t, Month) F(uint8_t, Day) F(uint8_t, Hour) \
    F(uint8_t, Minute) F(uint8_t, Second) F(uint8_t, Pad1) F(uint32_t, Nanosecond) \
    F(int16_t, TimeZone) F(uint8_t, Daylight) F(uint8_t, Pad2)
#define EFI_SYSTEM_TABLE_FIELDS(F) \
    F(EFI_TABLE_HEADER, Hdr) F(uint16_t *, FirmwareVendor) F(uint32_t, FirmwareRevision) \
    F(void *, ConsoleInHandle) F(void *, ConIn) F(void *, ConsoleOutHandle) \
    F(void *, ConOut) F(void *, StandardErrorHandle) F(void *, StdErr) \
    F(void *, RuntimeServices) F(EFI_BOOT_SERVICES *, BootServices) \
    F(size_t, NumberOfTableEntries) F(EFI_CONFIGURATION_TABLE *, ConfigurationTable)
#define EFI_BOOT_SERVICES_FIELDS(F) \
    F(EFI_TABLE_HEADER, Hdr) F(Service, RaiseTPL) F(Service, RestoreTPL) \
    F(Service, AllocatePages) F(Service, FreePages) F(Service, GetMemoryMap) \
    F(Service, AllocatePool) F(Service, FreePool) F(Service, CreateEvent) \
    F(Service, SetTimer) F(Service, WaitForEvent) F(Service, SignalEvent) \
    F(Service, CloseEvent) F(Service, CheckEvent) F(Service, InstallProtocolInterface) \
    F(Service, ReinstallProtocolInterface) F(Service, UninstallProtocolInterface) \
    F(Service, HandleProtocol) F(void *, Reserved) F(Service, RegisterProtocolNotify) \
    F(Service, LocateHandle) F(Service, LocateDevicePath) F(Service, InstallConfigurationTable) \
    F(Service, LoadImage) F(Service, StartImage) F(Service, Exit) F(Service, UnloadImage) \
    F(Service, ExitBootServices) F(Service, GetNextMonotonicCount) F(Service, Stall) \
    F(Service, SetWatchdogTimer) F(Service, ConnectController) F(Service, DisconnectController) \
    F(Service, OpenProtocol) F(Service, CloseProtocol) F(Service, OpenProtocolInformation) \
    F(Service, ProtocolsPerHandle) F(Service, LocateHandleBuffer) F(Service, LocateProtocol) \
    F(Service, InstallMultipleProtocolInterfaces) F(Service, UninstallMultipleProtocolInterfaces) \
    F(Service, CalculateCrc32) F(Service, CopyMem) F(Service, SetMem) F(Service, CreateEventEx)

#define MEMBER(type, name) type name;
#define DECLARE(T) typedef struct { T##_FIELDS(MEMBER) } T
#ifndef OS_LAYOUT_EDK2
DECLARE(EFI_TABLE_HEADER);
DECLARE(EFI_MEMORY_DESCRIPTOR);
DECLARE(EFI_GUID);
DECLARE(EFI_CONFIGURATION_TABLE);
DECLARE(EFI_TIME);
DECLARE(EFI_BOOT_SERVICES);
DECLARE(EFI_SYSTEM_TABLE);
#endif

/* Exercise all four alignments, both kinds of padding and a nested array. */
#define ByteRun_FIELDS(F) F(uint8_t, a) F(uint8_t, b) F(uint8_t, c)
#define HalfTail_FIELDS(F) F(uint8_t, a) F(uint16_t, b) F(uint8_t, c)
#define WordTail_FIELDS(F) F(uint16_t, a) F(uint32_t, b) F(uint8_t, c)
#define Mixed_FIELDS(F) \
    F(uint8_t, tag) F(uint64_t, value) F(uint16_t, code) F(uint32_t, count) F(uint8_t, end)
#define Pointers_FIELDS(F) F(uint8_t, tag) F(void *, object) F(Service, entry) F(uint32_t, flags)
#define Nested_FIELDS(F) F(uint8_t, lead) F(MixedPair, rows) F(uint16_t, tail)
DECLARE(ByteRun);
DECLARE(HalfTail);
DECLARE(WordTail);
DECLARE(Mixed);
DECLARE(Pointers);
typedef Mixed MixedPair[2];
DECLARE(Nested);

#ifndef OS_LAYOUT_TYPES_ONLY
#include <stdio.h>

/* A dash denotes a hole. Never inspect the indeterminate bytes in a C object. */
static void gap(size_t start, size_t end) {
    if (start < end) printf("  - %zu %zu\n", start, end - start);
}

#define MEASURE(type, name) do { \
    size_t off = offsetof(Record, name), width = sizeof(((Record *)0)->name); \
    gap(cursor, off); \
    printf("  %s %zu %zu\n", #name, off, width); \
    cursor = off + width; \
} while (0);

#define REPORT(T) do { \
    typedef T Record; \
    size_t cursor = 0; \
    printf("%s %zu %zu\n", #T, sizeof(T), _Alignof(T)); \
    T##_FIELDS(MEASURE) \
    gap(cursor, sizeof(T)); \
} while (0)

int main(void) {
    REPORT(EFI_TABLE_HEADER);
    REPORT(EFI_MEMORY_DESCRIPTOR);
    REPORT(EFI_GUID);
    REPORT(EFI_CONFIGURATION_TABLE);
    REPORT(EFI_TIME);
    REPORT(EFI_SYSTEM_TABLE);
    REPORT(EFI_BOOT_SERVICES);
    REPORT(ByteRun);
    REPORT(HalfTail);
    REPORT(WordTail);
    REPORT(Mixed);
    REPORT(Pointers);
    REPORT(Nested);
    return 0;
}
#endif
