#include <charconv>
#include <chrono>
#include <cinttypes>
#include <cstdio>
#include <cstring>
#include <system_error>

#ifdef LEAF
extern "C" std::int64_t feedback(std::int64_t n);
#else
std::int64_t feedback(std::int64_t n);
#endif
int main(int argc, char** argv) {
    if (argc != 2) return 1;
    std::int64_t n;
    const char* end = argv[1]+std::strlen(argv[1]);
    auto r = std::from_chars(argv[1],end,n);
    if (r.ec != std::errc() || r.ptr != end) return 2;
#ifdef TIMED
    const auto warm = feedback(n);
    const auto start = std::chrono::steady_clock::now();
#endif
    const auto result = feedback(n);
#ifdef TIMED
    const auto finish = std::chrono::steady_clock::now();
    const std::int64_t ns = std::chrono::duration_cast<std::chrono::nanoseconds>(finish-start).count();
    if (warm != result) return 3;
    std::printf("%" PRId64 "\n%" PRId64 " 1000000000\n",result,ns);
#else
    std::printf("%" PRId64 "\n",result);
#endif
}
