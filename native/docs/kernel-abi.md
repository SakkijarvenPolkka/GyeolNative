# Easy Assembly | Preview 17 freestanding x86-64 contract

This profile compiles a complete, explicitly contracted kernel into an
ELF64 relocatable object for System V AMD64. The Gyeol seed emits the
object, declaration and report itself. C and C++ are optional consumers.

## Memory decision before implementation

The first public entry point is `int premultiply_rgba8(uint8_t *data,
size_t byte_len)`. Gyeol spells this `(data:*mut u8,byte_len:usize)->i32`.
The address and its byte count form one borrowed mutable slice. On this
ABI the arguments arrive in RDI and RSI, the status leaves in EAX.
[AMD64 ABI](https://uclibc.org/docs/psABI-x86_64.pdf#page=18)

The caller owns the region for the whole call. For a positive length it
must supply that many live, readable and writable bytes, with exclusive
access. Byte alignment suffices. A zero count succeeds even with a null
pointer. A nonempty null range, unsigned address wrap, or a length not
divisible by the last loop stride returns 1 before the first data access.
Success returns 0. The final stride for RGBA8 is four bytes. No allocation,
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
* Independent scalar comparisons establish results for the cases run.
  A structurally legal shift can still produce the wrong pixels.
* Timings are observations about a particular machine and workload.
  They cannot follow from the static proof.

The first release pairs one in-place image kernel with strict whole
function checks. A second use case, general expression optimization,
multiple buffers and AVX2 each require a separate decision.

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

For in-place functions use a body with this grammar. Capital letters in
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
input dependency. This checks structural data flow. A dead or identity
arithmetic formula can still compute the wrong answer.

| Form | Available instructions |
|---|---|
| eax, unsigned imm32 | add sub and or xor |
| xmmD, xmmS | movdqa pxor pcmpeqw paddw psubw paddusw psubusw pmullw pmulhuw por pand packuswb punpcklbw punpckhbw paddusb psubusb pavgb |
| xmmD, imm8 | psrlw psraw psllw psrlq psllq |
| xmmD, xmmS, imm8 | pshuflw pshufhw |

The slice form uses xmm0 through xmm7. Self-xor and self-compare can
initialize a register. The first release allows 1,024 exports per module,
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
range, memory, loop and instruction errors. A proof is a report from the
compiler's own restricted decoder. It is not a formal verification of
the compiler, arbitrary native code, numerical output or worst-case time.
