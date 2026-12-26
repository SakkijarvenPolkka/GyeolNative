# Comparing binary64 loops on x86-64

Run [the driver](f64_loops.py) from `native/` on Windows or Linux with
Python 3, a released Gyeol compiler and GCC. Supply a fresh output directory
for every invocation. The paths below use the Linux executable names. On
Windows, point `--baseline` and `--candidate` at the corresponding EXEs and
pass `--cc` the full path to `gcc.exe` if necessary.

~~~sh
python3 -I -B -S bench/f64_loops.py --baseline build/previous --out build/check-loops
python3 -I -B -S bench/f64_loops.py --baseline build/previous --candidate build/gyeol-linux-x64 --cycles 2 --elements 4194304 --out build/time-loops
~~~

The first command checks the released compiler against Python and GCC.
The second adds a distinct candidate and times all three. The report records
binary digests even when the two compilers print the same version. Set
`--sizes` to a space-separated list of distinct positive fixed extents up to
2048. The defaults are 31, 257 and 1024. The input seed defaults to 137.

## What runs

Each Gyeol source contains one workload with its own main function. The
driver saves that source as `SIZE/LOOP/input.gy` and uses the public check,
build and inspect commands. It also checks the Windows run command for the
first input. Both the ordinary and timed executables must contain the same
main body. The output directory retains the inspection records, extracted
main bytes and executables for independent disassembly.

* `sum` accumulates elements in an ordinary for loop. `builtin` applies
  `array_sum` to the same array. Both start at positive zero. They share a
  single sequential [C control](f64_loops.c) and a single timing group.
* `dot` multiplies corresponding entries from two arrays before adding each
  product to one accumulator. `polynomial` evaluates a cubic in Horner form
  at every element and accumulates the results.
* `recurrence` updates one scalar state using a multiply followed by an add.
  `oscillator` updates velocity and then position, using the new velocity
  immediately. Neither inner loop accesses an array.

Each outer iteration changes one array entry or supplies a new initial
state. Every result contributes its raw binary64 bits to an order-sensitive
64-bit checksum. Python computes the checksum with sequential operations.
The short checks use one, three and five outer iterations with different
seeds. A timed run also checks its full input before sampling and checks the
checksum again on every sample. The checksum can expose divergence but
cannot prove bitwise equivalence for arbitrary inputs. Run the separate
[numerical equivalence tests](../tests/f64_equivalence.py) for edge cases.

## Timing and interpretation

GCC uses `-O2 -fno-fast-math -ffp-contract=off -mno-fma`. A volatile function
pointer keeps the warmup and measured C invocations distinct. Each program
warms up once per process and measures one more invocation. The timed region
includes input initialization, updates, loop control and checksumming.
Compilation, process startup and output are outside that interval. Each
sample covers a whole number of passes, rounding `--elements` up to a
multiple of the extent.

The default `--cycles 0` verifies without timing. Positive cycles interleave
the programs serially, balancing execution position and the preceding
program. With a candidate, each cycle yields ten readings per program in
the sum group and six in each other group. With only a baseline those
counts are six and two. Use a quiet machine for performance conclusions.
The driver defers timing at a sampled system load of 80% or more, or when
available memory is below 1024 MiB, where the OS exposes these readings.
These checks limit interference on a shared host. They cannot establish
isolation or detect every transient spike.

Inspect `report.json` for `complete`, `candidateSupplied`, the selected
inputs, build metadata and the observed load. A failure preserves completed
checks and any raw samples already collected. The `orderTicksHz` rows
contain program names, elapsed ticks and clock frequencies in execution
order. Elapsed times are in milliseconds. Each paired ratio divides the
first named program's time by the second's within the same row. A
`baseline/candidate` value above one means the candidate finished sooner.
Compare medians and quartiles, retain regressions and report the hardware
and concurrent load. These workloads do not reproduce a third-party
renderer or hand-written assembly.
