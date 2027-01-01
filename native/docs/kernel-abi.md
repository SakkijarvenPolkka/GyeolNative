# Freestanding x86-64 contracts

The Windows and Linux x64 compilers both write System V AMD64 ELF64
and Microsoft x64 COFF objects. Both objects contain the same verified
leaf instructions. Gyeol also generates a matching C/C++ header and
JSON proof. Producing these files requires no external compiler.

## Choose the caller ABI

| Caller | Option on any host | Object | Public entry |
| --- | --- | --- | --- |
| System V AMD64 | omit the option or use `--target linux-x64` | ELF64 `.o` | Verified leaf |
| Microsoft x64 | `--target windows-x64` | COFF `.obj` | Windows adapter calling that leaf |

Use the same option for `check --export`, `object`, `header` and `proof`.
The output filename has no effect on the ABI. Keep each object with
its own header and proof from the same source and compiler. On Preview 35,
a linker can resolve a mismatched pair and pass arguments in the wrong
registers. The new [link names](#match-a-header-to-an-object) detect
that mismatch for calls through generated headers. Check `format` and
`abi` in the JSON report before linking.

An ordinary `build` defaults to an executable for the host.
[Flat images and EFI](systems.md) use separate entry conventions.
The three flat targets and `uefi-x64` have no `object` or `header`
output. Of these targets, only `bare-x64` offers a separate
[standalone scalar report](bare-scalar.md). Its `proof` command covers
the shared checked arithmetic symbol and makes no claim about an image.
[Importing a library](foreign.md) uses a separate foreign function interface.

## Export a System V object

Run these commands from `native` in a Linux platform archive. The same
arguments work with `.\build\gyeol.exe` on Windows. Use fresh names.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" dev check --export examples/affine.gy --json --target linux-x64
"$cc" dev object examples/affine.gy -o build/affine-sysv.o --target linux-x64
"$cc" dev header examples/affine.gy -o build/affine-sysv.h --target linux-x64
"$cc" dev proof examples/affine.gy -o build/affine-sysv.json --target linux-x64
~~~

The report identifies `ELF64` and `sysv-amd64`. Omitting `--target`
from all four commands produces the same artifacts on either host.
`exports[0].offset` points to the first byte of `affine` in the object.
For a module without `main`, [inspect the matching object](editing.md#inspect-an-object-or-a-program)
to compare its byte intervals with the proof.

## Match a header to an object

When upgrading from Preview 35, regenerate the header, object and proof
from the same checked source and target. Recompile each C or C++ caller
against the new header before relinking. The source call
`affine(12, 3, 5)` still returns `41`. Linking that caller to a different
two-argument `affine` now leaves an unresolved external symbol. Inspect
`exports[].linkSymbol` in each proof to identify the missing entry.

* `symbol` is the source name. `linkSymbol` is the only external spelling
  of that entry. GCC and Clang bind the declaration with an assembly
  label. Native MSVC uses a `static inline` function that forwards to
  the versioned entry. For exports with input ranges, `GYEOL_DEBUG`
  selects an inline function that checks the arguments before calling
  that same entry on all three compilers. The header defines no macros
  for source names, so `item.affine` is unaffected.
* Calls through `&affine` follow the same rules as direct calls. Each
  inline wrapper has a translation-unit-local address. Do not rely on
  pointer equality across translation units or use that address to
  inspect the adapter. Keep the original pointer to unregister a
  callback. Calls through it use the debug settings of the translation
  unit that supplied it. Use the proof's `linkSymbol` for the physical
  entry. Direct use of that entry bypasses the header's debug checks.
* The versioned spelling includes the caller ABI, return type, one type
  per argument in order, checksums of the checked contract and leaf
  bytes, and the source name. Each checksum is 64-bit FNV-1a. These
  detect accidental mismatches. They can collide and provide no
  authentication of modified files. The compiler checks the spelling
  in the serialized object before writing the header or proof.
* Contract identity includes the declared machine fields, input ranges,
  layout, proof mode and parsed formulas. Whitespace, comments, parameter
  names, integer radix, field order and positions of unrelated exports
  do not contribute. A different valid implementation can change the
  leaf bytes and require a new header.
* The calling conventions, adapter instructions, leaf bytes and unwind
  records are unchanged. Headers and objects from Preview 36 remain
  compatible for the same `linkSymbol`. Regenerate the header and
  recompile callers to remove the old name macros. Preview 35 and
  earlier objects lack the new name, and new objects supply no unguarded
  alias. Mixing generations fails in either direction for referenced
  entries. A previously linked program keeps its old behavior. Direct
  bindings must use the exact `linkSymbol` and matching signature.
  Longer names count toward the existing artifact workspace limit.

[The export tests](../tests/export_link_guard.py) compare the generated
declarations, symbol tables and proofs for both ABIs. The
[header tests](../tests/export_header_names.py) exercise C11 and C++17
callers with `--msvc`, `--cc` or `--zig PATH`, with and without
`GYEOL_DEBUG`.

## Call a Gyeol function from Windows

From `native` in a Windows x64 developer shell, choose fresh output
names and run the following commands.

~~~powershell
.\build\gyeol.exe dev check --export examples\affine.gy --json --target windows-x64
.\build\gyeol.exe dev object examples\affine.gy -o build\affine.obj --target windows-x64
.\build\gyeol.exe dev header examples\affine.gy -o build\affine.h --target windows-x64
.\build\gyeol.exe dev proof examples\affine.gy -o build\affine.json --target windows-x64
~~~

Save this optional consumer as `build/caller.c`.

~~~c
#include <stdio.h>
#include "affine.h"

int main(void) {
    if (!gyeol_valid_affine(12, 3, 5)) return 1;
    int64_t (*saved)(int64_t, int64_t, int64_t) = &affine;
    printf("%lld\n", (long long)saved(12, 3, 5));
    return 0;
}
~~~

~~~powershell
cl.exe /nologo /O2 /std:c11 build\caller.c build\affine.obj /Fobuild\caller.obj /Febuild\caller.exe
.\build\caller.exe
~~~

The program prints `41`. Only the caller needs a C toolchain.
For a callback, register and unregister the same saved pointer. A
second translation unit may supply a different inline wrapper.
The report identifies `COFF` and `ms-x64`. The public Windows symbol
starts at `exports[0].entryOffset`. Its adapter calls the verified body
at `exports[0].offset`. The kernels archive pairs each Windows object
with its header and proof under `win64/`. The root contains the ELF
equivalents.

## Memory contract

The image entry point is `int premultiply_rgba8(uint8_t *data,
size_t byte_len)`. Gyeol spells this `(data:*mut u8,byte_len:usize)->i32`.
The address and its byte count form one borrowed mutable slice. System V
passes them in RDI and RSI. Windows passes them in RCX and RDX. Both
return the status in EAX.
[AMD64 ABI](https://uclibc.org/docs/psABI-x86_64.pdf#page=18)

The caller owns the region for the whole call. For a positive length it
must supply that many live, readable and writable bytes, with exclusive
access. Byte alignment suffices. A zero count succeeds even with a null
pointer. A nonempty null range, unsigned address wrap, or a length not
divisible by the last loop stride returns 1 before the first data access.
Success returns 0. The last stride is four bytes for RGBA8 and two for PCM16.
No allocation,
copy, retained pointer, second buffer or runtime service is involved.
Validity of the actual allocation remains a caller obligation.

A body has an optional register initializer and decreasing power-of-two
stride loops. Each loop processes a whole stride only while enough bytes
remain. All displacements are nonnegative constants. A load or store
must fit in the stride, all reads precede the first store, and stores
cover the stride once in increasing order. The smallest stride divides
each preceding stride. The final loop consumes the remaining valid bytes.
No general address arithmetic, arbitrary jumps or implicit stack slots
enter this profile.

## What each check establishes

* The typed pass checks widths, bindings, initialization, strides,
  coverage, read order and the overflow guard. Inputs to register kernels
  may have inclusive lane ranges. Generated debug headers check those
  caller preconditions. Register arithmetic follows the named instruction.
* The output checker re-reads the final leaf range, including guards,
  updates, branches and returns. Unexpected operands, gaps, an unknown
  instruction or a branch outside the prescribed boundaries fail the
  build. Static counts include each encoded instruction once. RET has
  no explicit frame cost and is counted separately from conditional jumps.
* For annotated functions, the arithmetic pass evaluates decoded operations
  against the reference over each declared input domain. Slice proofs also
  require a conservative physical dependency analysis.
  The optional C harness independently tests the linked function.
* Timings are observations about a particular machine and workload.
  They cannot follow from the static proof.

Static resource checks are mandatory for exports. Arithmetic annotations
are optional. The profile supports a single buffer and the SSE2 subset
specified below.

## Accepted source

Use one .gy module for the caller and contracted functions. The compiler
checks the entire source before selecting exports. The application needs
a main function. The object, header and proof commands require at least
one contracted symbol and exclude ordinary helpers and the entry point.
Use nonreserved ASCII C names for exports. The `gyeol_` prefix belongs
to header helpers. Names supplied by `<stdint.h>` and `<stddef.h>` can
conflict with declarations in the generated header. Windows exports also
reject the exact names `min` and `max` with S351. A caller that includes
`<windows.h>` after the header could otherwise invoke a macro instead of
the verified function. Use a project prefix such as `image_min`. Ordinary
Gyeol functions and System V exports can still use either name.

Export name checks target C11 and C++17. Choose names free of conflicts
with the caller's headers and macros. For example, `defined` is a valid
function name in both modes. The header never defines or undefines it.

The export checker does not guarantee name compatibility with C23,
GNU extensions or a compiler's default dialect. C23 reserves `typeof`
and `typeof_unqual`. Both GNU C and GNU C++ can treat `typeof` as a
keyword. Set `-std=c11` or `-std=c++17` explicitly when using these
names with GCC, Clang or Zig's C driver. For callers using other modes,
choose a project prefix such as `image_typeof`.

An explicit `@machine_contract` for export must
include `target: x86_64` and `max_bytes`. Its stack and branch limits
default to zero. With `@spec` alone the compiler still decodes the
leaf and checks the selected scalar or slice profile. The proof
reports measured resources and omits undeclared machine limits.
Operations outside the profile are always rejected.
A standalone scalar spec may use a [private scratch frame](scalar-proof-v8.md).
For an explicit machine contract, enable `allow_spill: true` and declare
a sufficient `max_stack` in bytes. Check `proof.stackBytes` and
`proof.spills` for the measured frame and number of stack stores.
A failed placement under a no-spill contract still reports S325.
A [linked GIR entry](target-v1.md#embedded-declarations) can supply
the checked definitions in the same input.

Register functions use one to four matching u16x8 arguments and a u16x8
result, mapped to __m128i in the generated header. Legacy [i64;8] and
[i64;2] vector signatures also map to one XMM register per argument.
The System V caller passes these values in XMM registers. The standard
Windows ABI supplies addresses of 16-byte vector argument copies in
RCX, RDX, R8 and R9. The adapter loads XMM0 through XMM3 as needed.
Both targets return the vector in XMM0. The u32 profile takes exactly
two u32 arguments and returns u32. Use asm, kernel or checked
machine bytes. Only volatile XMM0 through XMM5 are available in this form.
Use range0 through range3 for inclusive unsigned bounds on the corresponding
input. Each bound has two integer literals. The header provides validation
functions and a `GYEOL_DEBUG` wrapper. Calling the exported symbol from
another binding bypasses those header checks.

### Distinct names in kernel signatures

A Gyeol caller must match the declared [integer identities](distinct.md#hosted-x64-kernels).
For example, replace `byte_len:usize` by `byte_len:Count` after declaring
`distinct Count=i64;`. A named status can replace `i32` independently.
The public header still uses `size_t` and the original status type.
Register vectors preserve the checked packed or expanded form.
Names affect Gyeol call checking and inspection. The same physical
signature and contract produce the same exported leaf and header.

## Ordinary integer expressions

See [affine](../examples/affine.gy) and [signed offset](../examples/signed_offset.gy).
Native scalar `@spec` and `@machine_contract` each accept one or more explicit i64
arguments and return an i64 in RAX. The System V leaf takes its inputs in
RDI, RSI, RDX, RCX, R8 and R9, then in successive eight-byte slots
starting at RSP + 8. A Windows caller supplies the
first four in RCX, RDX, R8 and R9 and any remaining arguments on the stack.
The [adapter](#microsoft-x64-entry-and-unwind-records) transfers them to
the same leaf registers and incoming slots. Hosted scalar contracts can also use
[floating or mixed signatures](#floating-point-scalar-signatures).

Number inputs from zero in declaration order. Use `rangeN` for input N
and `xN` in the formula.
A one-parameter function has only `range0` and `x0`. The lane indices
in a layout formula have a separate meaning.

The table below describes hosted scalar declaration diagnostics.

| Problem | Diagnostic site |
|---|---|
| Empty parameter list | S320 at the closing parenthesis |
| Unsupported parameter type | S350 at the incorrect type |
| Unsupported result type | S324 at the result type, before proof generation |
| Return expression of the wrong type | S305 at the expression |
| Unknown type | S202 at the unknown type name |
| Extra or duplicate range | S353 at the offending key, or S323 for an unknown machine key |
| Missing scalar spec range | S353 at the parameter that lacks a range |
| Out-of-range formula input | S357 at the input token |

The compiler resolves positional references against the signature. A
scalar `x6` requires a seventh parameter and its matching range. See
the [diagnostic examples](../tests/scalar_arity_diagnostics.py).
On bare-x64 a mismatch between a signature and its declared domain
or formula still points at the spec clause. The diagnostic identifies
which relation failed.

Use explicit returns, `let` bindings and local `var` updates. The body
supports addition, subtraction, multiplication, bitwise AND/OR/XOR, unary
minus, complement, signed `min` and `max`. The shift operators `<<`, `>>`
and `>>>` correspond to `shl`, `sar` and `shr` in the reference. Use a
direct integer literal from 0 through 63 for the count. Left shift keeps
the low 64 bits. Right shifts copy the sign bit with `>>` and fill with
zeros with `>>>`. The result is interpreted as signed i64. Integer division
and remainder are available only in the reference.

[Loops and recursion](../examples/scalar_flow.gy) may depend on the
arguments. A `for i in lo..hi` evaluates both bounds once and excludes
`hi`. A `while` tests its condition before each iteration. Loop
bodies may bind values, update locals and nest loops. They cannot return
early. Even an empty range must have a valid body. The compiler masks
updates for inputs that have already left the loop.

A standalone scalar spec may use guarded direct or mutual recursion
with pure helpers. See the [integer](../examples/scalar_mutual.gy) and
[floating-point](../examples/scalar_real_cycle.gy) cycles. Calls inside return expressions can use a work queue.
Intermediate calculations that affect local control flow may still require
eager evaluation.
Every reachable call to a contracted peer must stay in that peer's own
declared ranges. The compiler must establish termination for the entire
input box within the [expansion limits](spec-extended.md).
Register and expression limits still apply. The final leaf contains no
calls or loop branches. Input-dependent selections exclude `proof: poly`.

A standalone scalar `@spec` outside `proof: poly` accepts `if`, `else if`, `else`
and early returns. See [distance and clipping](../examples/scalar_branches.gy).
Each condition compares two expressions of the same type with `==`,
`!=`, `<`, `<=`, `>` or `>=`. Integer comparisons are signed. For
`f32` and `f64`, negative and positive zero compare equal. If either
operand is NaN, only `!=` is true. Parentheses may enclose the
comparison or either operand.
Use braces. Each explicit arm must contain at least one return. An arm can
fall through an inner condition to a later statement. A binding in an arm
is local to it. An arm can update variables declared inside the arm.
The first matching return wins, and every path through the
function must return. The checker also validates arms outside the declared
ranges and rejects statements after a complete return.

For native leaves the compiler converts decisions to pure integer
selections and checks the decoded arithmetic over the full domain. The reference formula
stays unchanged. A counterexample can point at the comparison that selects
the result. Decision chains use explicit paged continuations. Complex selections can still exceed the expression or register budget
and fail with S359 or S325. Conditional returns are unavailable with
`proof: poly` or an additional machine contract.

A scalar reference uses zero-based argument positions. For example,
this standalone declaration compares an interval width with the
magnitude of the signed difference.

~~~gy
@spec { range0: 0 255 range1: 0 255 result: sub(max(x0,x1),min(x0,x1)) }
fn distance(a:i64,b:i64)->i64 {
    let d = a - b;
    return max(d,-d);
}
~~~

Give each `rangeN` once before `result` in `@spec`. Input positions follow
the signature regardless of the order of the range declarations. A sweep
counts every axis, even when the formula ignores one. The first axis
varies fastest.
The [grid delay](../examples/pop_delay.gy) checks 7 × 7 × 7 × 7 = 2,401
tuples. Both opposite corners differ by twelve steps, so the delay is
480 milliseconds. A mismatch reports all four input values in order.

For a straight-line function, put the optional `@machine_contract` after
`@spec`. For example, add `@machine_contract { target: x86_64 max_bytes: 64 }`
just before the definition of `popDelayMs` to limit its code size as well.
A machine contract without `@spec` may include ranges but makes no
arithmetic claim. The independent scalar checker accepts only standalone
arithmetic claims. Endpoints are inclusive signed i64 values. Scalar
references allow signed i64 constants and use paged term and operand stacks.
[Portable plans](scalar-portable.md) derive argument count from the signature.
Use `nmh: data` before `result` for the optional source data-flow check.

The default checks every tuple when the product of the inclusive widths
is at most 65,536. Larger domains enter [automatic selection](#automatic-scalar-proofs).
Use `proof: exhaustive` to require every tuple even above that threshold.
All native methods use the final decoded x86-64 operations.
Integer reference intermediates and results must fit signed 64 bits.
Integer overflow and division by zero reject the proof. This includes the minimum signed integer
divided by negative one. Buffer formulas retain signed 32-bit bounds. Native
operations keep their 64-bit semantics. The Gyeol caller checks the ranges
and traps with R008 before entry. The debug C header checks int64_t
arguments including high bits. Other external callers own these preconditions.

[The offset example](../examples/clamp_offset.gy) checks a domain crossing
2³². [Brightness](../examples/brightness.gy) covers all byte values and all
signed adjustments from −128 through 127. A signed extremum compiles to
CMP and CMOVG or CMOVL. The decoder checks that the adjacent instructions
refer to the same initialized operands. It evaluates the encoded direction
independently of the source expression.

The optional `max_instructions` applies to all contracted profiles.
Each physical instruction counts, including both parts of an extremum,
guard branches, loop control and RET. The proof field `maxInstructions`
records a declared limit. In the checked-fields mask its bit is 8
(counting from zero). The earlier bits keep their meanings.

For an ordinary scalar `@spec` with explicit machine limits, a value
exactly at the byte or instruction limit is allowed. If either limit is
exceeded, `S324` reports the total measured count in `contractFailure.actual`
and the declared allowance in `contractFailure.limit`. If both limits fail,
`max_bytes` takes priority.
The diagnostic points to the first instruction that does not fit.
For example, if a three-byte instruction starts after three bytes and
the limit is four bytes, `objectOffset` points to that instruction's
start. The source span still covers the name of the exceeded field.

## Floating-point scalar signatures

Hosted native scalar contracts accept one or more arguments. Choose `i64`,
`f32` or `f64` independently for each argument and the result.
The C header uses `int64_t`, `float` and `double` respectively.
The link symbol records the result first and the parameters in
declaration order using `i`, `f` and `r`. See the
[direct floating-point](../examples/scalar_direct.gy),
[mixed](../examples/scalar_mixed.gy) and
[i64 bit-cast](../examples/scalar_float.gy) examples.

| Public type | Inclusive range of permitted encodings | System V inputs | Result |
|---|---|---|---|
| `i64` | signed i64 | RDI, RSI, RDX, RCX, R8, R9 | RAX |
| `f32` | 0 through 4,294,967,295 | low 32 bits of XMM0 through XMM7 | low 32 bits of XMM0 |
| `f64` | signed i64 | low 64 bits of XMM0 through XMM7 | low 64 bits of XMM0 |

System V numbers the integer and floating arguments separately.
For example, `fn combine(n:i64,z:f32)->f32` takes `n` in RDI and
`z` in XMM0. A Windows caller supplies them in RCX and XMM1.
The COFF adapter maps the first four positional slots and any further
stack arguments to the System V register banks and incoming stack slots.

Gyeol callers and the debug C header check the declared ranges using
the original IEEE encodings. For up to six parameters, MOVD or MOVQ copies each
floating input into the next free integer register, RSI for `z` in the
example. The leaf transfers a floating result from RAX to XMM0 before
any scratch frame restoration and RET. The decoder checks each transfer and counts it toward the
instruction limits. For binary32 it also checks that MOVD cannot discard
significant high bits. See [manifest v7](scalar-proof-v7.md).
Larger signatures preserve the floating inputs in XMM8 through XMM15.
[Manifest v8](scalar-proof-v8.md) describes typed incoming stack reads.

The [SSE2 arithmetic rules](scalar-proof-v5.md) apply to native leaves.
Keep exceptions masked, rounding nearest with ties to even and gradual
underflow enabled. Each `+`, `-`, `*` or `/` uses two input transfers,
one scalar operation and one output transfer. A [fused multiply-add](../examples/scalar_fused.gy)
uses three inputs and one rounding. Executing it requires FMA3 and
operating-system support for AVX. The [v6 contract](scalar-proof-v6.md)
also defines the bounded rounded recurrences for `sin`, `cos`, `exp` and
`log`. The [portable proof mode](scalar-portable.md) uses full-domain
software arithmetic. Its operation plan carries no native ABI or
machine-resource claim.

## Automatic scalar proofs

Use `proof: auto` before `result` to request automatic selection at any size.
The compiler derives the proof from the live reference operations and the decoded
machine operations. [The example](../examples/spec_auto.gy) includes a
signed distance, a dot product, a clamp and a four-input bit selection.

1. Try the polynomial argument below. Every reference intermediate needs
   safe signed bounds. A failed bound can be conservative.
2. Check whole-word congruence by matching operators and their operand
   classes. If the results match, check reference safety over the entire
   input box. Split uncertain ranges into disjoint regions and require
   every region to pass. Counterexample probes can refute a claim only.
3. For supported integer operations, try an exact reduced ordered binary
   decision diagram. Constrain every signed input to its declared range. The violation predicate is the
   disjunction of reference overflow and any differing output bit.
   Only a false predicate on the entire domain proves equivalence.
   Re-evaluate a satisfying assignment concretely for diagnostics.
4. If symbolic methods are unavailable or the diagram is incomplete, try
   a full sweep when it fits. Integer division and remainder in the
   reference require this path. A partial sweep never discharges a claim.

Each export gets at least 256 work units by default, each worth 65,536
elementary operations. To specify a strict allowance, write `work: N`
after the ranges, before the optional `proof` field. Use a positive integer
whose product with 65,536 fits signed i64. For example,
`range0: 0 65536 work: 3 proof: exhaustive result: x0` pays for all 65,537
tuples of an identity function.

For a grid or sweep with a given number of live operations per point,
the charge in operations is `points * (2 + live)`. The automatic allowance in units is
the larger of the catalog minimum and `2 + live + arity`.
Symbolic work charges for word comparisons, interval checks,
counterexample searches, decision operations, node creation and table probes.
When a full sweep fits, its cost is reserved during symbolic search.
An exhausted search with no complete fallback returns `S324 spec_budget`.
Changing the dimensions of an input box or the order of the decisions can
change the cost. Module limits also apply to private kernels.

The proof records the chosen method. `bitvector` has zero enumerated cases.
The independent Gyeol checker runs its own word and interval checks and
uses a different input encoding and variable order for its diagrams.
When a diagram cannot finish, a reserved full sweep can still complete
replay. The verdict then reports `replayCases`. Local limits can still
prevent verification. Set `--work N` on `gyeol-verify` to adjust its
own allowance for the entire report. A producer's `work` setting cannot
increase the checker's budget. See [the manifest rules](scalar-proof-targets.md).
Layout budgets and explicit machine constraints apply separately.

## Polynomial scalar proofs

[Weighted interpolation](../examples/polynomial.gy) checks two different
integer implementations of a weighted sum. Insert `proof: poly` between
the input ranges and `result` to select this profile. Both the reference
and the independently decoded calculation must use only integer constants,
inputs, addition, subtraction and multiplication. The verifier propagates
signed intervals over the reference and rejects any intermediate whose
bounds could overflow, even if cancellation would produce a safe result.
Physical word arithmetic retains its wraparound semantics.

For each input, derive a degree bound from both graphs. Addition and
subtraction take the larger bound and multiplication adds bounds. Check
consecutive integers from the low endpoint through degree plus one
points, or the entire interval when shorter. The grid must fit the
available work budget. A polynomial of degree d has zero forward difference of order
d+1, also over the ring of words modulo 2⁶⁴. Thus d+1 consecutive zeros
force the difference of the two answers to stay zero along that axis.
Apply this argument once per axis to cover the input box. No inversion
or probabilistic sampling is involved. For the example the grid is
2 × 2 × 2 and the box is 65,536 × 65,536 × 257.

The proof report gives the grid and the number of evaluated points.
Ranges remain unchanged at every external entry. A mismatch reports an
actual input. An unsupported instruction, an unsafe interval or an
oversized grid rejects the artifact. See [the negative cases](../tests/scalar_contract.py).
The proof applies to the bytes of the exported function. A caller that
expands its operations is outside this byte range, like any other caller.

## Expression maps

A slice accepts a typed expression body or the assembly form below.
Both use the same public signature, loop generator and machine contract.
See the [image example](../examples/premultiply_rgba8.gy) and
[audio example](../examples/pcm_double.gy).

| Body | Input | Intermediate values | Result | Iteration widths in bytes |
|---|---|---|---|---|
| `u8`, `u8x2`, `u8x4` | `widen(data)` | matching u16 lanes | `pack_sat(value)` | 16, then 1, 2 or 4 |
| `u16`, `u16x2`, `u16x4` | `load(data)` | unsigned words | word expression | 16, then 2, 4 or 8 |
| `i16`, `i16x2`, `i16x4` | `load(data)` | signed words | word expression | 16, then 2, 4 or 8 |

`data` means the first formal parameter. An immutable `let` binds a value.
Its explicit type, when present, must match the kernel. A name cannot be
rebound or shadow a parameter. The return value must reference the input.
The compiler shares equivalent pure expressions, ignores unused definitions
during lowering, hoists invariant calculations and reuses registers after
their last use. System V maps can use XMM0 through XMM7. Failing a register budget
rejects the function. A register-only `kernel u16x8` also supports `let`.

Use `add_wrap`, `sub_wrap`, `mul_lo`, `and_bits`, `or_bits`, `xor_bits`,
`eq_words`, `shr_words`, `sar_words` and `shl_words` on word expressions.
`splat(n)` takes a raw 16-bit pattern. `add_sat`, `sub_sat` and `mul_hi`
interpret words as unsigned for u8 and u16 and signed for i16.
Groups of two or four support `lane(i,n)` and `shuffle(value,...)`.
Use one zero-based selector per lane in the group. The final `pack_sat`
interprets each word as signed and clamps it to 0 through 255. The PCM
tail loads exactly two bytes through EAX and moves them to an XMM register.
The store moves the low word back through EAX and writes AX only.

## Optional arithmetic contract

A slice accepts `@spec` alone or followed by `@machine_contract`.
The [BMP filter](../examples/bmp.gy) specifies the weighted color
formula and preservation of the fourth channel independently of the
shuffle, multiply and packing operations in its implementation. When
a machine contract remains, removing the reference preserves the leaf
instructions and changes the contract checksum in the link name.

~~~text
@spec { layout: rgba8 rgb: div(add(mul(c,a),127),255) alpha: a }
@spec { layout: pcm16 sample: min(32767,max(sub(0,32768),mul(s,2))) }
~~~

For the nine layouts above, use `each: formula` or
`lanes: [formula,...]`. The variable x names the current lane and
x0 through x3 select an input in this group. For example, the expression
`@spec { layout: u8x2 lanes: [x1,x0] }` specifies a byte swap.
The verifier takes the union of the formula and physical input dependencies
per output. Each proof covers both paths and all lane positions.
The default maximum is 16 input bits per output. A positive `budget`
after the layout changes the upper bound in bits. The actual dependency
product must fit a positive i64 counter. Use `work: N` after the optional
budget for a separate operation allowance. Signed lanes preserve the raw
bits for decoding and a signed input for the reference formula.
The packed formula, operand stack and physical value graph grow in pages.
The ordinary buffer instruction stream is still separately bounded.
See [luma](../examples/luma.gy) for a sweep over three independent bytes.

The older layout names are shorthand for specific contracts. For RGBA8 the RGB formula can use
the current component `c` and the same pixel's alpha `a`. The alpha formula
can use only `a`. For PCM16 the signed sample `s` is little-endian.
Formulas support integer literals from 0 through 65535 and binary
`add`, `sub`, `mul`, `div`, `mod`, `min`, `max`, `band`, `bor` and `bxor`. Division truncates toward zero.
Intermediates fit signed 32 bits and must also be nonnegative for RGBA8.
Division by zero and an out-of-range intermediate or result fail the check.

The decoder requires a 16-byte body followed by an element-group
tail loop. Each path reads and writes its full stride once at offset zero.
Input bytes carry a physical dependency mask through the decoded SSE2
operations. Each output must be independent of other groups and meet
any stricter legacy lane rules. This conservative analysis can reject a
mathematically equivalent program with cross-component cancellation.
The compiler then compares distinct output and reference expression pairs
over every value of the relevant input lanes. Equal expressions can share
one sweep after the physical masks of **all** positions have passed.
No native code is executed during the check.

A reference has at most 32 nodes and depth 12, starting at zero.
The decoder walks the full instruction sequence within its node storage.
For packed arithmetic the rate is one plus the number of live computed
nodes and distinct expression pairs. An explicit `work: N` pays the rate
on every tuple before any results are shared. With the automatic per-export allowance
a sweep up to one work unit of tuples pays that exact charge. For a larger
sweep the extended profile charges the larger of the tuple count and the
rate times one unit. Exceeding a bound rejects the export.

The result `arithmetic: "exhaustive"` covers the declared formula over
this domain. An unannotated function reports `unverified`. A failed
comparison returns `S324` with the observing source span and the concrete
input, expected value and result. Dependency errors include the actual
and allowed physical masks. Unsupported paths, excessive work and invalid
formulas do not silently switch to sampling.

## Assembly body

For a manual assembly body use this grammar. Capital letters in
this listing denote operands. Follow each instruction with a semicolon.

```text
asm bytes {
    init { INSTRUCTION ... }
    loop STRIDE { INSTRUCTION ... }
    ret;
}
ld WIDTH REGISTER, DATA, OFFSET;
st WIDTH DATA, OFFSET, REGISTER;
```

The init block is optional. Use one or more loops of decreasing power-of-two
strides between 64 and 1 bytes. DATA is the first formal parameter.
OFFSET is an unsigned integer literal. Only initializer values read before a new definition in a loop must
remain invariant across iterations. Scratch registers that have no such
uses can be overwritten. Other reads require a definition in that iteration. A load from u8 or u16 zero-extends into eax. u32
can use eax or a zero-extended XMM register. v128 loads and stores use
unaligned XMM accesses. An integer store writes the low bytes of its
register. For strict SIMD, at least one loop must process 16 or more bytes.
Each store in each such loop must store a full vector with a computed
input dependency. The final-byte decoder recomputes this from
full vector loads, operations and stores. A simple copy, zero-bit shift
or identity shuffle cannot establish computation on its own. The check
does not decide arbitrary algebraic identities.

| Form | Available instructions |
|---|---|
| eax, unsigned imm32 | add sub and or xor |
| xmmD, xmmS | movdqa pxor pcmpeqw paddw psubw paddusw psubusw pmullw pmulhuw por pand packuswb punpcklbw punpckhbw paddusb psubusb pavgb paddsw psubsw pmulhw |
| xmmD, imm8 | psrlw psraw psllw psrlq psllq |
| xmmD, xmmS, imm8 | pshuflw pshufhw |

The slice form uses xmm0 through xmm7. Self-xor and self-compare can
initialize a register. A module has a shared budget of
4,096 buffer stream entries including loop delimiters. The independent
decoder follows the emitted span for standalone scalar objects. Hosted bodies
and buffer kernels use the same growing code storage.
Any declared machine limits are enforced on decoded bytes.

## Artifact contract

The compiler verifies the complete section and symbol records before
publishing an object, header or proof. Each command requires a fresh
destination. The only executable section is `.text`. Entries start on
16-byte boundaries. Unused bytes between entries must be the exact
number of single-byte NOPs required for alignment. Neither object needs
a Gyeol runtime or imports. The only COFF relocations are internal.

For each export, `offset` is the absolute byte position of the leaf
in the object. `hex` and `proof.bytes` cover the leaf alone, including
any guard, iteration, success and failure paths. On System V the ELF
symbol points there directly.

### Microsoft x64 entry and unwind records

COFF reports `format` as `COFF`, `abi` as `ms-x64` and `scope` as
`verified-leaf`. Each external symbol points to an adapter at file
position `entryOffset` with length `adapterBytes`. It saves RDI and RSI.
The compact adapter reserves 72 more bytes and saves XMM6 and XMM7.
For a wide scalar signature, the adapter reserves the System V outgoing
area rounded up to a multiple of 16 bytes, 160 bytes to preserve XMM6
through XMM15, and eight bytes for alignment. Its prologue probes each
full stack page before allocation. Each adapter maps all arguments to
the shared leaf and restores the saved registers after the direct call.
The call itself pushes a return address. A leaf with
`max_stack: 0` can therefore have a Windows entry that uses stack space.

The COFF checker reads back every transfer, call destination, save and
restore from the completed object. It also checks each symbol name and
value, the corresponding `.xdata` unwind recipe, the `.pdata` records and all
three image-relative relocations per entry. The table switches to the
extended count at 65,535 relocations. A structural failure stops
publication. The arithmetic proof and resource limits apply to the
leaf. Callers, adapters and external linkers are outside that proof.

[Independent tests](../tests/coff.py) compare both object formats, inject
corruption before publication and follow the exception directory in the
linked Windows executable. The [C and C++ caller](../tests/check_coff.c)
tests calls through the public function pointers and asks Windows to
unwind at every adapter prologue instruction boundary. See the
[Microsoft ABI](https://learn.microsoft.com/en-us/cpp/build/x64-calling-convention)
and [unwind format](https://learn.microsoft.com/en-us/cpp/build/exception-handling-x64).

S324 denotes a machine failure, including an insufficient budget. The
diagnostic contains the source span, reason, object offset and a short
window of bytes when available. S350 to S356 cover profile, name, object layout,
range, memory, loop and instruction errors. S357 to S359 cover invalid
arithmetic formulas, invalid maps and exhaustion of expression storage.
The decoder counts loop body bytes and instructions in proof.loopBodies.
This includes memory access and the two instructions of each PCM tail
transfer. The whole-function totals also include loop control.
The report establishes properties of a restricted instruction set.
It leaves compiler correctness, the choice of mathematical reference and
worst-case timing outside the claim.
