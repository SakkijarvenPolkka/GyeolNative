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

The 32 MiB text arena and 1 MiB text limit remain in force. For streams,
file reads and collections the checker records which writes can outlive
a loop body. It can rewind temporary allocations at normal exit, break
and continue when the corresponding region has no such write. Text
and owner storage have independent lifetime checks. A function returning
text bypasses the loop rewind. The runtime invalidates UTF-8 state before
reuse. inspect exposes counts in machine.lifetimes. A write to an outer
string, text-bearing record, Result, builder or text-valued collection
can keep the region live. Inputs read in a loop condition can also remain
live. Exhaustion still reports R014. There is no manual release API.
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
