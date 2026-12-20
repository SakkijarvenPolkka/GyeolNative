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

The measured compiler revision is dc464d6. The archive and reporting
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
