# Preview 15 verification

## Compiler reliability

The reference implementation at db9ebfc compiled an assignment of a
str_concat constructor to str and printed xxx. Inserting an unused
declaration exposed S305. tests/review.py reproduces both outcomes with
the old compiler. The corrected compiler reports S305 on both paths,
including zero iterations and timed cross-target builds. A failed build
must leave the requested output absent.

The same reference marked an inferred i64 function as an incompatible
replacement for ree. The current checker completes independent inference
before returning suggestions. It marks ref()=42 compatible and leaves
broken dependencies unknown. The test permutes three declarations in
all six orders and checks the error set and byte ranges. The diagnostic
order follows traversal. Dependent statements and invalid headers can
still limit recovery.

Run tests/run.py on the local host. For the optional historical comparisons
provide executables built from e3df2bb (--pre-fix), 24849fc (--previous),
db9ebfc (--review) and d94f2d6 (--peer). The test runner reports counts
for the current implementation separately from those baselines. Successful
checks across hosts overlap. Adding the counts would double-count cases.

## Timing protocol

The measured compiler was built from dc464d6. The archive and reporting
changes after this revision leave both compiler hashes unchanged. The
executable SHA-256 values are included in every data file. Benchmarks use
21 shuffled rounds per case. Tables report Q1 / median / Q3 in ms, using
inclusive quartiles. The raw files also preserve results not shown below.
tests/evidence.py recomputes every interval from the recorded clocks.

* bench/text.py supplies U+ACB0 8,000 times. The ordinary argv and stdin
  rows create a one-scalar slice and then measure its length. Direct
  measures its byte length without keeping a temporary. Window uses two
  overlapping scalars. The scalar control sums code points. All expected
  results are checked on each run.
* Build covers compiler startup and ordinary file creation. Process
  includes program launch, input and output. Compute is a separate timed
  build's second call after warmup. The timer excludes initial argument
  decoding. The decoded stdin record survives warmup. Cursors are reset.
* bench/cursors.py creates nine distinct strings of length n from stdin
  and a three-byte suffix. It interleaves either eight or nine of them.
  Both widths use exactly 8n prefix measurements or 8(n-1) two-scalar
  materializations. String creation is inside the timed body. This is
  an independent reproduction of cache contention. The original external
  harness was unavailable.
* Compare matching rows within one job. The CPUs, process costs and clock
  resolution change across machines. No frequency control or exclusive
  core is assumed. These workloads cannot establish a general speed ratio.

## Linux x86-64

GitHub Actions run 50612278034 on an AMD EPYC 7763. See
[raw text clocks](linux-text.json) and [raw interleaved clocks](linux-cursors.json).

| Mode | Compiler | Build | Process | Compute |
|---|---|---:|---:|---:|
| argv | 24849fc | 2.8093 / 2.8460 / 2.9706 | 80.6990 / 80.7734 / 80.9130 | 79.9615 / 80.1082 / 80.2228 |
| argv | dc464d6 | 2.8342 / 2.8685 / 3.1583 | 0.5270 / 0.5615 / 0.5781 | 0.0982 / 0.0983 / 0.1009 |
| argv_direct | 24849fc | 2.8018 / 2.8304 / 2.9943 | 80.6992 / 80.7999 / 81.0074 | 79.9890 / 80.1134 / 80.1895 |
| argv_direct | dc464d6 | 2.8285 / 2.8980 / 3.1778 | 0.4259 / 0.4407 / 0.4692 | 0.0548 / 0.0548 / 0.0548 |
| stdin | 24849fc | 2.8022 / 2.8624 / 3.1790 | 0.7133 / 0.7305 / 0.7717 | 0.2331 / 0.2336 / 0.2365 |
| stdin | dc464d6 | 2.9346 / 2.9843 / 3.3183 | 0.5278 / 0.5418 / 0.5891 | 0.0979 / 0.0979 / 0.0986 |
| stdin_window | 24849fc | 2.7950 / 2.8322 / 2.8733 | 0.7417 / 0.7589 / 0.7718 | 0.2363 / 0.2368 / 0.2583 |
| stdin_window | dc464d6 | 2.9289 / 2.9740 / 3.3407 | 0.5872 / 0.6051 / 0.6391 | 0.1271 / 0.1271 / 0.1273 |
| scalar | 24849fc | 2.6978 / 2.7818 / 3.0476 | 0.3851 / 0.3997 / 0.4214 | 0.0079 / 0.0079 / 0.0079 |
| scalar | dc464d6 | 2.6875 / 2.8073 / 3.0878 | 0.3723 / 0.4129 / 0.4264 | 0.0079 / 0.0079 / 0.0079 |

| Mode | Scalars | Streams | db9ebfc | dc464d6 |
|---|---:|---:|---:|---:|
| prefix | 1000 | 8 | 0.1760 / 0.1773 / 0.1780 | 0.1471 / 0.1474 / 0.1476 |
| prefix | 1000 | 9 | 6.3897 / 6.4048 / 6.4213 | 0.1601 / 0.1606 / 0.1608 |
| prefix | 2000 | 8 | 0.3517 / 0.3623 / 0.3689 | 0.2931 / 0.2937 / 0.3070 |
| prefix | 2000 | 9 | 24.8247 / 24.8589 / 24.9307 | 0.3193 / 0.3197 / 0.3202 |
| prefix | 4000 | 8 | 0.7116 / 0.7141 / 0.7289 | 0.5860 / 0.5985 / 0.6086 |
| prefix | 4000 | 9 | 98.2832 / 98.4022 / 98.4978 | 0.6381 / 0.6433 / 0.6550 |
| window | 1000 | 8 | 0.4011 / 0.4017 / 0.4041 | 0.1701 / 0.1702 / 0.1743 |
| window | 1000 | 9 | 6.6634 / 6.6857 / 6.6906 | 0.1838 / 0.1840 / 0.1972 |
| window | 2000 | 8 | 0.8132 / 0.8169 / 0.8355 | 0.3402 / 0.3490 / 0.3609 |
| window | 2000 | 9 | 25.3598 / 25.4127 / 25.4569 | 0.3674 / 0.3688 / 0.3807 |
| window | 4000 | 8 | 1.6249 / 1.6354 / 1.6586 | 0.6845 / 0.6953 / 0.7050 |
| window | 4000 | 9 | 99.3776 / 99.5030 / 99.6357 | 0.7394 / 0.7476 / 0.7587 |

In the same job, a separate A/B against 3797837 with the previous copy
path measured the two-scalar stdin window at 0.258013 and 0.127178 ms
respectively. The corresponding one-scalar control was 0.098164 and
0.098123 ms, within the observed spread.

## Source cost

See [preview 15](preview15.md) for the three source styles. Against the
same ten short submissions, d94f2d6 accepted nine at first compilation
and the revised grammar accepted all ten. All 29 outputs matched after
one explicit-field retry on d94f2d6. The fixtures and expected results
are public. These are replay observations. There was no controlled model
experiment and no measurement of complete model token usage.

On Windows the local o200k_base vocabulary counted 646, 527 and 502
source tokens in the explicit, inferred and shortest variants of the
same ten examples. The fixed replay counted 555 submitted source tokens
and 32 diagnostic tokens for d94f2d6 including the retry, compared with
502 and zero on the revised compiler. Linux CI skips token counting
when the optional vocabulary is absent. Both hosts verified all 29
results on the final submissions.

## Windows x64

Measured locally on Windows 11. See [raw text clocks](windows-text.json)
and [raw interleaved clocks](windows-cursors.json). Windows reported
AMD64 Family 25 Model 68 Stepping 1. The CPU was not pinned. The
one-scalar stdin intervals overlap. This sample does not establish a
speedup on that path.

In the long Korean argument tests a newly built process often took
around two seconds in total, including the scalar control. Isolating
process creation in a separate probe showed delays before the process
handle returned. A Python control sometimes showed the delay too, and
repeated launches of the same file were usually much faster. The cause
is unresolved. The sub-millisecond compute figures exclude this cost.
An interrupted cursor run failed while removing an exited Windows image.
The benchmark retries transient sharing and access errors outside its
timers. The data below use a complete new run.

| Mode | Compiler | Build | Process | Compute |
|---|---|---:|---:|---:|
| argv | 24849fc | 19.4223 / 20.8634 / 21.8217 | 2196.9782 / 2216.2874 / 2243.4022 | 79.7639 / 97.6715 / 154.6928 |
| argv | dc464d6 | 19.1548 / 20.8253 / 21.1630 | 2094.2267 / 2101.7148 / 2112.7862 | 0.1398 / 0.2552 / 0.2648 |
| argv_direct | 24849fc | 19.9629 / 20.7656 / 22.1993 | 2189.7931 / 2211.6434 / 2229.6549 | 82.4781 / 101.5268 / 119.2702 |
| argv_direct | dc464d6 | 19.1835 / 20.5080 / 23.4866 | 2088.8498 / 2103.0950 / 2111.4165 | 0.0608 / 0.1250 / 0.1301 |
| stdin | 24849fc | 18.5213 / 19.9447 / 21.4515 | 50.0777 / 53.9873 / 56.2858 | 0.1878 / 0.2305 / 0.3530 |
| stdin | dc464d6 | 19.3604 / 20.3243 / 22.0832 | 50.6788 / 55.7142 / 62.7668 | 0.1387 / 0.2600 / 0.2744 |
| stdin_window | 24849fc | 19.1584 / 20.6283 / 21.9251 | 47.2119 / 51.2884 / 54.1747 | 0.1846 / 0.2904 / 0.3346 |
| stdin_window | dc464d6 | 19.8075 / 20.3735 / 22.3078 | 54.6413 / 59.4806 / 63.8656 | 0.1819 / 0.2872 / 0.3539 |
| scalar | 24849fc | 19.1505 / 20.8278 / 21.5508 | 2085.2070 / 2095.2790 / 2104.1934 | 0.0099 / 0.0155 / 0.0174 |
| scalar | dc464d6 | 18.7253 / 19.8744 / 21.1931 | 2087.8104 / 2093.1109 / 2100.8213 | 0.0096 / 0.0157 / 0.0175 |

| Mode | Scalars | Streams | db9ebfc | dc464d6 |
|---|---:|---:|---:|---:|
| prefix | 1000 | 8 | 0.2119 / 0.2314 / 0.4219 | 0.1887 / 0.1993 / 0.2539 |
| prefix | 1000 | 9 | 7.0986 / 7.2337 / 8.0282 | 0.2054 / 0.2333 / 0.4010 |
| prefix | 2000 | 8 | 0.4318 / 0.4723 / 0.5487 | 0.3771 / 0.4165 / 0.5366 |
| prefix | 2000 | 9 | 27.3331 / 27.7460 / 29.6592 | 0.4043 / 0.4298 / 0.5211 |
| prefix | 4000 | 8 | 0.8906 / 0.9473 / 1.6689 | 0.7654 / 0.8508 / 1.1865 |
| prefix | 4000 | 9 | 109.2230 / 110.2251 / 119.1045 | 0.8397 / 0.8842 / 0.9418 |
| window | 1000 | 8 | 0.4178 / 0.4460 / 0.4865 | 0.2274 / 0.2530 / 0.4708 |
| window | 1000 | 9 | 7.0308 / 7.3746 / 7.7846 | 0.2438 / 0.2710 / 0.4895 |
| window | 2000 | 8 | 0.8460 / 0.8768 / 0.9710 | 0.4852 / 0.5368 / 0.6628 |
| window | 2000 | 9 | 28.1403 / 29.0014 / 31.9930 | 0.5682 / 0.7109 / 1.0100 |
| window | 4000 | 8 | 1.6541 / 1.6735 / 1.9694 | 0.9325 / 1.0230 / 1.5659 |
| window | 4000 | 9 | 111.5343 / 115.7205 / 132.8437 | 1.0155 / 1.0400 / 1.1563 |

## Eight-lane SIMD feedback

Each of 3,000,000 dependent steps adds eight unsigned 16-bit lanes with
wrapping and subtracts with saturation. A scalar oracle checks the final
checksum 4765111716953519800, stored as a decimal string in the JSON to
avoid rounding. Each row includes 21 shuffled trials. The build clock
covers the Gyeol invocation or, for the Linux controls, both g++ commands
including the C++ driver and link. Process measures the ordinary image.
Compute measures the separate timed image after one warm call. The
differences between the Linux resident, C++ and assembly medians fall
inside their observed spreads.

Both compilers produced the same 21-byte resident loop
`660ffdc1660fd9c24983c5014d39f50f8cebffffff`. The two arithmetic instructions and
ret alone occupy nine bytes in the standalone leaf. Its array wrapper
occupies 336 bytes with eight i64 elements and 134 bytes with two
packed elements. The ABI loops call the wrapper. The inline loops still
convert values. The resident loops keep values in XMM registers and
contain no wrapper calls. The static sizes do not measure isolated
execution time. A dash means the loop size was not collected.

### Linux x86-64

[Raw results](linux-simd.json) from Actions run 50612964749 at 6f12c8c
on Intel Xeon 6975P-C, g++ 13.3.0 with -std=c++20 -O3 -march=x86-64
-fwrapv -fno-lto. The source for this loop and the compiler images match
dc464d6. This runner differs from the Linux text runner.

| Path | Loop bytes | Build | Process | Compute |
|---|---:|---:|---:|---:|
| feedback_abi | 144 | 1.8147 / 1.8855 / 2.1297 | 31.5408 / 31.7301 / 31.7890 | 31.2677 / 31.3187 / 31.3982 |
| feedback_inline | 269 | 2.2866 / 2.5664 / 2.6442 | 16.3761 / 16.4908 / 16.5205 | 16.1280 / 16.1427 / 16.2393 |
| feedback_resident | 21 | 2.2561 / 2.3752 / 2.5731 | 1.7481 / 1.7559 / 1.7819 | 1.5568 / 1.5635 / 1.5820 |
| packed_abi | 144 | 1.8544 / 2.0263 / 2.2532 | 24.0086 / 24.0767 / 24.1350 | 23.7207 / 23.7885 / 23.8751 |
| packed_inline | 67 | 2.1452 / 2.2077 / 2.6305 | 6.1566 / 6.1948 / 6.2175 | 5.9515 / 5.9856 / 6.0007 |
| packed_resident | 21 | 2.1150 / 2.1691 / 2.4665 | 1.7449 / 1.7535 / 1.7622 | 1.5598 / 1.5648 / 1.5758 |
| scalar_resident | – | 1.8445 / 1.8965 / 2.0889 | 62.8321 / 63.0145 / 63.1311 | 62.3580 / 62.5214 / 62.7434 |
| cpp | – | 602.4861 / 607.5159 / 610.6240 | 2.0969 / 2.1096 / 2.1221 | 1.5633 / 1.5695 / 1.5817 |
| asm_call | – | 564.6490 / 570.5761 / 575.5159 | 2.0974 / 2.1140 / 2.1371 | 1.5650 / 1.5763 / 1.5895 |
| asm_inline | – | 568.6065 / 571.0683 / 576.9964 | 2.0941 / 2.1009 / 2.1151 | 1.5648 / 1.5736 / 1.5860 |

### Windows x64

[Raw results](windows-simd.json) from the local machine. External
SysV C++ and assembly controls were measured only on Linux.

| Path | Loop bytes | Build | Process | Compute |
|---|---:|---:|---:|---:|
| feedback_abi | 144 | 18.6785 / 19.4801 / 20.9826 | 112.8906 / 151.9418 / 176.6499 | 59.8102 / 72.2903 / 96.7509 |
| feedback_inline | 269 | 18.6610 / 20.3531 / 22.4758 | 71.7640 / 73.5012 / 84.6857 | 28.2361 / 29.3954 / 31.8995 |
| feedback_resident | 21 | 20.1116 / 21.0433 / 21.9624 | 45.2949 / 48.6054 / 52.0805 | 2.4010 / 2.4839 / 2.5685 |
| packed_abi | 144 | 19.2530 / 20.2475 / 21.4981 | 89.2278 / 90.3035 / 98.4006 | 42.8176 / 44.2110 / 44.9217 |
| packed_inline | 67 | 18.7070 / 20.4578 / 21.2989 | 57.1898 / 60.7729 / 64.6964 | 13.4850 / 13.7132 / 14.1535 |
| packed_resident | 21 | 18.8684 / 20.5095 / 21.2571 | 46.3240 / 49.8384 / 52.3327 | 2.3800 / 2.4903 / 2.6358 |
| scalar_resident | – | 16.6820 / 17.9047 / 19.1806 | 117.2174 / 128.1073 / 144.3570 | 68.2260 / 75.0458 / 78.3919 |
