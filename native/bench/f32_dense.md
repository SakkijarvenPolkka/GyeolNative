# Hosted binary32 dot and dense projection

Run these commands in `native` after rebuilding a hosted compiler.
The second command checks a small synthetic dot and the third checks
the complete set, including the large synthetic projection. Each
`--out` directory must be new.

~~~sh
python3 -I -B -S tests/f32_scalar.py
python3 -I -B -S bench/f32_dense.py --out build/dense-quick --quick
python3 -I -B -S bench/f32_dense.py --out build/dense-full --previous /path/to/P43/gyeol-linux-x64 --cycles 4 --rss 5
~~~

Use the ordinary compiler CLI to run [the source](f32_dense.gy) directly.

~~~sh
build/gyeol-linux-x64 check bench/f32_dense.gy --json
build/gyeol-linux-x64 build bench/f32_dense.gy -o build/projection
build/gyeol-linux-x64 inspect bench/f32_dense.gy --symbols
build/projection 127 1 1 137
build/projection 2048 5632 -1 137
~~~

On Windows use `build/gyeol.exe`, a local `.exe` output name and the
Windows P43 compiler for `--previous`. The driver emits both x64 targets
and executes only the host format. The Python standard library suffices.
No weights or external compute library are needed.

## Data and arithmetic

Arguments are K, N, signed repeat count and a 32-bit seed. For M=1 the
input vector has K entries. Each of N contiguous rows of weights has K
entries. The large case uses K=2048 and N=5632, the dimensions of a
[TinyLlama FFN projection](https://huggingface.co/TinyLlama/TinyLlama-1.1B-Chat-v1.0/blob/main/config.json).
All values come from a seeded generator. No trained model runs here.

The state starts at 137 by default. Each draw first applies
`s=(1664525*s+1013904223) & 4294967295`, then takes the upper 16 bits
minus 32768. Draw the input first and divide it by 32767. Next draw
each weight and divide by 1048573. At each row, start at positive zero.
Add one rounded product at a time in increasing K order. After each
projection, mix every output bit pattern into a wrapping 64-bit checksum
and flip the first input sign if K is nonzero. A positive repeat count
prints the checksum and each final output word. A negative count runs
its absolute number of rounds and prints only the checksum.

The driver keeps the loop order and data generation identical for three
numeric choices. With `--previous`, the P43 compiler also builds f64.

| Name | Input and weights | Multiply and add | Output |
| --- | --- | --- | --- |
| f64 | f64 | f64 | f64 |
| f32 | f32 | f32 | f32 |
| wide | f32 | explicit conversion of each operand to f64 | f64 |

The reference streams the same draws, tracks integer dot products and
divides by `32767*1048573` as an exact rational. It separately models the
ordered results for each width. For these bounded inputs the binary32
products fit exactly in binary64 before rounding, and the generator's
odd denominators below 2^20 keep inexact divisions away from a binary32
midpoint by more than binary64 rounding error. Compare every output word
for the first two input states. Report maximum absolute error, RMSE and
relative L2 against the rational result. Relative L2 is absent for a zero
reference norm. This numerical check does not establish a program proof.

## Reading the logs

* `build.json` and the inspect files record the compiler hashes, complete
  image lengths, projection spans and raw bytes. Repeated ordinary builds
  must reproduce their bytes. Compilation includes starting the compiler.
* `rows-KxN.json` contains both sets of integer numerators and observed
  output words. `case-KxN.json` holds the denominator, errors and samples.
  Live payload lengths exclude vector capacity and old allocations.
  Linux peak RSS comes from separate untimed single-round runs via
  `wait4`. If the launcher's own peak could account for the result,
  the median is left unset and the raw values remain available.
* Zero cycles checks results only. A cycle times all rows of a balanced
  order design. Four implementations and four cycles give 16 paired
  samples. In each pair a timed program measures one round and a longer
  run, with the order reversed across cycles. Each invocation has a silent
  warmup. Record the measured ticks and frequency, and verify every
  checksum. `oneMs` and `totalMs` include data generation. `extraMs`
  estimates the cost of one more projection as
  `(totalMs-oneMs)/(rounds-1)`. This includes row checksum and sign
  updates and remains sensitive to variation in initialization time.
  The raw time summaries keep every trial. A stalled one-round invocation
  may give a zero or negative estimate. For paired speedups only, retain
  the zero-based indices in `pairedTrials` where all estimates are positive.
  With fewer than two such blocks the speedup table stays empty. Check
  this behavior with `python3 -I -B -S tests/f32_timing.py`.
  Report medians and inclusive quartiles. A paired speedup over one means
  the denominator implementation took less time. These timings depend
  on the host and input shape.
