# Gyeol module and memory model

[This application](../examples/byte_pipeline.gy) allocates bytes, passes
them through ordinary Gyeol functions and calls a verified kernel. The
same source also exports the kernel in either ELF64 or Windows COFF.

## Raw access

The [system targets and unsafe functions](systems.md) have a separate
memory boundary. A raw pointer represents an address in one word.
It carries a width and write permission in its static type, with no
runtime extent or ownership record. A call to `addr` on a named view
returns the data address at the start of that view. In an unsafe
function, the compiler keeps local byte allocations through their
ordinary scope, even after the last visible view use. An integer address
does not keep storage alive across scope exit or return.

Use naturally aligned live memory. Reading outside the object, writing
to immutable backing storage and concurrent conflicting accesses can
damage the process or the device. The checks below apply to typed
hosted operations. The program's machine proofs do not cover raw
operations or the contents of inline assembly.

For [imports and callbacks](foreign.md), keep each owner alive until
the foreign code has stopped using its address. Join a worker before
reading its writes. A callback uses its caller's native stack and has
no access to the application allocation cursors. Its code and the code
of imported functions are outside the proof boundary.

## Module

One UTF-8 .gy module has one declaration order, symbol table, call graph
and diagnostic coordinate system. An executable selects main. The object,
header and proof writers select the contracted functions from that table.
Ordinary functions in a mixed module must also type-check. Output choice
must never weaken a contract. Reject a module before publishing an artifact
if a requested property fails or cannot be checked.

A kernel has one verified byte range. Executable calls adapt the internal
argument registers to the kernel ABI. The adapter and the caller are outside
the measured range. The same bytes are present in ELF and COFF objects.
The Windows entry has [separate structural and unwind checks](kernel-abi.md#microsoft-x64-entry-and-unwind-records).
Host-side comparisons inspect the actual PE and ELF code.

## Partial slices on hosted targets

[This example](../examples/partial_slices.gy) writes the sum of two packet
bytes to one element of a fixed array. Build it from the native directory.

~~~sh
./build/gyeol-linux-x64 dev check examples/partial_slices.gy --json
./build/gyeol-linux-x64 dev build examples/partial_slices.gy -o build/partial
./build/partial
~~~

The program prints `42`. Only the exported addition has a machine proof.
At runtime `a[lo..hi]` checks both endpoints against the immediate parent
before deriving a pointer. The range includes `lo` and excludes `hi`.
Omit either endpoint to use zero or the parent length. The expression
`a[1..][..2]` selects elements 1 and 2. A range may be empty even at the
end. Negative, reversed or excessive bounds stop with R007.

For fixed arrays of `i64`, `bool`, `str`, `f32` or `f64`, slicing a `var` name
creates a writable view. Parentheses around the name preserve permission.
Other array values lend a read-only view.
A view uses two activation words for the element count and data address.
The element stride is four bytes for `f32` and eight for other scalars.
It can be passed to a synchronous helper or sliced again. A read-only
binding or parameter of type `[]i64` can accept `[]mut i64`. The reverse
conversion fails. Write through a named writable view, even if the
binding itself is a `let`. Neither kind can be reassigned, returned or
stored in an aggregate. Ordinary by-value array arguments retain their
contents across writes through a separate view of the same storage.
For example, `array_replace(a, i, f(a[..]))` reads the original contents
of `a` before calling `f`. The result uses that copy, even when `f`
writes through its parameter. After assigning the result back to `a`,
existing views of `a` see the updated elements.

An empty subrange keeps the permission of its immediate parent. Reading
or writing element zero of a writable empty view raises R007. An attempt
to write through a read-only view fails during compilation, even for an
empty range. Run `python3 -I -B -S tests/partial_slice_boundaries.py` to
exercise the nested bounds and access checks with a built host compiler.

Byte views use the same range syntax and the `byte_slice` service below.
Record arrays, raw addresses, resizable collections and freestanding
targets are outside this syntax.

## Byte views

* A mutable byte slice is a bounded view of initialized bytes. In a Gyeol
  call it is passed by reference. Length is in bytes. The callee can read
  and write elements, and can pass the view to another synchronous callee.
  Returning a view, storing one in aggregates, and converting a number into
  an address are outside this safe profile.
* `bytes(n)` clears every byte. `read_bytes(name)` initializes a mutable
  view with the complete file. `read_bytes_at(name, offset, count)`
  allocates just the selected byte range. All three allocate in the
  current activation.
  Byte storage and collection storage have separate cursors. A request
  that does not fit obtains another OS mapping. Existing storage stays
  in place. Rewinding a cursor releases newer blocks on the next request.
  A small initial mapping may be retained for reuse. Vector and map
  growth checks capacity arithmetic before multiplication (R022).
  Unrepresentable sizes and failed storage requests raise R023. Host
  memory pressure and OS overcommit policies still apply.
* `byte_slice(v, start, end)` requires `0 <= start <= end <= array_len(v)`.
  It borrows the half-open interval [start,end) without copying. Empty
  ranges include [length,length). A read-only input produces a read-only
  view. Writes through a mutable slice are visible to every alias. A
  nested slice uses its parent’s length and origin for both checks.
* A private descriptor holds the length, data pointer and previous arena
  cursor in three 8-byte words. Only roots pay for a payload, rounded up
  to eight bytes. Sizes and bounds use full machine words.
  Each live slice needs another 24 bytes. A root and its borrowed slices
  remain live until the final use that can observe them.
* On a straight path, a block can recover a suffix of expired byte
  allocations. The validation pass records the last resolved use on each
  view declaration, including call arguments and indexed stores. A borrow
  keeps all possible earlier owners alive. A parent retains live views throughout
  a child. Anonymous argument storage can be reclaimed on return.
  Loop exits preserve any collection that can outlive the iteration.
  A member name or an unrelated declaration in another scope cannot extend
  a view's lifetime. Control flow can still delay reclamation.
  [The tests](../tests/unified.py) cover both reuse and retention,
  including simultaneously live 3840 × 2160 × 4 views.
* Check an index as an unsigned offset before forming the address. Reject
  negative indices, one-past-end reads and out-of-range byte values.
  Never silently truncate writes. Checked operations retain their original
  half-open UTF-8 byte spans, including generated code.
* A kernel accepts an exclusive mutable byte range for one call. The Gyeol
  caller proves the requested prefix fits the view before exposing its
  payload. Each public entry accepts a pointer and a byte count.
  The external owner supplies valid storage. No ABI adapter can prove that
  an arbitrary external address is mapped. A zero-length call touches no
  memory. An invalid length must leave the buffer unchanged.
* Do not infer no-alias from two variable names. General Gyeol calls may
  alias. Exclusive access is local to the kernel invocation. Multi-buffer
  optimizations must either prove disjoint ranges, support overlapping
  ranges explicitly, or reject the call before writing.
* The first layout uses byte alignment for payload access. The descriptor
  header is private. Stable foreign record layouts require explicit offsets,
  size, alignment, endian order and padding. An unchecked foreign pointer
  requires an unsafe boundary. No hosted record has an implicit C layout.

### Reading a field from a hosted byte view

The [header example](../examples/layout_read.gy) reads `42` from bytes
4 through 7. The next field contains `99`. The compiler gets the offset
and the storage width from the [layout](systems.md#checking-an-external-memory-layout).

~~~gy
struct Header @layout(16,8) { tag:u8, flags:u16, length:u32, delta:i64 }

fn payload(data:[]u8)->i64 {
    return layout(Header,data).length;
}
~~~

On Linux and Windows x64 the expression evaluates a read-only or mutable
byte view once. It checks the entire padded size against the current view
and tests the starting address for the declared alignment before reading
any field. Even `.tag` requires 16 bytes and an 8-byte aligned start here.
Both failures use the existing R007 bounds trap at `layout`.

Reads use little-endian order. A [distinct field](distinct.md#value-records-and-byte-layouts)
returns its declared type and requires that same type for a store.
A plain field produces an `i64`. The underlying word preserves a signed
64-bit field or zero-extends a narrower unsigned field. Only the selected
bytes are read. Using `byte_slice` selects another start within a larger
buffer. An offset aligned within a parent is sufficient only if the parent
itself is aligned. The operation accepts ordinary live byte views in
hosted functions. It cannot create a pointer, retain a view, assign a field
or appear in a verified scalar body.

### Writing a fixed-layout field

On hosted x64 targets, pass a mutable byte view to `store_field`. The
[layout declaration](systems.md#checking-an-external-memory-layout)
supplies the field width and offset. The owner keeps the storage.

~~~gy
struct Header @layout(16,8) { tag:u8, flags:u16, length:u32, next:i64 }

fn update(packet:[]mut u8,n:i64)->unit {
    store_field(Header,length,byte_slice(packet,8,24),n);
}

fn main()->unit {
    let packet=bytes(24);
    update(packet,42);
    print(packet[12]);
}
~~~

The example prints `42`. The header starts eight bytes into the packet.
The little-endian store at offsets 12 through 15 preserves the
other fields and all padding. A read-only view, including a slice of a
packed constant, fails type checking with S305.

The target view is evaluated once. Its length must cover the whole
layout, including tail padding, and its actual data address must be a
multiple of the layout alignment. A failed check stops with R007 before
the value runs. The value expression then runs once. A negative or
oversized value for a `u8`, `u16` or `u32` field also stops with R007
before the store. An `i64` field accepts every signed 64-bit value.
Side effects of the expressions themselves remain visible.

This operation works on ordinary data buffers. It provides no volatile
or atomic access. [The tests](../tests/layout_store.py) compare complete
buffers and check that only contracted functions appear in a mixed
module's proof.

### Reading integer fields at byte offsets

Use the hosted [endian module](../stdlib/endian.gy) for ordinary byte
buffers. The [example](../examples/endian.gy) reads a big-endian field at
byte 1 of a constant record. It prints `42`. From `native/` on Linux, run

~~~sh
./build/gyeol-linux-x64 dev check-many examples/endian.gy stdlib/endian.gy --json
./build/gyeol-linux-x64 dev build-many -o build/endian examples/endian.gy stdlib/endian.gy
./build/endian
~~~

On Windows use `build/gyeol.exe` and a fresh `build/endian.exe` output.
Import the module with `import endian;`. Both operations return a
`Result`. Check `is_ok` before using `value_or`. Every i64 bit pattern,
including `-1`, is a valid eight-byte result.

* `endian.byteswap(value,width)` reverses the low `width` bytes. For
  example, swapping two bytes of `0x991234` yields `Ok(0x3412)`.
* `endian.read_unaligned(view,offset,width,big_endian)` reads the range
  `[offset,offset+width)` relative to the supplied view. The bytes
  `12 34` in hexadecimal yield `Ok(0x1234)` for `true` and
  `Ok(0x3412)` for `false`. The function accepts a mutable view as a
  read-only borrow and leaves the entire buffer intact.

Widths are byte counts. `endian.valid_width(width)` accepts 1, 2, 4 and
8. Narrow results are zero-extended. At width 8 the top bit carries the
i64 sign. Both operations reject any other width with `Err("width")`
first. A read then requires `0 <= offset <= array_len(view) - width`.
Subtracting the small width avoids overflow even at the largest i64
offset. A failed check returns `Err("bounds")` before indexing.

Each read uses ordinary byte indexing. There is no atomicity, ordering
or device-access guarantee. The module has no raw pointer interface or
contracted export. The single-file BMP example keeps its local little-endian
helpers because it must also build and export a kernel from one source file.

## Borrowing collections and builders

A local owns the descriptor for a vector, map or builder. An ordinary
function can borrow it for one synchronous call. The matching parameter
types are `vec[T]`, `map[K,T]` and `builder`. Add `mut` for permission to
update. Pass the owner's name or a direct collection member such as
`index.rows`. The caller retains ownership across a loan.

`vec[f32]` grows in units of four-byte values. Length and capacity count
elements. When the vector is full, each pair of elements occupies
one whole word. The existing word allocator copies these values and
adds one word containing the new element. The caller restores the
four-byte element count before the next source operation. A record
containing an `f32` still uses one word for that field.
A scalar `f32` map value and an ordinary argument or result likewise use
the low 32 bits of a word and clear the upper 32 bits.

~~~gy
fn record(names:mut vec[str], ids:mut map[str,i64], out:mut builder, name:str)->unit {
    ids[name]=vec_len(names);
    vec_push(names,name);
    append_join(out,",",name);
}
fn main()->unit {
    vec names:str;
    map ids:str,i64;
    builder out;
    record(names,ids,out,"blue");
    record(names,ids,out,"green");
    assert(ids[names[1]]==1);
    print(finish(out));
}
~~~

* Arguments evaluate once in source order. The loans begin on entry.
  Multiple readers can share a name. If a parameter writes, the same
  owner cannot also supply another argument in the same call (S334).
* A helper can lend the owner to another helper. It may narrow write
  permission to read access. It cannot grant write access it never had
  (S304). Element types and key types must match exactly.
* A borrowed owner cannot enter a return value, a field, an array or
  another collection. Retrieved elements and `finish(out)` are snapshots.
  Byte views have their own alias rules and cannot be collection elements.
* A mutation may grow storage or keep new text alive in the caller.
  Reclamation follows the resolved owner through loops and calls.
  Bind an index with effects to a local before updating a value.
  In `let i=f(); v[i]=v[i]+g();` the read checks the index before `g()`
  executes. The store checks it again in case the call removed the element.

[Owner tests](../tests/owners.py) exercise growth, reborrowing, recursion,
nested calls, writes inside loop conditions and rejected escapes.

## Returning collections and using owning records

An ordinary hosted function can transfer a private vector or map to its
caller. The result type includes the element type and, for a map, the key
type. A fresh call can initialize a binding or a field. A binding that
owns a collection allows operations such as `vec_push` but cannot be
rebound or copied to another binding.

~~~gy
struct Numbers { values:vec[i64], totals:map[str,i64] }
fn values()->vec[i64] {
    vec v:i64;
    vec_push(v,40);
    return v;
}
fn numbers()->Numbers {
    map counts:str,i64;
    counts["extra"]=2;
    return Numbers(values(),counts);
}
fn main()->i64 {
    var n=numbers();
    vec_push(n.values,n.totals["extra"]);
    return n.values[0]+n.values[1];
}
~~~

* An owning record has up to 16 scalar or collection fields. The payload
  stores a five-word descriptor inline for each collection, in declaration
  order. It has no explicit field offsets. Callers capture descriptors
  before the next call can reuse the callee's storage. Returning an owner
  retains its backing region, which can retain other allocations too.
* Construct an owning record directly in a binding or return. A local
  moved into a constructor becomes unusable, including in later constructor
  arguments. A binding may consume a local declared in its own block.
  A returning constructor may also consume an outer local. Other branches
  keep their own roots. A direct return can transfer an entire record or
  one collection member.
* Use `var` for writes through a record member, including mutable loans.
  Distinct members may be lent separately. A mutable loan excludes every
  other loan of that same member in the call. Owner parameters are always
  borrows, even with `mut`.
* Owning records cannot be function parameters, collection elements or
  array elements. Builders and views cannot transfer ownership this way.
  Whole-record rebinding, owner-field replacement, nonterminal partial
  moves and nested owners are unsupported.

The [index example](../examples/owner_returns_g74.gy) combines a vector of
records and a string-keyed map. The [transfer tests](../tests/owner_returns_g74.py)
cover retained values, argument order, conflicting loans and rejected copies.
When reporting multiple errors, the compiler discards moves made by a failed
declaration and [keeps earlier moves](../tests/owner_recovery_g74.py).

## Text and byte conversions

`bytes_text(view)` validates UTF-8 and copies the complete view, including
embedded zero bytes. Subsequent writes to the view leave the result intact.
Invalid UTF-8 raises R013. Read binary formats with `read_bytes` and decode
only the spans that have text semantics.

Dynamic text and builders grow in stable mappings with their own cursor.
Rewinding a temporary scope invalidates its text index entries. Up to eight
random-access indexes keep checkpoints every eight Unicode scalars. Their
storage grows on demand. A live result can keep earlier allocations alive.
A single string uses unsigned 32-bit byte and scalar lengths, so its UTF-8
encoding can occupy at most 4,294,967,295 bytes. R012 reports a length
overflow and R014 reports text storage exhaustion. Transient buffers,
snapshots and indexes can require more memory than the final text.

## Binary files and constant tables

`read_bytes(name)` preserves all byte values, including NUL and invalid
UTF-8. It uses the size of the opened regular file and checks for premature
EOF or extra data. A concurrent update of the same length can go undetected.

`read_bytes_at(name, offset, count)` opens the same kind of relative file.
The two signed 64-bit arguments count bytes from the beginning of the
file. The call reads exactly the half-open interval [offset, offset+count)
into a new mutable view. Modifying the view leaves the file unchanged.
Negative arguments, an offset past EOF, a count exceeding the remaining
file length or a short read raise R019. A zero-length read at EOF is
valid. Each call opens the path again, so separate calls can observe
different contents if another writer updates or replaces the file.

A small read can address a large data file without placing it inside
a PE image or reserving a file-sized byte buffer. For example, with a
file named `records.bin` in the working directory, this hosted program
writes the selected bytes to stdout.

~~~gy
fn main(offset:i64,count:i64)->unit {
    let part=read_bytes_at("records.bin",offset,count);
    write_bytes(part);
}
~~~

`write_bytes_new(name, view)` writes exactly the selected range and returns
`false` if the name already exists. An I/O error after creation can leave
a partial new file. Use a fresh destination for each run.

The text and byte APIs accept relative paths. Use slash or backslash as
a separator. Directories must already exist. A leading dot in a name is
valid, and `./` can prefix a component. Absolute and drive paths, parent
traversal, empty components, reserved DOS devices, leading or trailing
spaces, trailing dots and invalid Windows characters are rejected (R018).
The file system can impose additional length limits. Open each directory
relative to its predecessor and reject symlinks and Windows reparse
points during traversal. R019 covers open and transfer failures. Exclusive
creation reports an existing name, including an existing final link, as a
collision. These rules do not provide filesystem isolation.

`stdin_bytes()` consumes redirected input until EOF. It stages chunks,
allocates the exact returned size and releases the chunks as it copies.
Peak storage can approach twice the input size. Repeated reads after EOF
return empty views. Mixing it with either text reader raises R021.
`write_bytes(view)` writes exactly that range to stdout. No line ending
or character conversion is added. Timed builds reject these two calls,
line reads and file writes (S326) because they would run a warm-up.

`const WEIGHTS = [29,150,77];` stores i64 entries. The declaration
`const WEIGHTS: []u8 = [29,150,77];` packs one byte per entry and checks
0 through 255. Each immutable table stores its length in a word and
rounds its payload up to a word. Both forms accept character literals.
The compiler places tables and string literals together in read-only
pages after the program workspace. Equal decoded strings share a record.
A string has two 32-bit lengths, UTF-8 bytes and a 32-bit value per
Unicode scalar. The next record begins on a word boundary. The compiler
checks that the final pages stay within signed x86-64 displacement reach.
S407 and S408 report an unreachable literal or table. Available memory
and the combined source size can limit an input earlier.

By-value arrays hold at most 2,048 elements and 2,048 payload words.
A fixed `[f32;N]` has a length word and `ceil(N/2)` payload words.
The padding after an odd last element is inaccessible to a subscript.
Larger integer tables
support immutable bindings, indexing, length, summation and search.
A packed constant supplies a read-only byte view, including when sliced.
See [the BMP filter](../examples/bmp.gy) and [tests](../tests/binary.py).

## Calls and stack storage

The application runtime checks recursive calls and long call chains
against a stack floor. On Windows, count complete 64 KiB units from
the startup stack pointer down to the OS thread's lower bound. Rounding
the available space down absorbs small process startup variations, so
the same mutually recursive call reports the same trap site.
On Linux the guard allows half of the inherited stack limit to leave
space for startup data, with an 8 MiB fallback for an unavailable or
unlimited setting. A further 64 KiB is kept for system calls and errors.
R004 stops a call that would cross the floor. Depth therefore depends
on the host. The native bootstrap retains its own bounded word workspace.

A deep application or one whose measured requirements exceed the
direct workspace stride obtains extension storage lazily. The compiler
measures each function after lifetime analysis. Every active depth
owns its payload. The parent stores a link to the next slot. A sibling
can reuse a slot whose recorded capacity covers the new function. A
larger requirement grows the capacity geometrically and preserves the
link to any deeper slots. These high-water allocations remain until exit.

Aggregate snapshots and descriptors grow from the low end. Extra live
locals and staged call arguments grow from the high end. The compiler
checks that both frontiers fit the measured allocation and that signed
x86-64 displacements remain representable. A wide scalar call that needs
temporary native stack storage checks the actual available stack above
the diagnostic floor before probing each crossed page.
The text cursor is independent of the frame extension.
[Lifetime tests](../tests/lifetimes.py) and
[call tests](../tests/scale.py) exercise the boundaries.

The compiler propagates text allocation and frame requirements through
the call graph. A function that cannot allocate text needs no rewind for
its calls. A saved text cursor equal to the current cursor has no new
allocation to invalidate. When storage is released, cached UTF-8 offsets
for discarded strings must be evicted before addresses can be reused.
A guarded call with no transitive need for frame extensions can skip that
workspace service. Stack-limit checks remain independent. Functions
reachable from a recursive cycle or a deep chain retain their call
boundaries. On a checked `@tailrec` self call, forward each read-only
borrow by name in its original position. Only the integer and boolean
values can change. Mutable borrows cannot cross a tail transfer.

Within one indexed update the compiler can reuse a validated element
or map probe for the same stable key. It drops the saved location when
control flow or a possible mutation intervenes. Growth that rehashes a
map requires a fresh probe. Replacing a record can reuse storage while
all previously retrieved values remain independent snapshots. The
[regressions](../tests/call_effects.py) exercise resizes, key changes,
traps, deep calls and cache invalidation.

## Gates

1. Exercise the same source with check, build, object, header and proof.
   Compare extracted symbol bytes, results and rejection positions.
2. Write fill, copy, sum and search with ordinary branches and loops.
   Test aliases, unaligned lengths, zero, tails and overflow on both hosts.
3. Compile more than the previous file and function limits. Size tables
   from input resources and verify diagnostics near the last definition.
4. Preserve finite arithmetic checking only for its supported domain.
   Resource checks, dependency analysis, arithmetic, and timing are
   different claims. Never call sampling exhaustive.
5. Run the [frontend](../examples/frontend.gy) through translation, GIR
   verification and execution. Check original source intervals on failures.
   Its helpers use only public Gyeol features.

## Contracts on ordinary integer functions

A contract describes a function's observable result and the cost of the
emitted symbol separately. The paired profile below accepts pure integer
bindings and a final return. Standalone exhaustive scalar `@spec` also
accepts [conditional returns](kernel-abi.md) with one signed comparison
per test. Every reachable path must return. All arms undergo validation,
including arms outside the declared input domain.

```gy
@spec { range0: 0 31 range1: 0 31 range2: 0 63 result: add(mul(x0, x1), x2) }
@machine_contract {
    target: x86_64 max_bytes: 32 max_stack: 0 max_branches: 0
}
fn affine(value:i64, factor:i64, bias:i64)->i64 {
    let product = value * factor;
    return product + bias;
}
```

The contract names arguments by position. Each range is inclusive.
Put every scalar range before `result` in `@spec`. A following
`@machine_contract` can supply explicit machine limits. Omitting it
keeps the same decoder. A resource-only declaration can carry ranges.
Both endpoints and scalar formula literals can use the signed i64 range. All arguments need
bounds under `@spec`. The default switches to automatic proof selection above 65,536
tuples. A full sweep or [polynomial grid](kernel-abi.md#polynomial-scalar-proofs)
can be larger when the schedule fits its allowance. Out-of-domain inputs are rejected at ordinary Gyeol call
sites. External callers must satisfy the declaration. GYEOL_DEBUG enables
the generated header's checks. The structural contract covers the exported
body, including RET, and excludes both caller-side checks and ABI adapters.
The compiler must decode the completed bytes before evaluating the cases.
With the machine contract and ranges retained, removing a reference formula
must preserve the generated instructions.
The optional `max_instructions` counts every instruction through RET.
Signed `min` and `max` use a compare and a conditional move. The decoder
checks the operands and ordering and counts both instructions.
A counterexample contains the input tuple, expected and actual values.
Unsupported instructions or domains cannot produce an exhaustive result.

## What to inspect

With `main`, [inspect](editing.md#inspect-an-object-or-a-program) reports
half-open byte intervals in the chosen executable, defaulting to the host.
Without `main`, the default is `linux-x64` (ELF64, `sysv-amd64`) on both
hosts. Select `windows-x64` for COFF (`ms-x64`).

In an object, `machine.offsetBasis` is `"object"`. For an exported
function, `machine.body` and `machine.leaf` cover the same bytes, starting
at the proof report’s `offset`. The ELF symbol starts there. A COFF
symbol starts at `machine.entryOffset`, and its entry adapter occupies
`machine.adapterBytes` bytes. Private functions have null `body`, `leaf`
and `proof` and no adapter fields. Only exported COFF functions carry
the adapter fields.

The machine proof covers the body and excludes the adapter. The arithmetic evidence identifies the bounded input domain.
A loop proof covers each supported vector and tail path independently.
Neither report measures elapsed time. A client that needs timing must
measure a complete call with its own workload.
