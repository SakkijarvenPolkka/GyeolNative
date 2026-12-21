# Preview 23 · Compiler source and seed migration

## Read the code

The [short spellings](../src/spelling.gy) used by Gyeol, the host assembler
and GIR have exact ASCII keys. For example, the spec reader compares
`KEY_spec` with four source bytes. [Layout tests](../tests/state_layout.py)
encode every name independently and compare it with the declared bytes.
Longer identifiers retain their source spans. The [shared reader](../src/source.gy)
also accumulates digits with overflow checks. Each input format defines
its own sign, base and length rules.

The compiler uses `_ = expr` where a temporary only carried a discarded
result. With no local or constant named `_`, the compiler evaluates the
expression once and keeps every effect and trap. An explicit declaration
of `_` still has ordinary binding semantics. [Execution tests](../tests/compact.py)
cover printing, writes, division by zero, invalid indexes and shadowing.

~~~gy
fn mark(data:[]mut u8)->i64 {
    data[0] = 0x2a;
    return 1;
}

fn main()->i64 {
    let b = bytes(1);
    _ = mark(b);
    return b[0];
}
~~~

This program prints `42`. For integers the `0x` and `0X` forms have the
same signed 64-bit limits as decimal. A negative literal may include
the full magnitude of the minimum signed value. [Scalar tests](../tests/scalar_contract.py)
also check hexadecimal constants in `@spec`, bounds and machine limits.
The existing limits on individual fields and verification work still apply.

## C export names

The [identifier check](../src/contracts.gy) compares complete spellings
with the C and C++ names in [the shared text](../host/program.gya).
The old numeric filter rejected `pixel_uaiiwv` because it had the same
lookup value as `auto`. [Export tests](../tests/exports.py) exercise
both cases and check the accepted names in the ELF, header and proof.
The generated `gyeol_` prefix, leading underscores and double underscores
remain reserved.

## Name lookup and capacity

Functions and constants use one index with exact spelling checks.
A function entry names a signature. A constant entry names the token
that carries its value. The following token holds its type. This
removes the 1,024-constant table and its linear lookup. The token limit
bounds the index because each definition consumes at least five tokens.
The tests cross the 262,144-token boundary with 52,429 constants and
check duplicate names, conflicting definitions and a late reference.
The compiler still reserves a fixed virtual workspace. A declaration
count alone cannot predict memory use.

## Reproduce

Read the [seed transition](selfhost.md#release-transition-policy) when
starting from Preview 22. Run these optional checks from `native` after
building a compiler. The [full suite](../tests/run.py) includes them.

~~~sh
python3 -I -B -S tests/state_layout.py
python3 -I -B -S tests/compact.py
python3 -I -B -S tests/scalar_contract.py
python3 -I -B -S tests/selfhost.py
~~~

## Measure the ordinary path

Use the source distribution, a native compiler in `build/` and a C
compiler. On Windows pass `--zig PATH` for the optional C controls.

~~~sh
python3 -I -B -S bench/memory.py --previous /path/to/previous --out build/memory.json
python3 -I -B -S bench/placement.py --baseline /path/to/p19 --previous /path/to/p20 --out build/placement.json
~~~

The [memory comparison](../bench/memory.py) warms each program, times a
second invocation, rotates execution order and checks every result against
a separate calculation. It includes zeroing, input preparation and ten
traversals of one million bytes by default. C uses three builds, including
a scalar control with automatic vectorization disabled. The compiler can
still optimize C initialization. Times are host-specific. The placement
comparison generates fresh expressions from a recorded seed. It cannot
reconstruct the original reviewer's unpublished sample.

## Load an external PNG

The optional [C client](../tests/check_png.c) takes an RGBA8 PNG. It runs
the exported function on rows read by libpng and compares every pixel with
Cairo's own PNG loader. The test requires partial alpha and pixels changed
by multiplication. It records the time for one batch of rows, excluding
both decoders. The fixed [PNG Suite input](https://github.com/golang/go/blob/go1.23.0/src/image/png/testdata/pngsuite/basn6a08.png)
is downloaded only by [Linux CI](https://github.com/SakkijarvenPolkka/GyeolNative/blob/native-next/.github/workflows/native-linux.yml)
and checked against its SHA-256. The packages contain no external image.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" object examples/premultiply_rgba8.gy -o build/rgba8.o
"$cc" header examples/premultiply_rgba8.gy -o build/rgba8.h
gcc -O2 -Ibuild tests/check_png.c build/rgba8.o $(pkg-config --cflags --libs cairo libpng) -o build/png_check
./build/png_check /path/to/basn6a08.png
~~~

## Scope and history

The [native rebuild](selfhost.md) starts with a trusted previous Gyeol
executable. The [verification report](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.23-dev/verification.json)
has build hashes, compiler checks, measurements, controls and omissions.
A byte kernel still has one in-place view. Calls, arbitrary loops and
memory effects remain outside scalar arithmetic proofs. Windows uses a
test adapter to execute the System V symbols. Native COFF export is open.

[Preview 22](https://github.com/SakkijarvenPolkka/GyeolNative/blob/5996309d92735c4208d71fda03edc61a6dc48b80/native/docs/changes.md)
covers byte indexing, storage reuse and register placement. The older
[module](https://github.com/SakkijarvenPolkka/GyeolNative/blob/cde9e720c6e29e0e327a840db531d10f0887be00/native/docs/preview19.md),
[backend](https://github.com/SakkijarvenPolkka/GyeolNative/blob/cde9e720c6e29e0e327a840db531d10f0887be00/native/docs/preview20.md) and [seed](https://github.com/SakkijarvenPolkka/GyeolNative/blob/cde9e720c6e29e0e327a840db531d10f0887be00/native/docs/preview21.md)
notes live with their historical versions. Target hashes used by regression
tests live in the test directory and stay outside the runtime packages.
