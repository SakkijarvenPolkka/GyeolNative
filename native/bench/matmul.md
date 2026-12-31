# Matrix products on x86-64

Run [the driver](matmul.py) from `native/` with a verified older compiler
and a separately rebuilt candidate. Python 3 uses the standard library.
The optional [C control](matmul.c) uses an installed GCC for this comparison.
Neither is part of the native compiler. Each `--out` directory must be new.
These commands use Linux executable names.

~~~sh
old=/absolute/path/to/previous/native/build/gyeol-linux-x64
new=build/gyeol-linux-x64
python3 -I -B -S tests/vec_numeric_loops.py --baseline "$old"
python3 -I -B -S tests/vec_schedule_interop.py --baseline "$old"
python3 -I -B -S bench/matmul.py --baseline "$old" --candidate "$new" \
  --builds 16 --cycles 4 --macs 16000000 --out build/matmul \
  --shapes 8x8x8 31x17x53 64x64x64 96x257x71 192x192x192 \
           128x256x255 128x256x256 128x256x257 256x256x256 32x512x512
python3 -I -B -S bench/matmul.py --baseline "$old" --candidate "$new" \
  --builds 16 --cycles 4 --macs 160000000 --out build/projection \
  --increment --types f64 --orders rows \
  --shapes 1x288x288 1x288x768 1x768x288 8x288x768 1x288x32000
~~~

## What the inputs mean

`MxDxN` multiplies an M by D input by a D by N matrix. The output has
M rows and N columns. All inputs come from the same deterministic sequence
with seed 137. Dimensions are runtime arguments. A small input changes
before each round and a digest covers every output word after every round.
The integer control multiplies and adds unsigned 64-bit words, so overflow
agrees with the low 64 bits. Floating products and sums remain separate.
GCC uses `-O2` and `-O3` with `-fno-fast-math -ffp-contract=off -mno-fma`.
Its ordinary, separately callable product has a restricted output pointer.

| Order | Weight layout | Inner operation |
| --- | --- | --- |
| ijk | D by N | Ordered dots with a strided weight index |
| ikj | D by N | Update adjacent outputs with adjacent weights |
| rows | N by D | One scalar dot over a contiguous weight row |

Compare the two compilers **within one row**. Moving between rows changes
the source and memory access. In `rows` the generator directly creates
the transposed weights. Converting an existing matrix would cost extra.
For a given output the additions always visit k in increasing order.
Synthetic projection sizes model matrix work without timing an entire model.

The driver runs `check --json`, ordinary `build` and `inspect --symbols`.
It extracts the actual product bytes from the ordinary image and requires
them to occur in the `--timed` image. Nine small shapes including empty
dimensions are checked against Python. For every timed shape all ordinary
and timed implementations must match the same digest. The separate vec
test exercises overflow, trap sites, dependence, NaN payloads, signed zero
and rounding against disabled optimizations and the optional older compiler.
It builds and inspects both x64 targets and executes only the local host.

The column pass can compute neighboring `ijk` outputs together. It
preserves the input layout and the addition order for each result.
The `rows` case uses a different source layout and stays separate.
To test the previous matrix candidate and the release as controls,
supply paths to their host executables from `native/`.

~~~bash
python3 -I -B -S tests/vec_column_loops.py --baseline "$P43" --previous "$PREVIOUS"
~~~

## Reading the numbers

* `report.json` retains all commands, source and image hashes, elapsed
  clock ticks, clock frequencies, execution order, CPU affinity when
  available, and unfiltered medians and inclusive quartiles. The default
  `--cycles 0` performs correctness checks and builds only.
* With four implementations each cycle runs four balanced orders, giving
  four trials per implementation. Each timed invocation warms once before
  measuring. The time includes allocation, initialization, changed inputs,
  clearing and the digest. Process startup and compilation are outside it.
  A budget of B multiply-adds requests ceil(B / (M D N)) rounds, capped
  at 1,024. Inspect the actual fourth argument before comparing sizes.
* `--increment` alternates a single round with one plus the requested
  rounds for each implementation. For each pair, subtract the single
  time and divide by the number of extra rounds. `additionalRoundMs`
  summarizes those differences, which can be noisy or negative. Each
  additional round includes the input edit, clearing and the digest.
* `buildMs` measures a separate ordinary command including process startup
  and file creation. The driver checks repeat hashes on Linux. Gyeol
  `kernelBytes` measures the inspected body, including checked fallbacks.
  On Linux with `nm`, GCC reports the whole product symbol. Different
  prologues, executable formats and linking limit direct size comparisons.
* Treat host load, power-of-two strides, working-set size, short timers
  and one-time setup as separate sources of variation. Report slowdowns
  and neighboring dimensions as well as improvements.
