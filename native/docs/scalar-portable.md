# Portable scalar plans

Use `proof: portable` after all ranges and any local `work` allowance, before `result`.
Every annotated export in this hosted, single-source module must use the same mode.
An unannotated `main` and ordinary helpers can share the module.
Use `examples/scalar_portable.gy` for an example with two precisions.

## Signatures and optional source policy

Every declared input has one range. The decimal suffix of each `rangeN`
and `xN` is a zero-based declaration index. Ranges can be reordered. Gaps,
duplicate declarations, leading zeroes and out-of-signature indices are
rejected. The ordinary source, function frame, memory and work limits apply.

```gy
@spec { range0:0 4 proof:portable nmh:data result:add(mul(x0,x0),11) }
fn squarePlus(n:i64)->i64 { return n*n+11; }
```

The optional `nmh: data` source check works on native and portable word expressions.
It first follows live data edges through return selections, excluding obvious
erasures. It then needs two inputs in the declared box with different results
on one active value path. Conditions select arms without counting as a value.
The compiler evaluates the original choice graph and records the active decisions
in an exact binary trie. It ignores decisions inside unselected arms.
A table with one possible input per arm fails even if each answer adds
a term that becomes zero on that arm. An intentional constant or decision
table may omit this option in a standalone development contract.

For a graph with N live nodes and A axes, the separate search admits at most
`floor(allowance / (2*N + A))` points. The allowance uses the same unit size
and the automatic width N+A or explicit work count. Small boxes keep
their mixed-radix order. On a larger box, the search starts at its
lower corner and raises one coordinate at a time to its upper bound.
If the remaining allowance covers a full set of mixed corners and
their inward neighbors, it tries those next. Each nonconstant input
present in the live graph contributes two endpoint choices. A neighbor
moves one coordinate by one unit into the open interval. The remaining
points use the ordinary sweep. All probes count against the same limit.
This finds witnesses for expressions such as overlapping intervals,
where the two ends must be high while both starts are low. A positive
witness suffices for this guard. Missing or unsupported evidence and
exhaustion of the search allowance still cause refusal. This guard supports total i64 word operations and bit-preserving
input casts. Floating arithmetic is outside its scope.

The witness establishes some data contribution. Another axis can still be
a selector. It cannot prove the absence of arbitrary hardcoding. Arithmetic
proof is still mandatory. Independent portable plan replay checks the arithmetic
and cannot authenticate how the source originally expressed a computation.

## Build and replay

Run these commands from the native distribution on Linux x64.
On Windows use the corresponding .exe tools and program.exe.

```sh
build/gyeol-linux-x64 dev build verify_scalar.gy -o build/gyeol-verify
build/gyeol-linux-x64 dev check examples/scalar_portable.gy
build/gyeol-linux-x64 dev proof examples/scalar_portable.gy -o build/plan.json
build/gyeol-verify --portable build/plan.json
python3 -IBS bootstrap/portable_scalar.py --dev examples/scalar_portable.gy --bundle -o build/run
python3 -IBS bootstrap/portable_scalar.py --dev examples/scalar_portable.gy --image build/run/program
python3 -IBS bootstrap/portable_scalar.py --dev examples/scalar_portable.gy --verify-bundle build/run
build/run/program
```

Omit the first command when the checker is already installed.
Supply the trusted original source as the positional argument to every command.
Select the same `--target linux-x64` or `--target windows-x64` for build and
verification. The default is the host. The driver accepts trusted tool paths
`--compiler` and `--checker`, a checker work allowance `--work N`, and a local
per-file checker limit `--max-bytes N`. Omit `--bundle` to publish only the
checked executable at a new path. Neither verification command runs the
candidate. Both can check the other host's executable without an emulator.

The executable uses the ordinary Gyeol runtime, with no Python, libm, AVX or
hardware FMA dependency for these operations. Out-of-range calls exit with code 2.

## What is checked

The compiler lowers the implementation to a live typed word graph using the
same scalar frontend as a native contract. Both compiler and independent checker
require word congruence with the declared expression and full interval coverage
for checked integer intermediates. Order matters for float operands and both
factors of FMA. The checker reconstructs the expression from the formula, validates
operand classes, SSA order, liveness, shifts and return width, and rejects incomplete
proofs. It treats each software elementary operation as a distinct total primitive.
This proof can fail even for a true identity which requires algebraic rewriting.
No test sample, constant table of answers or matching function name establishes a proof.

The standalone plan verdict in `replay.json` uses scope `portable-plan` and `objectCompared: false`.
It certifies the word program relative to the included claim. A trusted statement
is still necessary. The driver always regenerates the plan from the same input.
The standalone `--emit SOURCE.gy` option checks byte intervals, signature, ranges
and formula, then prints a translation of that verified graph. It does not recompile
the original body to authenticate the provenance of an externally supplied plan.
The generated table stores opcodes and operand indices. Its size depends on the
live source operations, independent of input range size. Reserve the generated
prefix `gyeol_plan_` and runtime names in `portable_math.gy`,
`src/scalar_round.gy` and `src/scalar_fma.gy`. The driver includes these whole
Gyeol units. It needs the checker executable but never reads checker source.
The software FMA uses the compiler's integer model. The standalone checker
keeps a separate digit-based model for native FMA replay. The emitter translates
each elementary wire tag to a named operation and an explicit precision before
calling the software evaluator. Local series identifiers can be reordered.
Use a fresh driver build for changes to any input.

## Final executable verification

A build takes a single snapshot of the input and arithmetic units. In two
empty directories the driver independently runs proof capture, plan replay,
source emission, linking and symbol inspection. Before publication it compares
the sidecars and asks the standalone checker to verify the finished executable
against the fresh reference. The same check applies to executable-only output.
The JSON result uses `scope: portable-image`, `imageCompared: true` and
`referenceCompared: true`. The separate `objectCompared: false` field refers
to relocatable native objects.

`--image FILE` builds the reference from scratch and compares every file byte,
including startup, ordinary helpers, library code, padding and data. A different
toolchain or arithmetic unit can legitimately produce a mismatch. A source
change outside the annotated functions also changes the embedded binding.
`--verify-bundle DIR` additionally requires exactly the executable, `module.gy`,
`plan.json`, `replay.json`, `program.gy`, `symbols.json` and `image.json`.
It compares each with the freshly generated bytes. Bundle files never supply
the trusted claim, executable reference, symbol map or runtime.

The checker parses the linked ELF64 load segments or PE32+ sections, entry
address and PE imports. It validates the machine body spans from the fresh
link map. For each portable wrapper it walks x86-64 instruction boundaries,
checks local branch destinations and direct call ranges, compares the input
bounds and dispatch tags, and checks the arithmetic instructions or calls to
the linked math and FMA units. Helper calls must target the decoded function
entry and stage the expected operation and precision. The reference map
derives elementary operation numbers from named constants in the trusted
software library. RIP-relative references must resolve to the
same immutable VM table. It compares every table operand with the replayed
graph, including flattened FMA operands. A trailer records the plan row,
result index, SHA-256 digests of the plan and source, and the zero used to
initialize the value vector. Even an identity graph with no arithmetic
references its table. `image.json` reports the resulting machine spans,
instruction counts, table references and digests.

### Arithmetic unit comparison

The driver also builds the arithmetic units in isolation. An empty main
replaces the entire user module, with padding to preserve the source byte
positions and line numbers that appear in checked operations. The isolated
image and its function map are included in the regenerated `symbols.json`.
The verifier parses that link separately and matches functions by name.
For each unit it decodes both streams and checks the instructions,
registers, memory forms, immediate operands, branch destinations and
function boundaries. It resolves direct calls through the two function
maps or the common host services and checks workspace references against
each target's writable data mapping. Relocations can therefore change
between links without admitting different operations or call targets.
The result reports `arithmeticCompared` and counts for functions,
instructions, branches and calls. These totals are derived from the linked
units. The isolated image is checked against the same per-image read
limit. Allow for its hex encoding in the symbol-map read limit.

The verifier also interprets selected linked machine paths using its own
integer register file, flags and private address map. It never transfers
control to the supplied bytes. For each IEEE precision it derives signed
zeros, subnormals, normal binade boundaries, cancellation, infinities and
NaNs from the format. It checks decoded FMA results against the independent
exact digit model, and elementary edge paths against the special-value
rules. Each probe has an instruction allowance derived from the number of
arithmetic instructions and the format precision. An exhausted allowance,
unexpected operation or incorrect result rejects the image. The
`arithmetic.semanticProbes` count records concrete checks separately from
the complete instruction comparison. The tests include matching arithmetic
defects in the candidate, trusted rebuild and isolated arithmetic image.

For offline use, with a separately trusted reference build and map, the
underlying checker command uses relative paths.

```sh
build/gyeol-verify --portable fresh/plan.json --source fresh/module.gy --symbols fresh/symbols.json --reference fresh/program --image candidate/program
```

A supplied reference cannot establish its own provenance. Use the driver to
regenerate it and the link map from the trusted source. The wrapper checks and
exact rebuild comparison rely on the compiler, emitter, arithmetic primitives
and runtime. The probes do not establish semantic equivalence for every
possible input or independently certify the full series or host runtime.
A reproducible compiler bug can affect all links and escape the probes. Heap storage
and calls are allowed in the software runtime. Direct object, header, native
build and machine contracts remain separate native profiles. No failed native
check changes to portable mode.

## Arithmetic

All binary32 and binary64 encodings are admitted. Negative log inputs and
sin/cos of infinity yield a negative quiet NaN. Log of either zero yields
negative infinity. NaN inputs are quieted and preserve sign and payload.
Sin preserves signed zero. Exp of negative infinity is +0. Integer FMA
keeps the unrounded product through addition and rounds once, including
subnormals. Ordinary floating operations assume nearest-even, gradual underflow
and masked exceptions.

The software elementary evaluator uses nonnegative base-2^30 fixed-point interval
endpoints. Add and subtract are exact at that scale. Product and division
round the lower endpoint down and upper endpoint up using the discarded part.
The reduction constants are generated using Machin's identity for pi/2 and
twice atanh(1/3) for ln 2. Binary long division tracks the quadrant or the
power of two. A straddling comparison restarts with more precision. Log
normalizes subnormals explicitly and selects a ratio in [0,1/3] to avoid
subtraction of almost equal logarithms.

Taylor terms use the preceding power or factorial recurrence. From degree
four onward the ratio of consecutive term magnitudes is below one half on
each reduced interval. Once the first omitted term is small enough, twice
its upper bound encloses the tail. Separate positive and negative sums
preserve directed error bounds. Both endpoints must round to the same target
encoding, with guard, sticky and ties-to-even handling, before returning.
Otherwise precision doubles and all reduction constants are recomputed.
For tiny arguments the leading correction is below half the relevant gap.
For exp, when 2^e reaches three quarters of the sum of the exponent bias and
fraction width, the magnitude exceeds the overflow and underflow cutoffs since
ln 2 is smaller than 3/4. Other values use interval reduction and rounding.
Allocation and arithmetic capacity are finite. Failure cannot certify a value.

Run `python3 -IBS tests/scalar_portable.py` for native end-to-end and rejection
tests. The optional `tests/portable_mpfr.py` test uses MPFR only as a differential
oracle, rounding both directed endpoints directly to the target format.

## Serialization

Version 1 is a JSON array beginning with version number 1, then one row per export
in source order. Each row is
`[name,types,axes,result,instructions,root,start,end]`.
The first type letter is the result, followed by inputs in declaration order.
Letters i, f and r denote i64, f32 and f64. Axes are flattened inclusive
signed i64 endpoint pairs, with binary32 constrained to unsigned 32-bit patterns.
The last two integers delimit the original declaration including its annotation
as a half-open UTF-8 byte interval. Each instruction is
`[opcode,left,right,immediate]` with one-based backward references and zero
for missing operands. Literals use tag 0 and arguments use tag 1 with a
zero-based input index. Arithmetic uses the scalar reference tags 64 through
94 excluding integer division and remainder. Tag 95 holds an ordered FMA pair.
An FMA consumes its addend on the left and the pair on the right. Shifts store
a count in 0 through 63 as an immediate. The root selects the result word.
