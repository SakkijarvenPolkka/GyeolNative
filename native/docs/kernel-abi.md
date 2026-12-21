# Easy Assembly | Preview 18 freestanding x86-64 contract

This profile compiles a complete, explicitly contracted kernel into an
ELF64 relocatable object for System V AMD64. The Gyeol seed emits the
object, declaration and report itself. C and C++ are optional consumers.

## Memory contract

The image entry point is `int premultiply_rgba8(uint8_t *data,
size_t byte_len)`. Gyeol spells this `(data:*mut u8,byte_len:usize)->i32`.
The address and its byte count form one borrowed mutable slice. On this
ABI the arguments arrive in RDI and RSI, the status leaves in EAX.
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
* The output checker re-reads the final symbol range, including guards,
  updates, branches and returns. Unexpected operands, gaps, an unknown
  instruction or a branch outside the prescribed boundaries fail the
  build. Static counts include each encoded instruction once. RET has
  no explicit frame cost and is counted separately from conditional jumps.
* For annotated slices, the arithmetic pass checks physical input
  dependencies and compares every input in the declared domain.
  The optional C harness independently tests the linked function.
* Timings are observations about a particular machine and workload.
  They cannot follow from the static proof.

Static resource checks are mandatory for exports. Arithmetic annotations
are optional. The profile supports a single buffer and the SSE2 subset
specified below.

## Accepted source

Use a single .gy file containing explicitly contracted functions.
The export name is the source name with no prefix. Use nonreserved ASCII
C names. The compiler reserves the gyeol_ prefix for header helpers and
rejects nonportable names conservatively. No main, module statements or
ordinary functions are accepted. Every contract must include target
x86_64 and max_bytes. Stack and branch limits default to zero. Operations
outside the restricted profile are always rejected, even if a budget
would otherwise allow them.

Register functions use one to four matching u16x8 arguments and a u16x8
result, mapped to __m128i in the generated header. Legacy [i64;8] and
[i64;2] vector signatures also map to one XMM register per argument.
They never pass array pointers across this ABI. The u32 profile takes
exactly two u32 arguments and returns u32. Use asm, kernel or checked
machine bytes. Only volatile XMM0 through XMM5 are available in this form.
Use range0 through range3 for inclusive unsigned bounds on the corresponding
input. Each bound has two integer literals. The header provides validation
functions and a GYEOL_DEBUG wrapper. Calling the exported symbol from
another binding bypasses those header checks.

## Expression maps

A slice accepts a typed expression body or the assembly form below.
Both use the same public signature, loop generator and machine contract.
See the [image example](../examples/premultiply_rgba8.gy) and
[audio example](../examples/pcm_double.gy).

| Body | Input | Intermediate values | Result | Iteration widths in bytes |
|---|---|---|---|---|
| `kernel u8x4` | `widen(data)` | `u16x4` | `pack_sat(value)` | 16, 4 |
| `kernel i16` | `load(data)` | `i16` | a word expression | 16, 2 |

`data` means the first formal parameter. An immutable `let` binds a value.
Its explicit type, when present, must match the kernel. A name cannot be
rebound or shadow a parameter. The return value must reference the input.
The compiler shares equivalent pure expressions, ignores unused definitions
during lowering, hoists invariant calculations and reuses registers after
their last use. Both maps use XMM0 through XMM5. Failing a register budget
rejects the function. A register-only `kernel u16x8` also supports `let`.

Use `add_wrap`, `sub_wrap`, `mul_lo`, `and_bits`, `or_bits`, `xor_bits`,
`eq_words`, `shr_words`, `sar_words` and `shl_words` on word expressions.
`splat(n)` takes a raw 16-bit pattern. `add_sat`, `sub_sat` and `mul_hi`
interpret words as unsigned in an image map and signed in an audio map.
Image maps also support `lane(i,n)` and `shuffle(value,i,j,k,l)`.
Indices are 0 through 3 and refer to one pixel. The final `pack_sat`
interprets each word as signed and clamps it to 0 through 255. The PCM
tail loads exactly two bytes through EAX and moves them to an XMM register.
The store moves the low word back through EAX and writes AX only.

## Optional arithmetic contract

A single `@spec` can precede or follow `@machine_contract` on a slice.
The implementation and reference are separate. Removing the annotation
leaves the code and header of a successful export unchanged.

~~~text
@spec { layout: rgba8 rgb: div(add(mul(c,a),127),255) alpha: a }
@spec { layout: pcm16 sample: min(32767,max(sub(0,32768),mul(s,2))) }
~~~

Use exactly one layout per function. For RGBA8 the RGB formula can use
the current component `c` and the same pixel's alpha `a`. The alpha formula
can use only `a`. For PCM16 the signed sample `s` is little-endian.
Formulas support integer literals from 0 through 65535 and binary
`add`, `sub`, `mul`, `div`, `min` and `max`. Division truncates toward zero.
Intermediates fit signed 32 bits and must also be nonnegative for RGBA8.
Division by zero and an out-of-range intermediate or result fail the check.

The decoder requires a 16-byte body followed by one 4-byte or 2-byte
tail loop. Each path reads and writes its full stride once at offset zero.
Input bytes carry a physical dependency mask through the decoded SSE2
operations. Each output must be independent of other samples, pixels and
unrelated color components. This conservative analysis can reject a
mathematically equivalent program with cross-component cancellation.
The compiler then compares distinct output and reference expression pairs
over every value of the two input bytes. Equal expressions can share
one sweep after the physical masks of **all** positions have passed.
No native code is executed during the check.

A reference has at most 32 nodes and depth 12, starting at zero.
The proof supports 128 vector computations and 256 scalar nodes per
function. Across a module, at most 256 units of work are accepted.
A function uses one unit plus the number of live computed nodes and
distinct expression pairs. Exceeding a bound rejects the export.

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
OFFSET is an unsigned integer literal. A value written by the initializer
is immutable throughout the loops. Other registers must be initialized
within each iteration. A load from u8 or u16 zero-extends into eax. u32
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
initialize a register. This profile allows 1,024 exports per module,
4,096 buffer stream entries per module including loop delimiters and
65,536 bytes per function, subject to the artifact workspace limit.

## Artifact contract

The compiler verifies the section and symbol records of a fully written
object. It checks every instruction of every exported function, including
the guard, iteration, success and failure paths. A symbol has a nonzero
size and no inter-function alignment padding. The only executable section
is .text. This closed profile has no imports or unresolved relocations.
The object, header and proof commands each require a fresh destination.
The hex field is an exact slice of the object. The offset is a byte
position in the ELF file. The report excludes inter-function padding.

S324 denotes a machine failure, including an insufficient budget. The
diagnostic contains the source span, reason, object offset and a short
window of bytes when available. S350 to S356 cover profile, name, ELF,
range, memory, loop and instruction errors. S357 to S359 cover invalid
arithmetic formulas, invalid maps and exhaustion of expression storage.
The decoder counts loop body bytes and instructions in proof.loopBodies.
This includes memory access and the two instructions of each PCM tail
transfer. The whole-function totals also include loop control.
The report establishes properties of a restricted instruction set.
It leaves compiler correctness, the choice of mathematical reference and
worst-case timing outside the claim.
