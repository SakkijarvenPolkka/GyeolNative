# Preview 16

An experimental standalone compiler for x86-64 Windows and Linux.
The core is written in Gyeol and the first assembly step still uses Python.
Rebuilding a core with fixed host objects does not demonstrate a fully
self-hosted platform. The examples below are ordinary native programs.

~~~sh
./build/gyeol-linux-x64 build examples/status_counts.gy -o build/count
printf '2026-12-20,GET,500,100\n' | ./build/count
./build/gyeol-linux-x64 inspect examples/shifts.gy --symbols
python3 -I -B -S tests/run.py
~~~

## Representation and owners

Use named scalar fields, fixed arrays of records and checked local owners.
For example, no packed integer encoding is needed for a collection of points.

~~~rust
struct Point{x,y:i64}
fn main(){
    vec points:Point
    points+=Point(3,4)
    let saved=points[0]
    points[0].x+=2
    let a=[saved,points[0]]
    a[0].x*a[1].x+a[0].y*a[1].y
}
~~~

A fixed [Point;N] stores the length followed by N inline records,
including their headers and padding. They must fit 2,048 payload words.
Assignments, arguments, returned records and reads from owners preserve
value snapshots. Field updates require a mutable local or a valid owner
entry. Compound updates check before the right-hand side. Vector fields
are checked again after code that could shrink their owner.

A local vec holds scalar, record, Result or fixed array values. A map
supports i64 and exact UTF-8 str keys with the same value types as vec.
Map keys are copied on first insertion. Lookups use linear probing with
byte comparison on collision and a 75% maximum load. The maximum counts
are 1,048,576 vector elements and 196,608 map keys. Growth starts at eight
and doubles subject to checked storage. The separate 32 MiB collection
region can fill first, including after reallocation or repeated aggregate
overwrites. See [word_count.gy](../examples/word_count.gy),
[frequencies.gy](../examples/frequencies.gy) and [the full spec](language.json).
No escaping owner aliases, map deletion, nested record fields or generic
Result parameters are supported.

## Temporary text

The 32 MiB text arena and 1 MiB text limit remain in force. Each loop
records which writes can outlive an iteration. Fallthrough, break and
continue rewind a region only when no value in it can escape. While tests
have their own lifetime, including the last false evaluation. A function
returning an integer or another text-free value can release its private
temporary text when region tracking is active. A return carrying text
keeps the storage. The runtime drops stale UTF-8 indices before address
reuse. Text and owner storage have separate lifetime proofs.
See machine.lifetimes in inspect. A write to an outer string, text-bearing
record, Result, builder or text-valued collection can retain the region.
Exhaustion still reports R014. There is no manual release API.
See [counterexamples](../tests/lifetimes.py) and
[the streaming harness](../bench/streaming.py).

## Native code

Ordinary signed i64 expressions support &, ^, |, ~, <<, >> and >>>.
Shift counts use their low six bits. Right shift preserves sign for >>
and shifts in zero for >>>. Use parentheses to clarify precedence.
The SSE2 forms shr_words, sar_words, shl_words, their three assembly
mnemonics and their verified register-only byte equivalents take an
unsigned byte immediate. Logical shift by 16 or more zeros each lane.

The compiler decodes the actual leaf after emission. Only final RET,
approved register operations and checked immediate forms are permitted.
The normal caller and wrapper have separate costs. For the leaf, RET
counts toward bytes and instruction count. It does not count as a
branch or explicit stack allocation. A positive limit is an upper bound
and an allow flag grants permission without requiring an operation.
machine.proof reports the observed usage and a bit mask of the fields
named in the contract in [spec order](language.json). Invalid encodings
fail closed. The tests include a deliberately inconsistent private encoder
and exercise each effect limit with synthetic nonzero values.

## Compiler internals

[src/arena.gy](../src/arena.gy) names state cells, region sizes and
platform constants. The offline assembler checks overlap, row limits,
reserved ranges and ABI displacements before bootstrapping. The seed
supports enough immutable records to use typed compiler tables. Both
native generations must match. Signed literal constants may be declared
at top level. See [layout checks](../tests/state_layout.py).
Existing indexed table storage is still in use. This is an incremental
migration and does not turn every internal table access into a type-safe
operation.

## Additional source forms

* A quoted character such as '결' denotes a single Unicode scalar as i64.
  Top-level const accepts one character or integer. Strings compare by
  unsigned counted UTF-8 bytes, including embedded zero bytes. Canonically
  equivalent spellings remain distinct. The JSON library now uses named
  punctuation through character literals.
* Use else if chains, subject to the ordinary nesting budget. A new line
  starting with an array after an integer binding can be a return value.
  A valid subscript still binds across newlines. For a negative final value
  following a binding use return or a semicolon. S338 flags the ambiguous
  ending. S339 points from let mut to var. S308 describes both results
  and inputs accepted by main.
* [A checked tail call](../examples/tail_sum.gy) uses @tailrec and an
  explicit scalar signature. This is an opt-in language change for
  direct self calls with i64 and bool arguments and result. Nested
  arithmetic, non-tail calls or an absent base return fail with S340.
  One frame is reused. Argument values are evaluated left to right,
  independently saved, then rebound together. Recursive roots with
  aggregates, mutual recursion and unannotated calls retain their
  existing behavior. The annotation cannot prove termination.
* See [the bounded IR and register allocator](backend.md) for where
  machine lowering changed and what remains outside that path.

## Binary64

~~~rust
import real;
fn length(x,y:f64) = sqrt_f64(x*x + y*y)
fn main() { print(real.text(length(3.0,4.0))) }
~~~

Supply stdlib/real.gy as the second build-many input. The example prints
5.0. Integers and f64 require explicit conversions. Use to_f64(n),
trunc_i64(x), f64_bits(x) and f64_from_bits(n). Integer conversion
truncates towards zero, clamps overflow and maps NaN to zero. Division
by floating zero follows IEEE 754. NaNs are unordered and unequal.
Negative zero preserves its sign. Arithmetic NaN payloads may vary.

The [decimal reader](../src/decimal.gy) rounds once, nearest with
even ties, including subnormals. S110 rejects overflow and malformed
decimals. Negative literals flip the sign bit. [Arithmetic](../src/floating.gy)
uses scalar SSE2. An ordinary argument, result, local, record field or
collection value occupies one word. Integer arithmetic rewrites never
reassociate floating-point expressions. Direct print of f64 gives S341.
[real.text](../stdlib/real.gy) uses exact rounding intervals to format
finite values with up to 17 significant digits. Special outputs are
inf, -inf and nan. They are display strings, outside the literal grammar.
See [tests/floats.py](../tests/floats.py) for independent decimal, IEEE
and rendering tests.
