# Preview 15

## Writing less source

~~~rust
fn square(x:i64) = x*x

fn main(n:i64) {
    var total = 0
    for i in 0..n {
        total += square(i)
    }
    total
}
~~~

Use a type once per parameter or field group, as in `fn add(a,b:i64) = a+b`
or `struct Pair{a,b:i64}`.
Keep an explicit result on machine kernels and on at least one function
in each recursive cycle. S333 identifies an unresolved result dependency.
The compiler resolves forward references with an iterative walk. The same
checker and code generator handle explicit and omitted types.

The last expression in the outer function block returns its value. Use
explicit returns inside control flow. A newline after a complete statement
or the end of its block can replace a semicolon. Continuing operators bind
across newlines. Use a semicolon between statements on one line. The
semicolon inside `[value; count]` and module header separators remain required.

A mutable array owns its snapshot, even when initialized from a constant.
For `xs[f()] = g()`, evaluate f and g once in that order and then check the
index before storing. This matches array_replace. For `xs[f()] += g()`,
the check and read precede g. Negative indices and indices at or above the
length raise R007. Arrays returned by recursive calls keep value semantics.

## Diagnostics

~~~sh
./build/gyeol-linux-x64 check examples/compact.gy --json --fix-suggestions
~~~

The ordinary check command reports the first error. The extra option
reports up to 16 diagnostics in compiler traversal order. The checker may
resume after an independent semicolon-terminated outer statement. Nested
or dependent failures skip the rest of that body. Entry-point validation
may precede earlier lines. Recovery needs
balanced, lexically valid function boundaries and usable signatures.
A failed report sets `complete:false`. It never writes source or executable files.

S303 and S306 now return objects in the suggestions array. S329 does the
same for unknown named fields of a known struct. Only fields of that
struct participate. A missing field on another kind of value has no candidates. Consumers of the
old string array must read each object's `name` property. Single edits cover
insertion, deletion, replacement and adjacent transposition. The ordering
prefers a compatible result in a known type context, then unknown, then
incompatible. Ties use ASCII order. Suggestions are advisory. Type fit
means the result type alone. It cannot validate a call's arguments or
choose the intended operation. A null fit represents unknown information.
A failed inferred body defers its diagnostic until the compiler has
resolved independent return types. A missing or cyclic dependency never
contributes a guessed result. Recovery revisits previously unchecked bodies,
including explicit signatures declared before the first inference error.

Before specializing an unqualified intrinsic, the compiler rules out
both visible user functions and nominal constructors. In particular a
struct named str_concat cannot turn a type error into a builder append.
A constructor used where a procedure is required now gives S317.

~~~json
{"symbol":"ree","expected":"i64","suggestions":[{"name":"red","distance":1,"compatible":true},{"name":"ref","distance":1,"compatible":true}],"ambiguous":true,"auto_fix":false}
~~~

All spans use zero-based, half-open physical UTF-8 bytes in the indicated
source. File indices and argument numbers start at one. Preserve the BOM.

## Bigger programs and text

* Declare one module per file with `module prices;` and use `import prices;`
  before a call like `prices.net(n)`. Pass all source paths to build-many.
  Stable IDs and UTF-8 intents are compile-time metadata.
* A struct has up to 16 named scalar fields. Payload offsets are multiples
  of eight. `x,y:i64 @offset(16)` places x at payload byte 16 and y at 24.
  The compiler checks every field for overlap and overflow. The record
  header is one other word. Padding is zero. Constructors use declaration
  order and assignment copies the complete record. Struct names are global.
* Result holds an i64 success or str error. Both defaults in value_or and
  error_or are evaluated normally. It is a specialized tagged value.
* UTF-8 slicing separates 256 small cursors (4 KiB, at most 64 probes)
  from eight random-access index pages (4 MiB total, lazy checkpoints
  every eight scalars). A move of up to 16 scalars in either direction
  uses a resident cursor without touching a page. A ninth interleaved
  stream no longer evicts another stream's sequential position. Long
  jumps or cursor replacement can still require rescanning. Direct length
  queries avoid copying a slice and still validate both endpoints. Other
  slices can consume arena space. The arena and single text limits stay at
  32 MiB and 1 MiB. A timed warmup invalidates every cursor.
* The five examples importing lines.gy use the indexed runtime. Exactly 20
  of the 40 timed/ordinary ELF/PE reference images change. Both manifests
  are checked, including the original preview 14 build at 24849fc.

## Reproduction

Run from the native directory. Supply the previous standalone compiler
and, for the optional token count, a local o200k_base vocabulary. The
scripts have no network operations. The vocabulary digest is pinned in
bench/tokens.py. Without a vocabulary, the source pairs are still tested.

~~~sh
python3 -I -B -S tests/targets.py --previous "$PREVIOUS"
python3 -I -B -S tests/targets.py
python3 -I -B -S tests/assist.py
python3 -I -B -S tests/compact.py
python3 -I -B -S tests/textindex.py
python3 -I -B -S bench/tokens.py --vocab "$VOCAB"
python3 -I -B -S bench/replay.py --peer "$PEER" --vocab "$VOCAB"
python3 -I -B -S bench/text.py --previous "$PREVIOUS" --repeat 21
~~~

The ten fixed tasks in bench/compact.json use identical inputs and oracles
in all three source styles. On the ASCII-only o200k_base measurement the
explicit forms use 646 source tokens, inferred block forms 527 and short
forms 502. The reductions are 18.42% and 22.29% in aggregate. Each case
contributes its actual size. The result varies by task. The short forms use
grouped parameters and fields, one-expression bodies and compound indexed
writes where available. The harness checks all 30 builds and 87 outputs.
These counts exclude planning, prompts, failed attempts, diagnostics and
reasoning. A controlled model productivity study would have to account
for those separately.

One initial short variant grouped struct fields. The earlier preview 15
compiler rejected the comma with S201. Set PEER to a native compiler built
from d94f2d6 to reproduce the failure and the explicit-field retry. The new
compiler accepts the original program. The replay records compilation,
output checks, source and diagnostic tokens and time for those fixed
submissions. Tests are public. Both model token usage and model elapsed
time are unknown. The harness never invokes a model.

The text benchmark runs a fixed-seed shuffled deck. Build time includes a
fresh compiler process writing an ordinary executable. Process time includes
launch, argument conversion, output and collection. Internal compute time
uses the timed binary's second invocation after an untimed warmup. Argument
decoding happens before both invocations. stdin_text keeps its decoded
record over warmup. The scalar control sums Unicode scalar values, while
the two slice forms sum byte lengths. Only compare matching rows. Report
inclusive Q1, median and Q3 independently for all three clocks.
