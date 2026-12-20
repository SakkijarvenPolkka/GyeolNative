# Preview 16 verification

Measurements use commit 26f2e434654ee37d0a8ac6852412beed35401a90 and the released
Preview 15 control f420e85. The Linux measurements come from GitHub
Actions run 50631581034. The Windows measurements use a separate
local x64 machine. The later evidence and documentation commit must
reproduce both native compiler hashes. No result here establishes a
general speed ratio against another language or an agent cost advantage.

## What changed

The [backend experiment](../bench/backend.py) builds independent compiler
variants by disabling one decision at a time. Each runs the same source
and input with the same optimization defaults otherwise. For division,
compare noLoop with noLoopDiv to hold scheduling fixed. A pass can
enable later passes, especially when scalar inlining allows scheduling.
The stable compiler is a whole-release control, so its difference cannot
be attributed to one pass.

* feedback is the original SIMD recurrence. counter adds a scalar update.
  live includes a sum of all induction values in the returned checksum.
  Each runs 1,000,000 iterations. The kernel is nine bytes on its private
  ABI. The loop includes the counter, comparison and branch. Wrapper bytes
  are outside both ranges.
* inline passes an expression and a literal to a pure leaf for 3,000,000
  iterations. divisor uses an immutable local equal to seven and signed
  dividends of both signs for 4,000,000 iterations.
* late declares seven values before a loop of 6,000,000 squares and reads
  them afterwards. invariant multiplies by a fixed product for 5,000,000
  iterations. scaled includes a fixed quotient over 4,000,000 iterations.
* conditional appends one of two strings to a nonempty prefix while also
  updating a live scalar. The 3,000 iterations keep the old copy path
  within its arena budget.

Each variant validates ordinary output at 0, 1, 17, 333 and the full
input. The harness checks each timed result against the same independent
oracle. Each of 21 shuffled rounds builds a new ordinary image and verifies
its digest. Build includes compiler startup and file creation. Process
includes ordinary launch and I/O. Compute uses a separate timed image
after a silent warmup. Clock frequency is recorded per observation.
All columns are inclusive Q1 / median / Q3 in milliseconds. No core
pinning or frequency control was assumed. Overlapping intervals are
inconclusive for small differences. Even a clear compute benefit can
leave end-to-end time unchanged on short programs.

## Windows x86-64

On Windows 11 with AMD64 Family 25 Model 68 Stepping 1, AuthenticAMD.
Compiler SHA-256 is 80dbd1e55fef6c2c92f387d0d9b60527287f35604f5c0675ffceeeeb1d41bbe7.
See [body bytes, inputs, hashes and raw clocks](windows-backend.json) and
[raw stream cases](windows-stream.json).

| Case and compiler | Build | Process | Compute |
|---|---:|---:|---:|
| feedback_new | 19.8199 / 20.5979 / 21.5313 | 43.3285 / 44.8083 / 47.8840 | 0.8022 / 0.8266 / 0.8994 |
| feedback_stable | 18.7582 / 19.4667 / 19.7027 | 42.7599 / 44.2878 / 45.7332 | 0.8076 / 0.8503 / 0.8800 |
| counter_new | 19.7851 / 20.4004 / 20.8046 | 41.6924 / 42.4281 / 44.3705 | 0.8039 / 0.8546 / 0.8903 |
| counter_noResident | 20.0947 / 20.4365 / 21.7192 | 51.4007 / 53.7547 / 55.5949 | 9.5592 / 9.6544 / 9.7509 |
| counter_stable | 18.0666 / 19.4305 / 20.2240 | 52.5759 / 53.6095 / 54.9005 | 9.5280 / 9.6036 / 9.9835 |
| live_new | 19.8548 / 20.8751 / 21.9522 | 42.7034 / 43.8256 / 47.1184 | 0.8075 / 0.8401 / 0.8727 |
| live_noResident | 19.4453 / 20.1224 / 21.0023 | 50.9061 / 52.5969 / 54.7101 | 9.4957 / 9.6177 / 9.7328 |
| live_stable | 18.3156 / 18.6732 / 20.2312 | 51.1819 / 54.2258 / 55.7867 | 9.2637 / 9.5859 / 9.7673 |
| inline_new | 18.3753 / 19.2885 / 20.5311 | 50.5349 / 51.6405 / 53.0708 | 5.9913 / 6.0360 / 6.1419 |
| inline_noInline | 18.4435 / 19.0476 / 20.3654 | 55.0504 / 57.9668 / 64.1379 | 12.1418 / 12.4309 / 12.7540 |
| inline_stable | 17.5278 / 18.2101 / 19.1375 | 56.8068 / 59.0188 / 61.0620 | 12.2569 / 12.3962 / 12.7624 |
| divisor_new | 18.7795 / 19.5448 / 20.2398 | 48.7432 / 51.4516 / 54.0104 | 5.5356 / 5.7587 / 6.1321 |
| divisor_noLoop | 18.6321 / 19.2887 / 20.2727 | 49.6528 / 51.9572 / 53.9089 | 5.5699 / 5.7280 / 5.9281 |
| divisor_noLoopDiv | 19.2908 / 19.8433 / 20.3594 | 54.8537 / 55.8151 / 57.4780 | 11.0935 / 11.2787 / 11.3804 |
| divisor_stable | 16.8676 / 17.7691 / 18.5160 | 55.9557 / 56.5838 / 57.8699 | 11.0525 / 11.2356 / 11.2805 |
| late_new | 18.3748 / 19.4945 / 20.1375 | 46.0308 / 47.7584 / 49.5651 | 2.5028 / 3.3972 / 5.0378 |
| late_noPromote | 18.9744 / 20.8753 / 21.6202 | 50.4265 / 51.6627 / 55.4996 | 6.7835 / 6.9161 / 7.0801 |
| late_stable | 16.7607 / 17.8771 / 18.5807 | 53.5621 / 57.7698 / 59.6728 | 9.6700 / 9.7086 / 10.3815 |
| invariant_new | 17.9816 / 18.6030 / 19.5360 | 45.8815 / 46.6830 / 50.4019 | 4.0986 / 4.1901 / 4.5050 |
| invariant_noHoist | 19.1490 / 19.8529 / 20.1907 | 48.2749 / 51.1879 / 53.2965 | 4.0663 / 4.2147 / 4.6511 |
| invariant_stable | 17.6934 / 18.5327 / 18.9266 | 50.7197 / 52.2711 / 53.7629 | 6.0580 / 6.1536 / 6.5631 |
| scaled_new | 19.0338 / 19.3532 / 19.8996 | 45.2967 / 46.4862 / 48.3609 | 1.6671 / 1.7713 / 2.6950 |
| scaled_noHoist | 18.6803 / 19.5394 / 20.3545 | 52.9526 / 54.4204 / 55.1402 | 7.9409 / 8.3342 / 8.6693 |
| scaled_stable | 17.8628 / 18.0781 / 18.8414 | 54.6713 / 55.5546 / 57.3452 | 10.9592 / 11.3534 / 11.6649 |
| conditional_new | 21.2986 / 21.9625 / 22.7489 | 48.3953 / 49.8830 / 51.9981 | 0.0472 / 0.0474 / 0.0904 |
| conditional_noBuilder | 20.2740 / 21.1005 / 21.5792 | 48.4583 / 49.3023 / 50.7307 | 2.3056 / 2.3574 / 2.4304 |
| conditional_stable | 18.6758 / 18.9824 / 20.4599 | 48.2925 / 49.8085 / 52.2521 | 2.3131 / 2.4256 / 2.4945 |

The emitted counter loop changed from 273 to 25 bytes.
The live loop changed from 272 to 24 bytes.
Both scheduled loops have zero calls. The application images still
contain fixed startup code, the wrapper and an independently checked leaf.

| Streaming case | Planned bytes | Exit or output | Resident KiB after writes |
|---|---:|---|---|
| status-baseline | 67500000 | R014 | 100000 rows → 18032 |
| status | 67500000 | old / new / 1500000 / 67500000 | 100000 rows → 4028, 1000000 rows → 16064, 3000000 rows → 94132 |
| status-repeat | 67500000 | old / new / 1500000 / 67500000 | 100000 rows → 3584, 1000000 rows → 3584, 3000000 rows → 3584 |
| wide | 74000000 | 10000000 | 100000 rows → 4020, 1000000 rows → 94128 |
| table | 67500000 | 3000000 / 1500000 / 67500000 | 100000 rows → 4008, 1000000 rows → 39076, 3000000 rows → 126884 |

## Linux x86-64

On Linux 7.0.0-1020-azure with AMD EPYC 9V74 80-Core Processor.
Compiler SHA-256 is 9f76ebbbc33b8df1cbb3035037c71e052750aab859aad0e26631f7bbe105042b.
See [body bytes, inputs, hashes and raw clocks](linux-backend.json) and
[raw stream cases](linux-stream.json).

| Case and compiler | Build | Process | Compute |
|---|---:|---:|---:|
| feedback_new | 2.9919 / 3.1041 / 3.2025 | 1.0772 / 1.0856 / 1.1051 | 0.8231 / 0.8251 / 0.8286 |
| feedback_stable | 2.7274 / 2.8547 / 2.9019 | 1.0680 / 1.0772 / 1.0913 | 0.8195 / 0.8222 / 0.8271 |
| counter_new | 2.9348 / 3.1187 / 3.2027 | 1.0744 / 1.0861 / 1.0974 | 0.8160 / 0.8242 / 0.8269 |
| counter_noResident | 2.8920 / 2.9729 / 3.1305 | 6.9726 / 6.9858 / 6.9992 | 6.6949 / 6.7061 / 6.7115 |
| counter_stable | 2.7692 / 2.8983 / 2.9865 | 6.9697 / 6.9816 / 6.9949 | 6.6923 / 6.7035 / 6.7135 |
| live_new | 2.9540 / 3.1435 / 3.2843 | 1.0770 / 1.0854 / 1.0968 | 0.8196 / 0.8208 / 0.8233 |
| live_noResident | 2.9900 / 3.1958 / 3.2697 | 6.9697 / 6.9913 / 7.0136 | 6.6895 / 6.6993 / 6.7150 |
| live_stable | 2.7536 / 2.8282 / 2.9537 | 6.9515 / 6.9664 / 6.9910 | 6.6926 / 6.7048 / 6.7144 |
| inline_new | 2.7737 / 2.9026 / 3.0482 | 4.3596 / 4.3718 / 4.3833 | 4.1039 / 4.1105 / 4.1183 |
| inline_noInline | 2.6257 / 2.6625 / 2.8480 | 8.4849 / 8.5228 / 8.5448 | 8.2077 / 8.2233 / 8.2400 |
| inline_stable | 2.6361 / 2.7669 / 2.8553 | 8.4752 / 8.4996 / 8.5460 | 8.2043 / 8.2328 / 8.2594 |
| divisor_new | 2.7070 / 2.8126 / 3.0273 | 3.9811 / 3.9939 / 4.0411 | 3.7277 / 3.7423 / 3.7537 |
| divisor_noLoop | 2.7988 / 2.9490 / 3.0136 | 3.9851 / 3.9945 / 4.0054 | 3.7348 / 3.7458 / 3.7488 |
| divisor_noLoopDiv | 2.6162 / 2.7348 / 2.9257 | 7.9271 / 7.9449 / 7.9790 | 7.6545 / 7.6610 / 7.6735 |
| divisor_stable | 2.4780 / 2.5749 / 2.7449 | 7.9302 / 7.9553 / 7.9717 | 7.6566 / 7.6614 / 7.6797 |
| late_new | 2.8262 / 2.9352 / 3.0855 | 1.8900 / 1.9017 / 1.9448 | 1.6345 / 1.6494 / 1.6592 |
| late_noPromote | 2.8210 / 2.9448 / 3.0509 | 4.6224 / 4.6492 / 4.6610 | 4.3736 / 4.3811 / 4.3993 |
| late_stable | 2.5599 / 2.6955 / 2.8008 | 6.0860 / 6.0960 / 6.1496 | 5.8262 / 5.8358 / 5.8513 |
| invariant_new | 2.7557 / 2.8987 / 2.9607 | 1.6162 / 1.6282 / 1.6419 | 1.3646 / 1.3699 / 1.3810 |
| invariant_noHoist | 2.7984 / 2.9665 / 3.0738 | 2.9952 / 3.0147 / 3.0379 | 2.7402 / 2.7507 / 2.7683 |
| invariant_stable | 2.5107 / 2.6318 / 2.7233 | 4.3584 / 4.3705 / 4.3965 | 4.1131 / 4.1209 / 4.1346 |
| scaled_new | 2.8951 / 2.9835 / 3.0451 | 1.3360 / 1.3635 / 1.3843 | 1.0941 / 1.1036 / 1.1087 |
| scaled_noHoist | 2.8309 / 2.9909 / 3.1166 | 5.8556 / 5.8736 / 5.9265 | 5.5808 / 5.6161 / 5.6414 |
| scaled_stable | 2.5286 / 2.5952 / 2.6950 | 7.9401 / 7.9640 / 7.9901 | 7.6656 / 7.6722 / 7.6842 |
| conditional_new | 3.0975 / 3.1638 / 3.3640 | 0.2849 / 0.2953 / 0.3210 | 0.0324 / 0.0324 / 0.0325 |
| conditional_noBuilder | 2.8875 / 2.9702 / 3.1438 | 11.8146 / 11.9246 / 11.9687 | 1.3211 / 1.4052 / 1.4885 |
| conditional_stable | 2.7455 / 2.8116 / 2.9897 | 11.7712 / 11.8744 / 12.0741 | 1.3437 / 1.4557 / 1.5502 |

The emitted counter loop changed from 273 to 25 bytes.
The live loop changed from 272 to 24 bytes.
Both scheduled loops have zero calls. The application images still
contain fixed startup code, the wrapper and an independently checked leaf.

| Streaming case | Planned bytes | Exit or output | Resident KiB after writes |
|---|---:|---|---|
| status-baseline | 67500000 | R014 | 100000 rows → 13708 |
| status | 67500000 | old / new / 1500000 / 67500000 | 100000 rows → 116, 1000000 rows → 116, 3000000 rows → 116 |
| status-repeat | 67500000 | old / new / 1500000 / 67500000 | 100000 rows → 120, 1000000 rows → 120, 3000000 rows → 120 |
| wide | 74000000 | 10000000 | 100000 rows → 116, 1000000 rows → 116 |
| table | 67500000 | 3000000 / 1500000 / 67500000 | 100000 rows → 92, 1000000 rows → 92, 3000000 rows → 92 |

## Reading the stream results

The [stream harness](../bench/streaming.py) feeds the same plain status
source to both compilers. It holds an earlier string through the loop,
counts status 500 and reads a final string. The two sentinel lines are
outside the 67,500,000-byte workload. The control stops with R014 before
consuming the planned payload. status-repeat launches exactly the same
new executable again. The table example counts with owned string keys.
The wide case alternates Korean and emoji rows, then validates the slice
after each possible UTF-8 cache reuse. These are correctness and memory
observations. Each stream is a single run, not a throughput comparison.

The sampler measures the target working set on Windows and VmRSS on
Linux immediately after writes to the pipe. The reader may lag the
writer. These points are not a continuous peak trace or a measurement
of live strings. Different first and second Windows launches must be
reported separately. The cause of any increase remains unresolved.
The text arena is still 32 MiB. The owner arena is separate. A possible
escaping value can keep the whole region alive and eventually raise R014.

## Reading the matched measurements

* Compare the same 1,000,000-iteration source across the stable compiler,
  current compiler and a build with register residency disabled. On Linux
  the counter case changed from 6.704 to 0.824 ms of computation.
  Disabling residency gave 6.706 ms. The live sum changed from
  6.705 to 0.821 ms on Linux and 9.586 to 0.840 ms on Windows.
  That second test consumes the counter in its result.
* The scaled case isolates a loop-invariant quotient. The medians with
  hoisting disabled and enabled were 5.616 and 1.104 ms on
  Linux and 8.334 and 1.771 ms on Windows.
  The smaller Windows invariant case has overlapping intervals.
  Even when hoisting helps, a loop with zero iterations must never
  evaluate a possibly trapping expression from a skipped body.
* Building also has a cost. Median counter build time changed from
  2.898 to 3.119 ms on Linux and 19.430 to 20.400 ms on Windows.
  These include compiler startup. Of the nine paired cases, the median
  build time increased in 9 on Linux and 9 on Windows. No improvement
  in compilation latency is claimed. The control without any extra scalar
  work took 0.822 and 0.825 ms to compute on Linux.

## Windows working set with no rows

[The idle control](../bench/idle.py) uses the exact status program
with a row count of zero. The target is left waiting on an empty pipe.
After 14 samples over 2.5 seconds, the harness sends only the old and
new sentinels, checks both, and verifies zero counts. Each compiler builds
at three new paths with balanced order. Each path runs twice. The table
shows medians of the three final samples for each launch in KiB. Inspect
[the complete traces](windows-idle.json) for the sample times, page
fault counts, process private bytes, image layouts and hashes.

| Compiler | Writable .gwork MiB | First working set KiB | Second working set KiB | First private KiB |
|---|---:|---:|---:|---:|
| Preview 15 | 84 | 94132 | 3560 | 86768 |
| Build 1c0935d | 116 | 126904 | 3564 | 119600 |
| Preview 16 | 84 | 94132 | 3564 | 86768 |

The intermediate compiler linked an unused 32 MiB owner arena just to
rewind temporary text. It also included the associated collection code.
The current compiler selects the ordinary extended image for text-only
scopes and includes the rewind service there. The Windows PE section
and Linux ELF writable segment are checked in [lifetime tests](../tests/lifetimes.py)
for text, vectors and maps, with and without timing. The separate limits
on individual strings and text allocation are unchanged.

The first Windows process can still grow while receiving no input at
all. The measurement rules out the number of rows as a necessary cause.
It does not identify what causes those pages to become resident. Even a
small working set can coexist with a much larger private commitment.
The idle controls used the same laptop during regression testing. These
samples are evidence of memory use and do not measure speed. Reproduce
with `python -I -B -S bench/idle.py --stable OLD --prior CANDIDATE`
using Windows binaries built from f420e85 and 1c0935d respectively.

## Eight-lane reference on Linux

The separate [reference comparison](linux-simd16.json) repeats 3,000,000
eight-lane updates, returning 4765111716953519800. The input, CPU and
21-round timing protocol are shared within this comparison. The C++ and
assembly controls use g++ (Ubuntu 13.3.0-6ubuntu2~24.04.1) 13.3.0 with
`-std=c++20 -O3 -march=x86-64 -fwrapv -fno-lto` for the reference executables only.
The Gyeol build uses the native compiler. To repeat on Linux with the
reference compiler available, run
`python3 -I -B -S bench/feedback.py --cpp --repeat 21`.

| Implementation | Build | Process | Compute |
|---|---:|---:|---:|
| feedback_abi | 2.8229 / 2.9165 / 2.9671 | 43.3733 / 43.6065 / 43.7856 | 42.8017 / 42.8920 / 43.2505 |
| feedback_inline | 3.1270 / 3.2571 / 3.3830 | 20.3679 / 20.4082 / 20.4576 | 19.9804 / 19.9987 / 20.0153 |
| feedback_resident | 3.2102 / 3.3203 / 3.3482 | 2.7395 / 2.7644 / 2.7925 | 2.4573 / 2.4662 / 2.4834 |
| packed_abi | 2.8656 / 2.9050 / 2.9725 | 31.6968 / 31.8404 / 32.0027 | 31.1893 / 31.2720 / 31.5195 |
| packed_inline | 3.0607 / 3.1596 / 3.2270 | 10.1653 / 10.1973 / 10.2150 | 9.8309 / 9.8448 / 9.8551 |
| packed_resident | 2.9568 / 3.0709 / 3.1500 | 2.7343 / 2.7590 / 2.7954 | 2.4661 / 2.4738 / 2.4860 |
| scalar_resident | 3.1192 / 3.2649 / 3.3901 | 27.8407 / 27.8711 / 27.9275 | 27.4085 / 27.4637 / 27.5854 |
| cpp | 766.4744 / 781.6530 / 791.9973 | 3.1300 / 3.1807 / 3.2122 | 2.4615 / 2.4692 / 2.4739 |
| asm_call | 721.3244 / 731.7857 / 746.2522 | 4.7820 / 4.8279 / 4.8824 | 4.1061 / 4.1181 / 4.1315 |
| asm_inline | 729.0822 / 747.1152 / 765.1516 | 3.1376 / 3.1755 / 3.2383 | 2.4625 / 2.4692 / 2.4830 |

The two resident representations generate the same 21-byte inner loop.
Their wrappers take 336 and 134 bytes respectively and both leaf bodies
take 9 bytes. The compute intervals for feedback_resident, cpp and
asm_inline overlap. These results describe one recurrence on one processor.
They do not establish a ranking for full applications.

## Reproduce from native

~~~sh
python3 -I -B -S tests/run.py
python3 -I -B -S tests/evidence16.py --current
python3 -I -B -S bench/backend.py --stable "$PREVIEW15" --repeat 21
python3 -I -B -S bench/streaming.py --baseline "$PREVIEW15"
~~~

PREVIEW15 points to the native compiler built from f420e85 on the same
host. Use python on Windows. [The release tests](../tests/packages.py)
extract clean trees and rebuild. [The compiler controls](../tests/variants.py)
produce offline variants from the same sources. [The data audit](../tests/evidence16.py)
recomputes the quartiles and checks branch targets, control switches,
checksums, inputs and stream evidence. See [the pilot](agent-pilot.md)
for separate, incomplete evidence about agent development cost.
