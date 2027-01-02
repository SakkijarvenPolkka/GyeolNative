# GIR1 for generated x86-64 programs

GIR1 is an experimental input for executable programs. A text GIR1 entry
can call named .gy scalar and buffer functions through the same checked symbol used
for [ELF and COFF export](kernel-abi.md). The numeric record format remains unchanged.
The reader checks explicit block arguments, region handles and dominance.
It passes the same [typed records](backend.md) to the shared allocator
and scalar selector as an application. The GIR1 file and execution limits
below govern this input format.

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
  corresponding definition. Every incoming edge must match the
  number, order and types of the destination parameters.
* `loop B EXIT N D T ...` declares a loop header. Its members occupy the
  half-open block interval [B, EXIT). Enter through the header from the
  immediately preceding block using an unconditional jump. Leave through
  EXIT. Loop regions nest, have at least one back edge and cannot cross.
  All edge arguments are evaluated before the destination parameters change.
* An edge E contains a target ID, a count, and that many value IDs.
  `br i64 X E E` selects the first edge when X is nonzero. `call`
  targets a function. Calls can be recursive. Function zero is the program
  entry with i64 arguments and result.
* Prefix one instruction with `at FILE START END` to preserve a half-open
  original UTF-8 byte interval. START and END can use the nonnegative
  i64 range independently. See [source locations](selfhost.md#source-locations).
* The compiler allocates pages for functions, blocks, instructions,
  operands, locations and values as it reads them. Each ID and count
  must be plausible for the encoded input length. An invalid count
  cannot request a table of that size up front. Each function needs
  an entry block. The verifier intersects predecessor paths in the dominator
  tree and follows enclosing loop headers. It rejects unknown types,
  cross-function uses, unreachable blocks and unstructured back edges.

GIR1 has no separate four-argument, 512-block or 4,095-operation quota.
Resource checks still apply. Input coordinates use signed 64-bit words
and reserve a one-based EOF. The combined input must fit 9,223,372,036,854,775,806
bytes and the available address space. Each length in a GIB1LINK header
still uses an unsigned 32-bit field. Relative machine
offsets and stack displacements must fit signed 32 bits. The OS limits argument lists and memory. The
[execution suite](../tests/gir.py) covers wide block transfers, 1,025
arguments, stale handles and a function with 65,600 live values. The
[frontend suite](../tests/frontend.py) builds both encodings and compares
their executable bytes.

## Encoding

Use `gyeol ir-pack input.gir -o output.gib` and
`gyeol ir-dump output.gib -o roundtrip.gir`. Both paths validate the
program before publication. Numeric binary programs start with ASCII GIB1, followed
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
42 check_u8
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
to zero. `to_u8 i64 D X` keeps the low byte. `check_u8 i64 D X` produces
the same u8 result for inputs in 0..255 and traps with R007 for any
other input, including a negative word. The check runs when control
reaches the instruction. The [public frontend](../examples/frontend.gy)
uses it before a byte store and records the assignment target as the
original span. A failed conversion leaves the destination unchanged.

`alloc ptr` obtains zero-filled private storage from the OS. Handles carry
a generation and can be passed as arguments. A nonzero 27-bit slot
identifies an entry in on-demand pages of 2,048 descriptors. The upper
37 bits identify the generation. A slot retires before generation wrap.
Byte counts use nonnegative i64 values and remain subject to OS limits.
Use `free ptr` to release a region and invalidate its aliases. A stale
handle, a double free, a bad offset or invalid dynamic size can trap
R007. Exhaustion can trap R014. Statically invalid operations may be
rejected earlier with S347. Unaligned byte offsets are permitted. Widths
are one byte for u8 and eight bytes for i64 or f64. Raw pointers and
storing handles in memory are excluded. See [ir-regions.gir](../examples/ir-regions.gir).

Internal calls place the first four words in RCX, RDX, R8 and R9.
R10 points to any additional words in the caller's outgoing area. RAX
holds the result. Floating values cross this private boundary as bits.
The entry adapter accepts the declared number of integer arguments
subject to the OS command line and available stack.

Before entry and each local call the runtime accounts for spills and
outgoing argument storage. The stack floor leaves 64 KiB of headroom.
Windows uses the 1 MiB image reserve. Linux uses half the inherited
stack limit, with an 8 MiB fallback for an unlimited setting. Large
Windows frames probe each page and carry unwind records with the full
allocation size. Exhaustion reports R004 at the call site. GIR1
emits whole-program PE or ELF executables and has no public C ABI.

## Embedded declarations

A producer that supplies both the entry and checked functions may emit
a single text file. The first word after `gir1` is `link`, followed by
a positive decimal byte count and LF or CRLF. Count the UTF-8 bytes of
the ordinary records between the header and the attached source, through
the LF after the last `end`. Treat CRLF as one LF for this count. An
embedded [source map](selfhost.md#source-locations) uses the same convention
for offsets in the translated body of its own unit. The producer's original
source intervals never change. The compiler translates normalized positions
back to physical offsets when reading a converted file. A text editor can
switch line endings without touching the length prefix. Count any other
edit to the records, including whitespace. A map in a separate .gy file
still uses physical bytes.

The compiler checks all declarations, resolves named calls, then verifies
the entry's types and control flow. Function zero supplies the entry. A
second `main` is an error. A separate `.gy` unit may still be passed via
`build-many`. For a single linked entry use `check`, `build`, `proof`,
`object` or `header`. The last three export only the declared checked
symbols. An invalid entry or failed proof prevents all five operations.

For a self-contained linked file, `ir-pack` writes ASCII `GIB1LINK`,
two little-endian unsigned 32-bit sizes, a record stream of the first
size and a Gyeol source suffix of the second size. Both must be nonempty
and together cover the entire file after the 16-byte header. The reader
checks that the last record ends in a complete `end` word before it
scans the declaration bytes. A broken boundary gives S343 even if the
remaining declaration would also fail to parse. The records omit the
initial GIB1 magic. A local callee remains a nonnegative word.
For a declared symbol the call target is a negative signed 64-bit length
followed by that many bytes of the original name, without padding. Resolve
that name against the checked declarations on every read. Numeric-only
GIB1 keeps its existing representation. The packed suffix and the output
from `ir-dump` use LF. External files cannot be silently dropped when
packing. See [the complete example](frontend.md#try-the-complete-path)
and [round-trip and corruption checks](../tests/frontend.py).

## Calling a Gyeol buffer function

Pass the text entry first. For an example run the following commands from
`native`, using the compiler for your host.

```sh
./build/gyeol-linux-x64 dev check-many examples/ir-call.gir examples/pcm_double.gy
./build/gyeol-linux-x64 dev build-many -o build/ir-call examples/ir-call.gir examples/pcm_double.gy
./build/ir-call 18
```

The result is 42. In `call i64 6 pcm_double 2 3 1`, value 3 is a live
region handle and value 1 is the number of bytes. Value 6 receives the
function status. A stale handle traps with R007. A count beyond the region
or a non-multiple of the element size returns failure and leaves the data
untouched. The source file and span on the call travel with the diagnostic.
Use ordinary numeric targets for local calls. The [scalar caller](../examples/ir-affine.gir) also passes word arguments
by position to an ordinary contracted i64 function. The adapter also
supports [mixed i64 and f64 parameters and results](../tests/scalar_mixed.py).
Supply each operand in declaration order using its exact GIR type.
The adapter maps integer and floating arguments into the two register
banks of the checked leaf. GIR1 has no f32 operand type. A scalar input
outside the declared range traps with R008 at the call. Both adapters reuse the
verified symbol. Other signatures and external linking of GIR entry
points are outside the current ABI. The [foreign function ABI](foreign.md) is
for hosted Gyeol modules. GIR calls can only use the adapters above.
