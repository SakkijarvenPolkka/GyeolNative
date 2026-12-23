# GIR1 for generated x86-64 programs

GIR1 is an experimental input for executable programs. A text GIR1 entry
can call named .gy scalar and buffer functions through the same checked symbol used
for [ELF export](kernel-abi.md). The numeric record format remains unchanged.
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
  corresponding definition. A block has at most four typed parameters.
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
* A module has room for 512 blocks, 4,095 values and 4,095 operations.
  Each function needs an entry block. There is no additional function
  quota. The verifier intersects predecessor paths in the dominator
  tree and follows enclosing loop headers. It rejects unknown types,
  cross-function uses, unreachable blocks and unstructured back edges.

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
word in RAX. Floating values cross this private boundary as bits.
Recursive and mutually recursive calls use the same stack check. A local
call tests the current stack pointer against a floor derived from the
1 MiB image stack budget, reduced on Linux when half the inherited stack
limit is smaller. The guard leaves 64 KiB for the next frame and error
reporting. Exhaustion reports R004 at the call site. GIR1
emits whole-program PE or ELF executables and has no public C ABI.

## Calling a Gyeol buffer function

Pass the text entry first. For an example run the following commands from
`native`, using the compiler for your host.

```sh
./build/gyeol-linux-x64 check-many examples/ir-call.gir examples/pcm_double.gy
./build/gyeol-linux-x64 build-many -o build/ir-call examples/ir-call.gir examples/pcm_double.gy
./build/ir-call 18
```

The result is 42. In `call i64 6 pcm_double 2 3 1`, value 3 is a live
region handle and value 1 is the number of bytes. Value 6 receives the
function status. A stale handle traps with R007. A count beyond the region
or a non-multiple of the element size returns failure and leaves the data
untouched. The source file and span on the call travel with the diagnostic.
Use ordinary numeric targets for local calls. The [scalar caller](../examples/ir-affine.gir) also passes word arguments
by position to an ordinary contracted i64 function. A scalar input outside
the declared range traps with R008 at the call. Both adapters reuse the
verified symbol. Other signatures and external linking of GIR entry
points are outside the current ABI.
