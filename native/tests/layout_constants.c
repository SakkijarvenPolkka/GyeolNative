/* The C compiler alone determines the expected layout. The Gyeol header
   supplies a function declaration, never a struct or a field offset. */
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include "packet.h"

typedef struct {
    uint8_t tag;
    uint16_t flags;
    uint32_t length;
    int64_t sample;
    uint8_t crc;
} Packet;

typedef struct {
    uint8_t code;
    uint8_t reserved[15];
    uint32_t value;
    uint16_t tail;
} Marker;

extern const uint64_t exported_layout[];
extern uint32_t read_length(const Packet *);

int main(void) {
    const size_t expected[] = {
        sizeof(Packet), _Alignof(Packet), offsetof(Packet, tag), offsetof(Packet, flags),
        offsetof(Packet, length), offsetof(Packet, sample), offsetof(Packet, crc),
        sizeof(Marker), _Alignof(Marker), offsetof(Marker, code), offsetof(Marker, value),
        offsetof(Marker, tail)
    };
    for (size_t i = 0; i < sizeof expected / sizeof expected[0]; ++i) {
        if (exported_layout[i] != expected[i]) {
            fprintf(stderr, "index %zu expected %zu got %llu\n",
                    i, expected[i], (unsigned long long)exported_layout[i]);
            return 1;
        }
        printf("%zu\n", expected[i]);
    }
    const Packet packet = {.length = 42, .sample = 99};
    if (read_length(&packet) != packet.length) return 2;
    for (int64_t i = 0; i < 8; ++i) {
        if (length_index(i) != i + (int64_t)offsetof(Packet, length)) return 3;
    }
    return 0;
}
