# GIR1 for generated x86-64 programs

GIR1 is a separate experimental input for executable programs. The
[freestanding export ABI](kernel-abi.md) applies to contracted .gy
kernels. Use that profile for C linkage.

## Records

Start a text file with `gir1`. Separate tokens by whitespace. Signed decimal
integers fit in one 64-bit word. A leading minus is allowed. A complete
example is [ir-sum.gir](../examples/ir-sum.gir). Running the executable
with 100 returns 4950.

```text
gir1
fn 0 i64
bb 0 1 1 i64
imm i64 2 0
imm i64 3 1
jmp 1 2 2 2
loop 1 3 2 4 i64 5 i64
lt i64 6 4 1
br i64 6 2 0 3 1 5
bb 2 0
add i64 7 5 4
add i64 8 4 3
jmp 1 2 8 7
bb 3 1 9 i64
ret i64 9
end
```

* Declare functions with `fn F T` and terminate each with `end`.
  A block starts with `bb B N D T ...`. The function entry block defines
  the formal arguments. Each block ends with exactly one terminator.
* Function IDs and block IDs start at zero in separate module-wide sequences.
  Value IDs start at one and advance with each block parameter or instruction
  result. Uses stay in the same function and must be dominated by the
  corresponding definition. A block has at most four typed parameters.
* `loop B EXIT N D T ...` declares a loop header. Its members occupy the
  half-open block interval [B, EXIT). Enter through the header from the
  immediately preceding block using an unconditional jump. Leave through
  EXIT. Loop regions nest, have at least one back edge and cannot cross.
  All edge arguments are evaluated before the destination parameters change.
* An edge E contains a target ID, a count, and that many value IDs.
  `br i64 X E E` selects the first edge when X is nonzero. `call`
  targets a function, and calls are acyclic. Function zero is the program
  entry with i64 arguments and result.
* Prefix one instruction with `at FILE START END` to preserve a half-open
  original UTF-8 byte interval. See [source locations](selfhost.md).
* Limits per module are 32 functions, 63 blocks, 4,095 values and 4,095
  operations. The verifier rejects unknown types, missing arguments,
  unreachable blocks and unstructured back edges.

## Encoding

Use `gyeol ir-pack input.gir -o output.gib` and
`gyeol ir-dump output.gib -o roundtrip.gir`. Both paths validate the
program before publication. Binary files start with ASCII GIB1, followed
by little-endian 64-bit words with no alignment padding. Negative integers
are represented in two's complement. Type positions use 1 for i64, 2 for
f64, 3 for u8 and 4 for ptr. These are the opcode positions.

```text
 1 imm     2 rol     3 ror     4 add      5 sub      6 mul
 7 div     8 rem     9 and    10 or      11 xor     12 not
13 shl    14 sar    15 shr    16 eq      17 ne      18 lt
19 le     20 gt     21 ge     22 to_f64  23 to_i64  24 to_u8
25 bits   26 frombits         27 alloc   28 ld      29 st
30 call   31 jmp    32 br     33 ret     34 neg     35 sqrt
36 fn     37 bb     38 end    39 at      40 loop    41 free
```

A unary instruction is `OP T D X`. A binary instruction adds Y. The type
is that of the input operands, except for these forms.

```text
imm T D LITERAL
alloc ptr D SIZE
ld T D HANDLE OFFSET
st T HANDLE OFFSET VALUE
free ptr HANDLE
call T D F N X ...
jmp E
br i64 X E E
ret T X
```

## Execution and ownership

The f64 immediate is an IEEE 754 bit pattern. u8 immediates are in 0..255.
Integer arithmetic wraps at 64 bits. Signed division truncates toward
zero and traps R001 for zero. The minimum integer divided by minus one
wraps and has remainder zero. Shift and rotate counts use the low six
bits. Comparisons yield i64 zero or one. NaNs are unequal and fail ordered
comparisons. `bits` and `frombits` preserve binary64 representations.
`to_i64` zero-extends u8 or truncates f64 with saturation and maps NaN
to zero. `to_u8` keeps the low byte.

`alloc ptr` obtains zero-filled private storage from the OS. Handles carry
a generation and can be passed as arguments. There are 4,096 live slots
and a request limit of 2,147,483,647 bytes, subject to OS availability.
Use `free ptr` to release a region and invalidate its aliases. A stale
handle, a double free, a bad offset or invalid dynamic size can trap
R007. Exhaustion can trap R014. Statically invalid operations may be
rejected earlier with S347. Unaligned byte offsets are permitted. Widths
are one byte for u8 and eight bytes for i64 or f64. Raw pointers and
storing handles in memory are excluded. See [ir-regions.gir](../examples/ir-regions.gir).

Internal calls pass up to four words in RCX, RDX, R8, R9 and return one
word in RAX. Floating values cross this private boundary as bits. GIR1
emits whole-program PE or ELF executables and has no public C ABI.
