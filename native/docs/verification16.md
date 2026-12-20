# Preview 16 verification

Measurements use commit 03d09254429648a80a0f9530004114f46c113feb and the released
Preview 15 control f420e85. The Linux measurements come from GitHub
Actions run 50629791003. The Windows measurements use a separate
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
Compiler SHA-256 is 1f8e6c603a332ac01bfee36fad6ce2aae673d1ae6996686b7555c49741deb40a.
See [body bytes, inputs, hashes and raw clocks](windows-backend.json) and
[raw stream cases](windows-stream.json).

| Case and compiler | Build | Process | Compute |
|---|---:|---:|---:|
| feedback_new | 20.3816 / 20.8092 / 22.4748 | 43.7024 / 44.8638 / 48.6733 | 0.8052 / 0.8579 / 0.8837 |
| feedback_stable | 18.3639 / 19.3638 / 20.5299 | 43.0351 / 44.5206 / 50.3533 | 0.8143 / 0.8502 / 0.8889 |
| counter_new | 20.2784 / 21.4359 / 23.6704 | 43.7595 / 47.1268 / 52.1681 | 0.8072 / 0.8524 / 0.9119 |
| counter_noResident | 21.0440 / 22.3382 / 23.2620 | 52.5081 / 54.3654 / 58.8878 | 9.0371 / 9.4891 / 9.8120 |
| counter_stable | 19.0226 / 19.9219 / 20.4835 | 52.2374 / 55.7998 / 58.2001 | 9.1180 / 9.6310 / 9.8080 |
| live_new | 19.7176 / 21.5350 / 22.4578 | 42.0053 / 43.9175 / 45.4081 | 0.7975 / 0.8584 / 0.8843 |
| live_noResident | 20.1162 / 21.7059 / 22.4896 | 50.7420 / 55.1417 / 57.2975 | 9.0867 / 9.7181 / 10.0403 |
| live_stable | 18.6511 / 19.3992 / 20.2643 | 52.5529 / 55.6548 / 58.3227 | 9.0700 / 9.6255 / 9.9388 |
| inline_new | 18.8687 / 19.7350 / 20.9489 | 49.8293 / 51.3557 / 52.9860 | 5.7062 / 6.0207 / 6.1647 |
| inline_noInline | 19.6264 / 20.9695 / 21.9646 | 56.7319 / 60.2371 / 69.0088 | 11.7536 / 12.2568 / 12.5905 |
| inline_stable | 17.9660 / 18.3977 / 19.2383 | 56.6712 / 58.1937 / 68.0490 | 11.9428 / 12.5716 / 15.0447 |
| divisor_new | 19.0303 / 19.9615 / 22.5592 | 50.1333 / 55.1123 / 58.5676 | 5.5791 / 5.9140 / 6.5819 |
| divisor_noLoop | 19.0509 / 19.9421 / 20.9322 | 50.1058 / 54.2037 / 56.1887 | 5.5907 / 5.6788 / 6.5273 |
| divisor_noLoopDiv | 18.8365 / 19.5916 / 21.0952 | 56.3393 / 57.2445 / 60.3841 | 11.1086 / 11.2564 / 11.3680 |
| divisor_stable | 17.5402 / 18.6609 / 19.3589 | 56.1883 / 57.9024 / 61.7200 | 10.7209 / 11.2410 / 11.3206 |
| late_new | 19.5174 / 20.3470 / 21.9284 | 47.5905 / 50.5833 / 54.1364 | 2.4727 / 2.6000 / 4.5779 |
| late_noPromote | 19.5056 / 20.2166 / 21.6680 | 51.8736 / 54.8378 / 56.9240 | 6.8597 / 7.2491 / 7.5797 |
| late_stable | 18.4042 / 19.4609 / 20.1539 | 53.6580 / 57.9221 / 63.8434 | 9.2835 / 9.8019 / 11.7321 |
| invariant_new | 18.7492 / 19.6858 / 21.1935 | 46.2457 / 48.1842 / 52.8086 | 4.0536 / 4.1524 / 4.4028 |
| invariant_noHoist | 19.3430 / 20.0897 / 22.2601 | 48.5810 / 51.8626 / 55.7111 | 4.1249 / 4.2178 / 4.7063 |
| invariant_stable | 18.0891 / 19.3707 / 19.7503 | 51.2801 / 55.7369 / 58.6579 | 6.0762 / 6.1206 / 6.7545 |
| scaled_new | 19.0701 / 20.4411 / 21.5995 | 48.3484 / 49.9305 / 53.9526 | 1.6302 / 1.6608 / 3.3334 |
| scaled_noHoist | 19.2453 / 20.3638 / 22.0002 | 52.5776 / 57.5365 / 60.8993 | 8.3122 / 8.4288 / 8.6587 |
| scaled_stable | 18.1945 / 18.9747 / 19.5825 | 57.2079 / 59.8152 / 66.1867 | 11.3709 / 11.8362 / 14.8759 |
| conditional_new | 20.9672 / 22.8010 / 24.0473 | 48.7732 / 51.1051 / 61.6414 | 0.0475 / 0.0689 / 0.0975 |
| conditional_noBuilder | 20.8307 / 21.2233 / 22.9860 | 50.1335 / 51.9311 / 56.1497 | 2.3585 / 2.6317 / 2.6955 |
| conditional_stable | 19.1538 / 19.8227 / 21.8905 | 50.2360 / 53.9813 / 58.2670 | 2.3912 / 2.5944 / 2.7844 |

The emitted counter loop changed from 273 to 25 bytes.
The live loop changed from 272 to 24 bytes.
Both scheduled loops have zero calls. The application images still
contain fixed startup code, the wrapper and an independently checked leaf.

| Streaming case | Planned bytes | Exit or output | Resident KiB after writes |
|---|---:|---|---|
| status-baseline | 67500000 | R014 | 100000 rows → 18032 |
| status | 67500000 | old / new / 1500000 / 67500000 | 100000 rows → 4020, 1000000 rows → 47564, 3000000 rows → 126892 |
| status-repeat | 67500000 | old / new / 1500000 / 67500000 | 100000 rows → 3584, 1000000 rows → 3584, 3000000 rows → 3584 |
| wide | 74000000 | 10000000 | 100000 rows → 4016, 1000000 rows → 126892 |
| table | 67500000 | 3000000 / 1500000 / 67500000 | 100000 rows → 4020, 1000000 rows → 76976, 3000000 rows → 126896 |

## Linux x86-64

On Linux 7.0.0-1018-aws with Intel(R) Xeon(R) 6975P-C.
Compiler SHA-256 is 6251a9ec0b26ea54b44ee82ac19e8d2913c77bce09dc8d6b75c0d14716fcfce2.
See [body bytes, inputs, hashes and raw clocks](linux-backend.json) and
[raw stream cases](linux-stream.json).

| Case and compiler | Build | Process | Compute |
|---|---:|---:|---:|
| feedback_new | 2.2778 / 2.3012 / 2.3209 | 0.6728 / 0.6911 / 0.6960 | 0.5231 / 0.5250 / 0.5270 |
| feedback_stable | 2.1102 / 2.1269 / 2.1514 | 0.6825 / 0.6869 / 0.7001 | 0.5130 / 0.5217 / 0.5273 |
| counter_new | 2.3042 / 2.3199 / 2.3430 | 0.6830 / 0.6942 / 0.6977 | 0.5149 / 0.5228 / 0.5263 |
| counter_noResident | 2.3129 / 2.3418 / 2.3797 | 5.4058 / 5.4195 / 5.4370 | 5.2471 / 5.2559 / 5.2642 |
| counter_stable | 2.1216 / 2.1378 / 2.1815 | 5.4167 / 5.4254 / 5.4379 | 5.2359 / 5.2499 / 5.2592 |
| live_new | 2.3013 / 2.3192 / 2.3617 | 0.6888 / 0.6929 / 0.7045 | 0.5236 / 0.5248 / 0.5275 |
| live_noResident | 2.2980 / 2.3188 / 2.3458 | 5.4057 / 5.4133 / 5.4218 | 5.2354 / 5.2443 / 5.2555 |
| live_stable | 2.1342 / 2.1475 / 2.1590 | 5.4097 / 5.4185 / 5.4292 | 5.2368 / 5.2434 / 5.2540 |
| inline_new | 2.2183 / 2.2488 / 2.2930 | 4.0790 / 4.0841 / 4.0894 | 3.8978 / 3.9041 / 3.9091 |
| inline_noInline | 1.9040 / 1.9251 / 1.9635 | 5.6394 / 5.6509 / 5.6593 | 5.4631 / 5.4743 / 5.4941 |
| inline_stable | 2.0857 / 2.1028 / 2.1329 | 5.6339 / 5.6479 / 5.6651 | 5.4622 / 5.4686 / 5.4808 |
| divisor_new | 2.1907 / 2.2167 / 2.2287 | 2.9192 / 2.9947 / 3.0437 | 2.6801 / 2.7649 / 2.8086 |
| divisor_noLoop | 2.2114 / 2.2317 / 2.2579 | 3.1134 / 3.1254 / 3.1343 | 2.9482 / 2.9549 / 2.9600 |
| divisor_noLoopDiv | 1.8761 / 1.8939 / 1.9328 | 10.5550 / 10.5798 / 10.5891 | 10.3665 / 10.3780 / 10.3834 |
| divisor_stable | 1.7653 / 1.7863 / 1.8159 | 10.5560 / 10.5663 / 10.5828 | 10.3688 / 10.3743 / 10.3892 |
| late_new | 2.2787 / 2.2983 / 2.3489 | 2.2504 / 2.4827 / 2.5829 | 1.9873 / 2.2691 / 2.3601 |
| late_noPromote | 2.3235 / 2.3391 / 2.3644 | 10.0960 / 10.9190 / 11.2715 | 10.0228 / 10.9737 / 11.2186 |
| late_stable | 1.8115 / 1.8317 / 1.8511 | 11.4511 / 11.4607 / 11.4779 | 11.2638 / 11.2742 / 11.2871 |
| invariant_new | 2.2021 / 2.2279 / 2.2466 | 1.7155 / 2.0131 / 2.1680 | 1.6709 / 1.7634 / 1.9128 |
| invariant_noHoist | 2.2061 / 2.2511 / 2.2695 | 2.7696 / 2.7790 / 2.7846 | 2.6006 / 2.6084 / 2.6168 |
| invariant_stable | 1.7681 / 1.7816 / 1.8052 | 4.0719 / 4.0791 / 4.0879 | 3.8991 / 3.9107 / 3.9138 |
| scaled_new | 2.2343 / 2.2546 / 2.2706 | 1.6954 / 1.7562 / 1.7716 | 1.3015 / 1.4771 / 1.5788 |
| scaled_noHoist | 2.2479 / 2.2648 / 2.3069 | 3.8354 / 3.8420 / 3.8505 | 3.6611 / 3.6686 / 3.6754 |
| scaled_stable | 1.7687 / 1.7854 / 1.8100 | 10.5609 / 10.5712 / 10.5868 | 10.3708 / 10.3807 / 10.3946 |
| conditional_new | 2.8199 / 2.8455 / 2.8708 | 0.1853 / 0.1929 / 0.2081 | 0.0244 / 0.0248 / 0.0253 |
| conditional_noBuilder | 2.4584 / 2.5110 / 2.5345 | 7.3167 / 7.8012 / 7.8977 | 0.9614 / 1.0752 / 1.1347 |
| conditional_stable | 2.2915 / 2.3169 / 2.3527 | 7.0526 / 7.4818 / 7.8664 | 0.8707 / 1.0264 / 1.0791 |

The emitted counter loop changed from 273 to 25 bytes.
The live loop changed from 272 to 24 bytes.
Both scheduled loops have zero calls. The application images still
contain fixed startup code, the wrapper and an independently checked leaf.

| Streaming case | Planned bytes | Exit or output | Resident KiB after writes |
|---|---:|---|---|
| status-baseline | 67500000 | R014 | 100000 rows → 13796 |
| status | 67500000 | old / new / 1500000 / 67500000 | 100000 rows → 116, 1000000 rows → 116, 3000000 rows → 116 |
| status-repeat | 67500000 | old / new / 1500000 / 67500000 | 100000 rows → 112, 1000000 rows → 112, 3000000 rows → 112 |
| wide | 74000000 | 10000000 | 100000 rows → 120, 1000000 rows → 120 |
| table | 67500000 | 3000000 / 1500000 / 67500000 | 100000 rows → 88, 1000000 rows → 88, 3000000 rows → 88 |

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

## What the measurements support

* Adding a scalar update to the same million-iteration loop exposed the
  original slowdown. On Linux, the old counter case took 5.250 ms to
  compute. The new version took 0.523 ms, and disabling residency made it
  5.256 ms. The live sum also changed from 5.243 to 0.525 ms. The Windows
  live sum changed from 9.626 to 0.858 ms. An unused counter alone would
  have been a weak test for preserving an observable side effect.
* Moving a fixed quotient out of the scaled loop helped on both hosts.
  The smaller Windows invariant case has overlapping compute intervals.
  A change in this table does not justify hoisting operations which could
  trap before the loop runs. A loop with no iterations must remain safe.
* The cost of compilation increased across these paired workloads.
  For example, median counter build time went from 2.138 to 2.320 ms on
  Linux and 19.922 to 21.436 ms on Windows. These values include startup.
  The same source without the extra counter shows no clear compute gain.
* The first Windows status process rose from 4,020 to 126,892 KiB.
  The second stayed at 3,584 KiB. Linux status and status-repeat stayed at
  116 and 112 KiB respectively at the sample points. Successful completion
  within the original arena budget is reproducible. A claim of constant
  memory use for the full process across platforms would be unwarranted.

## Eight-lane reference on Linux

The separate [reference comparison](linux-simd16.json) repeats 3,000,000
eight-lane updates, returning 4765111716953519800. The input, CPU and
21-round timing protocol are shared within this comparison. The C++ and
assembly controls use g++ 13.3.0 with `-std=c++20 -O3 -march=x86-64
-fwrapv -fno-lto` for the reference executables only. The Gyeol build uses
the native compiler. To repeat on Linux with the reference compiler
available, run `python3 -I -B -S bench/feedback.py --cpp --repeat 21`.

| Implementation | Build | Process | Compute |
|---|---:|---:|---:|
| feedback_abi | 2.0257 / 2.0413 / 2.0767 | 31.3987 / 31.4396 / 31.5139 | 31.0226 / 31.1215 / 31.1890 |
| feedback_inline | 2.4053 / 2.5035 / 2.8925 | 16.2755 / 16.3270 / 16.4084 | 16.0294 / 16.0692 / 16.1124 |
| feedback_resident | 2.4739 / 2.5492 / 2.8266 | 1.7535 / 1.7589 / 1.7728 | 1.5555 / 1.5587 / 1.5713 |
| packed_abi | 1.8927 / 1.9676 / 2.2571 | 23.8852 / 23.9318 / 23.9846 | 23.6443 / 23.6523 / 23.6879 |
| packed_inline | 2.2651 / 2.3894 / 2.6572 | 6.1486 / 6.1594 / 6.1804 | 5.9383 / 5.9514 / 5.9583 |
| packed_resident | 2.3077 / 2.3671 / 2.4297 | 1.7557 / 1.7639 / 1.7723 | 1.5583 / 1.5670 / 1.5770 |
| scalar_resident | 2.4878 / 2.5651 / 2.6179 | 23.4416 / 23.4695 / 23.5073 | 23.1559 / 23.1734 / 23.1909 |
| cpp | 594.4361 / 599.9440 / 605.7949 | 2.0951 / 2.1019 / 2.1199 | 1.5538 / 1.5631 / 1.5669 |
| asm_call | 560.6082 / 563.4493 / 568.8021 | 2.0960 / 2.1029 / 2.1130 | 1.5660 / 1.5719 / 1.5880 |
| asm_inline | 560.4782 / 564.9106 / 569.8828 | 2.1037 / 2.1168 / 2.1255 | 1.5612 / 1.5684 / 1.5768 |

The two resident representations generate the same 21-byte inner loop.
Their wrappers take 336 and 134 bytes respectively and both leaf bodies
take 9 bytes. The compute intervals for the resident, C++ and inlined
assembly implementations overlap. These results describe this one
recurrence. They cannot resolve a ranking among those implementations
or substitute for a full application benchmark.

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
