// Optional Linux x86-64 comparison only. Compile separately without LTO.
#include <emmintrin.h>
#include <bit>
#include <cstdint>
#include <cstring>

std::int64_t feedback(std::int64_t n) {
    __m128i x = _mm_setr_epi16(1,2,3,4,5,6,7,8);
    const __m128i stride = _mm_setr_epi16(17,19,23,29,31,37,41,43);
    const __m128i armor = _mm_setr_epi16(3,5,7,11,13,17,19,23);
    for (std::int64_t k = 0; k < n; ++k)
        x = _mm_subs_epu16(_mm_add_epi16(x, stride), armor);
    std::uint64_t lanes[2];
    std::memcpy(lanes, &x, sizeof x);
    return std::bit_cast<std::int64_t>(lanes[0] + lanes[1] * 3);
}
