# Checked IR and x86-64 lowering

The source parser and the GIR1 reader produce typed [IR instructions](../src/ir.gy).
Each instruction carries an operation, two operand IDs, an immediate or
binding and an input type. The associated records hold its result value,
half-open source interval, block, uses, lifetime and assigned location.
Wire numbers stay stable. Internal operations represent effects, local
bindings and SIMD values. A comparison produces a boolean in Gyeol and
an integer in GIR1. Conversions retain their source and result types.

[The selector](../src/loop_scalar.gy) accepts the same typed arithmetic
from a streaming expression, a scheduled region, a scalar contract or a
GIR1 block. Blocks with explicit IDs keep their dominance checks.
[The scan](../src/allocator.gy) consumes birth-ordered intervals with
target-specific register masks. Ordinary values may spill. A strict
kernel must find a legal placement or reject the contract. Destructive
two-address instructions and the ABI's live inputs constrain the choice.

[Final-byte decoding](../src/contracts.gy) starts from the bounded symbol.
It checks instruction lengths and branch destinations before any consumer
uses the decoded operands. The arithmetic evaluator and its source formula
are independent of optimized IR. See [the scope of each check](preview20.md).

[Control flow](../src/ir_flow.gy) records structured branches and
natural loops. Each block has an instruction interval, two successors,
enclosing loop and depth. A loop that is scheduled must have a checked
header, a straight-line body, a latch with a backedge to that header,
and an exit. Unknown control transfers, memory updates, unsupported
calls, possible traps and early exits prevent whole-body scheduling.
An unsupported expression can still have safe optimizations in its
subexpressions. The remaining control flow uses the same selector as instructions arrive.
This is a bounded regional representation. It makes no whole-program
SSA, alias analysis or optimal register allocation claim.

## Data flow and safety

* [Inlining](../src/inline.gy) accepts a checked scalar return tree of
  at most 25 instructions. The arguments can be expressions. Evaluate
  every one exactly once, including unused arguments, before expanding
  the callee. IR operand IDs bind to saved values. Effects, mutable
  state, calls and unproved divisors exclude a tree. Cycle guards stay
  on the ordinary ABI path. [Regional inlining](../src/inline.gy)
  substitutes scalar arguments by value ID after all pure leaves have
  summaries. This handles forward calls and repeated reads. Each
  rewritten region has fresh use counts and last-use positions before
  hoisting and allocation. If the expansion exceeds 512 instructions,
  discard the complete scratch copy and use normal lowering. Outside a
  schedule, constants and saved arguments can become register operands
  without an additional stack round trip.
* [Constant propagation](../src/ir_fold.gy) covers typed, immutable
  integer values and pure arithmetic. The [division emitter](../src/division.gy)
  computes a reciprocal by long division for a proved nonzero divisor.
  For d positive and not a power of two, choose p so the rounded-up
  reciprocal has excess at most 2^(p-63). With |x| at most 2^63 the
  quotient error is at most 1/d. The signed high product, arithmetic shift
  and correction for a negative dividend implement truncation toward zero.
  Powers of two, both signs of one and INT64_MIN are handled separately.
  Remainder is x minus the truncated quotient times d. Dynamic and zero
  divisors retain ordinary checked division, including R001.
* [Text accumulation](../src/accumulator.gy) proves exclusive use of an
  outer string along all observed paths in a for loop. Every use must
  feed an intrinsic concatenation stored into that same slot. A single
  extra observer disables the rewrite. Branches and unrelated scalar work
  can remain. Copy the original immutable prefix only on the first actual
  append. No append means no new text result. A builder can reduce
  allocation volume. Its geometric capacity can also exhaust the arena.
* [Loop selection](../src/loop_ir.gy) works on checked def-use records.
  Scalar loads of invariant bindings, pure arithmetic and verified vector
  loads can move to a guarded preheader. A zero-trip loop leaves every
  original i64 untouched, including the high bits of unpacked vector lanes.
  A selected kernel must preserve non-accumulator inputs. No arbitrary
  assembly, unverified register, memory operand or call enters a leaf.
* [Allocation](../src/allocator.gy) ranks loop-carried locals by use and
  preserves suitable existing homes. Cold homes yield to late hot locals.
  Intermediate values use a linear scan with a bounded spill area.
  [Scalar emission](../src/loop_scalar.gy) encodes selected register pairs
  and immediate widths directly. [Vector lowering](../src/loop_vector.gy)
  gives distinct live-through bindings distinct volatile XMM registers
  in first-use order. Overlapping vector intervals beyond six registers
  keep the ordinary path. SIMD wrappers and argument conversion still
  cost time when a call cannot stay inside a scheduled loop.

## Inspection and bounds

Use inspect FILE --symbols and read machine.ir. Counts are per function.
Instructions and blocks describe the checked representation. scheduledLoops
counts emitted schedules. unscheduledLoops counts analyzed loops left
outside that path. spillSlots sums the per-loop high-water marks of
temporary spill words. It excludes ordinary frame homes and fixed ABI
saves. inlinedCalls counts scalar expansions and resident kernel sites.
constantDivisions counts direct reciprocal or special-case substitutions
on instrumented paths. These are static counts, never dynamic event rates.
Flags are a bit mask.

| Bit value | Meaning |
|---|---|
| 1 | A per-function IR limit stopped analysis |
| 2 | A loop uses the proved text builder |
| 4 | A loop has resident vector values |
| 8 | Invariant arithmetic was hoisted |

The ordinary function workspace has 4,095 usable instruction IDs and 511 block
IDs. A schedule has at most 512 body nodes. 8,191 rows are shared by
loop schedules, including headers. The site table has 8,192 slots and
16 probes. An unresolved collision cannot select another site's plan.
On overflow, omit the affected optimization. A failed speculative
expansion that exceeds the code budget is rebuilt from the checked path.

## Reproduce

Run from native after bootstrapping. Use python on Windows.

~~~sh
python3 -I -B -S tests/ir.py
python3 -I -B -S tests/loops.py
python3 -I -B -S bench/backend.py --repeat 21
~~~

Pass --stable with a local f420e85 compiler path to include the old
implementation. Compiler variants are built offline in private temporary
directories by changing individual policy functions. Compare noLoop with
noLoopDiv to isolate the divisor substitution. Compare new with the named
single-pass controls elsewhere. Process time includes program startup.
Compilation and measured computation are separate. A timed executable runs
one silent warmup, then one measured invocation. Each round shuffles all
variants with a fixed seed. Every observed output is checked. Recompiling
an ordinary executable must reproduce its bytes. The JSON records raw
clocks, paths through the IR, generated body or loop bytes, quartiles and
the compiler hashes. The cases do not establish a general performance ratio.
