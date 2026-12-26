# Checking binary64 calculations and picture rendering

Run these commands from `native` with a hosted compiler in `build/`. The
accuracy tests need only Python's standard library. The picture comparison
also needs GCC for the host. Use `--cc PATH` if GCC is outside PATH.

~~~sh
python -I -B -S tests/floats.py
python -I -B -S tests/f64_equivalence.py
python -I -B -S bench/f64_picture.py --cycles 0
python -I -B -S bench/f64_picture.py --cycles 3 --out build/pictures.json
~~~

Use `--compiler PATH` with the last three commands to select a candidate.
Add `--previous PATH` to a picture run to include a second Gyeol compiler.
Choose a new output name for each run.

## Correctness

[The basic tests](../tests/floats.py) cover literals, individual operations
and text conversion. [The equivalence tests](../tests/f64_equivalence.py)
feed raw bits through standard input to executables built from one file
and from two files. On Windows they also exercise `gyeol run`. Each path
must match the same expectations for expressions,
branches, function calls, array searches and loop results computed in Python.
The suite counts the execution paths separately and reports the number
of observations per path. Each non-NaN floating result must match exactly,
including the sign of zero. Arithmetic
NaNs can have any payload. Bit conversions and untouched array entries
must preserve every bit. The loop lengths include zero, odd tails and
values on both sides of powers of two through 256.

[The driver](f64_picture.py) compares the full output of [Gyeol](f64_picture.gy)
and [C](f64_picture.c) with a Python renderer before timing. It checks four
small edge cases plus the requested size for each scene. The default is
640 by 360. Set `--width` and `--height` between 1 and 4096. Python renders
every pixel, which can take time on large images.

* `--scene mandelbrot` stores the escape iteration count at each pixel center.
  The limit defaults to 160. Choose `--limit` from 1 to 255 so each count
  fits in a byte without rescaling.
* `--scene sphere` computes a light intensity from a surface normal using
  square root and truncation. The iteration limit has no effect on this scene.

## Timing

GCC uses `-O2 -ffp-contract=off` to retain the rounding after multiplication.
Gyeol uses `build-many --timed`. A timed program cannot use `write_bytes`,
so the driver links the same renderer to a second entry point. Both
languages perform one untimed warmup per process and then measure buffer
allocation, painting and a 32-bit FNV-1a pass over the pixels. Every timed
fingerprint must match the raw reference frame. Compilation, process startup
and image output are outside the measured interval.

Runs are serial. Each cycle tries all orders of the programs, giving two
samples per program for C and one Gyeol compiler, or six with a second
compiler. The report includes source and binary hashes, ordered raw clock
readings, per-program medians and quartiles. Each paired ratio divides the
current compiler's elapsed time by the other program's time in the same
round. A ratio above one means the current program took longer.

System CPU utilization covers the sample window when available. Repeat
measurements with unrelated workloads stopped before drawing conclusions.
Results describe these inputs and include the fingerprint cost.
