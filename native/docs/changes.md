# Preview 28 · A compiler that calls checked code

The [translator](../examples/frontend.gy) reads a small integer language
and emits GIR1. [The sample program](../examples/brightness.txt) builds a
byte ramp, adjusts its brightness and sums the result. The operation
`adjust` lives in [brightness.gy](../examples/brightness.gy). The caller
names the function and the Gyeol compiler verifies its contract before
linking it into the executable.

## Try the complete path

Run from `native/` with a matching build. Use fresh output names.
The last command prints `32640` for zero adjustment. With an adjustment
of `1` the sum is `32895`. The last byte saturates at 255.

~~~sh
./build/gyeol-linux-x64 build examples/frontend.gy -o build/translate
./build/translate examples/brightness.txt build/ramp.gir
./build/gyeol-linux-x64 build-many -o build/ramp build/ramp.gir examples/brightness.gy
./build/ramp 0
~~~

~~~powershell
.\build\gyeol.exe build examples\frontend.gy -o build\translate.exe
.\build\translate.exe examples/brightness.txt build/ramp.gir
.\build\gyeol.exe build-many -o build\ramp.exe build\ramp.gir examples\brightness.gy
.\build\ramp.exe 0
~~~

For a counterexample, work on a copy of `brightness.gy`. Replace
`value+delta` with `value-delta` while keeping the contract intact.
The build fails with S324. To test a resource failure, restore the sum
and change `max_instructions` from 10 to 8. The current body needs nine
instructions. To see an input error, run the original program with
`128`. R008 refers to the `adjust` call in the original input.

## What is checked

* The reference covers all 256 possible bytes and all signed adjustments
  from −128 through 127. The independent decoder checks the emitted
  symbol, including the signed comparisons and conditional moves for
  `min` and `max`. Each instruction counts toward the budget. Range
  endpoints and scalar formula literals now accept signed i64 values.
  [Clamp offset](../examples/clamp_offset.gy) crosses 2³².
* The arithmetic domain of a scalar contract still has at most 65,536
  tuples. Excess work, unknown instructions and invalid reference
  arithmetic fail closed. A symbol proof excludes the caller, translator,
  compiler and runtime. [Contract details](kernel-abi.md) explain the
  evidence and the obligations of an external caller.
* [The BMP filter](../examples/bmp.gy) sends 32-bit BGRX data through
  a checked `u8x4` kernel after validating the image. Its lane formulas
  cover all 24 color bits and preserve the fourth byte. The 24-bit
  path processes each unpadded row separately. [Image tests](../tests/binary.py)
  compare the complete file, including metadata, padding and trailing data.

## Language and tool behavior

Helpers can borrow `vec[T]`, `map[K,T]` and `builder` parameters.
A `mut` parameter needs exclusive access during the call. The
[borrowing rules](memory.md#borrowing-collections-and-builders) prevent
a callee from returning or storing an owner. The translator splits scanning,
declaration collection, block layout, expression parsing and emission
across functions. `bytes_text(view)` validates and snapshots a token
without rebuilding it one scalar at a time.

`eprint(value)` writes one line to standard error. `exit(status)`
terminates with a code from 0 through 255. Other codes raise R026.
The translator and BMP filter use status 2 for invalid usage, malformed
input and destination collisions. Expected errors no longer add assertion
diagnostics. A rejected binary stream leaves stdout empty.

## The example language

Write `fn main(...)` and optional helper functions in any order. All
arguments and results are signed words. Recursion and mutual recursion
are supported. `let` declares a binding and `var` permits later assignment.
Use nested `while` loops, returning guards of the form
`if condition { return value; }` and a final return. Comparisons yield
zero or one. Expressions support calls, parentheses, signed decimal
integers, unary minus, `+`, `-`, `*`, `/`, `%`, `<` and `>`.
Use ASCII identifiers. Line comments start with `//`.

Declare a zero-initialized buffer with `let a=bytes(n);`. Read or write
`a[i]`. Stores keep the low eight bits, following the explicit GIR1
conversion. Direct Gyeol byte-view stores instead check 0 through 255.
The translator releases buffers at scope exit and before returning.
`use adjust(value,delta);` declares an imported word operation. The
link step resolves it against a contracted Gyeol definition. A malformed
translation can fail in the frontend or in the independent GIR verifier.

## Scale and remaining limits

* [The execution tests](../tests/frontend.py) translate 30,000 chained
  bindings and 640 guards in 30,643 lines without comment padding. The
  4,342,304-byte input produces 5,139,596 bytes of GIR. Another input
  has 40 MiB of leading comment data and 1,026 functions. It tests large
  offsets. Text and packed GIR must produce identical executables.
* [GIR1](target-v1.md) grows block, instruction, argument and value tables
  from the input. Internal calls and block transfers can carry more than
  four values. The [GIR tests](../tests/gir.py) exercise 1,025 arguments,
  large frames and stale allocation handles.
* Dynamic text storage uses OS mappings. A string has 32-bit byte and
  scalar lengths. Read-only literals and tables share paged image storage.
  Source files, line positions, executable offsets, ordinary Gyeol frame
  storage and the OS still have [specific limits](selfhost.md#source-and-image-storage).

These checks measure correctness and scale. Model reasoning tokens and
success rates on matched tasks remain unmeasured.

[Preview 27 notes](https://github.com/SakkijarvenPolkka/GyeolNative/blob/v0.2.0-preview.27-dev/native/docs/changes.md)
