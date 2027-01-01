# Distinct integers

The [sample](../examples/distinct.gy) models a disk request without accessing a device.
It prints 42. Interchanging the sector
and the buffer is an error at argument 3 even though both occupy one word.

~~~gy
distinct PhysAddr = i64;
distinct VirtAddr = i64;
distinct Sector = i64;
distinct Port = u16;

fn to_physical(v:VirtAddr, offset:i64)->PhysAddr {
    return PhysAddr(i64(v) + offset);
}
~~~

The example conversion assumes the caller supplied the correct mapping and
arithmetic bounds. A declared name cannot establish address validity, page
ownership, lifetime or access rights. Raw operations still need `@unsafe`.

## Type rules

* `distinct` is contextual at declaration scope. Use the same global naming
  and forward resolution as records across the ordered `.gy` inputs.
  Each name introduces one identity. A duplicate conflicts with records,
  other distinct declarations, functions and constants. Reject aliases
  to another distinct type. A module qualifier selects a function. It
  does not introduce a second type of the same spelling.
* Construct an i64-based value as `Sector(expression)` with exactly one
  i64 operand. Evaluate it once, preserving all 64 bits. Unwrap any
  distinct integer as `i64(value)`. Require an explicit unwrap and
  construction when changing identities, including in unsafe functions.
  There is no implicit lift of a literal, even zero.
* The four supported bases come from the existing storage-width reader.
  An unsigned base admits a single decimal or hex integer token in
  `0..2^width-1`, inclusive. For u8, u16 and u32 the maxima are 255,
  65535 and 4294967295. The value arrives zero-extended in a 64-bit word.
  A variable, parenthesized expression or computed integer cannot prove
  that range at compile time. No silent wrapping, masking or fallback to i64.
  An unsigned base only constrains construction.
* Infer the identity on an unannotated binding. Match exactly when
  assigning, passing arguments and returning. Permit `==` and `!=`
  between values of the same identity. Unwrap before ordering, arithmetic,
  bit operations, indexing, printing or forming a pointer. For example,
  `PhysAddr(virt)`, `Sector(3) == 3` and `ptr(*u8,pid)` all fail.
* Keep the existing entry, tail-call, callback, foreign function and
  scalar proof signatures. A raw pointer still names its storage width.
  Collection elements can be records that contain distinct fields.
  A distinct integer on its own is not a general-purpose collection
  element, scalar view element or layout name.

## Value records and byte layouts

~~~gy
struct Request { port:Port, size:Size }
struct Header @layout(8,4) { port:Port, size:Size }
distinct Port = u16;
distinct Size = u32;

fn main()->i64 {
    let r=Request(Port(80),Size(42));
    let bytes_out=bytes(sizeof(Header));
    store_field(Header,port,bytes_out,r.port);
    store_field(Header,size,bytes_out,r.size);
    let size:Size=layout(Header,bytes_out).size;
    return i64(size);
}
~~~

The result is 42. A `Request` has two eight-byte payload slots. In
`Header`, the port occupies bytes 0 and 1 and the size occupies bytes
4 through 7. Both forms require exactly the declared identity. A third
name with the same width cannot replace either argument. A field can
refer to a later declaration, including one in another input file.
Use [layout reads and writes](memory.md#writing-a-fixed-layout-field)
on hosted byte views. Their extent and alignment checks still apply.

## Freestanding code

~~~gy
distinct Offset = i64;
distinct Length = i64;
fn advance(at:Offset, n:Length)->Offset {
    return Offset(i64(at)+i64(n));
}
fn main(x:i64, y:i64)->i64 {
    return i64(advance(Offset(x),Length(y)));
}
~~~

Use `check` and `build` with `--target bare-x64`, `bare-arm64`,
`bare-rv64` or `uefi-x64`. The four targets support distinct words
in locals and function interfaces. The EFI entry still takes two
i64 arguments and returns i64. The example illustrates arithmetic and
must not be used as a firmware application. Static layout queries
preserve field widths. These targets have no hosted byte view runtime
or record-by-value ABI. See [calling conventions](systems.md).

## Hosted x64 kernels

~~~gy
distinct Level = u16;
@machine_contract {
    target: x86_64 max_bytes: 9 max_stack: 0 max_branches: 0
    allow_heap: false allow_calls: false allow_spill: false require_simd: true
}
fn reduce(a:[Level;8], b:[Level;8], c:[Level;8])->[Level;8] {
    kernel u16x8 { return sub_sat(sub_sat(a,b),c); }
}
fn main()->i64 {
    let lanes=reduce([Level(51);8],[Level(1);8],[Level(8);8]);
    return i64(lanes[0]);
}
~~~

The first lane is 42. The kernel operation still follows its physical
register profile. Its signature uses the same name in every argument
and result position.

| Profile | Source representation | Physical operation |
| --- | --- | --- |
| `kernel u16x8` | `[Level;8]`, base u16, u32 or i64 | Take each low 16 bits and return eight zero-extended lanes |
| `kernel u16x8` | `[Packed;2]`, base i64 | Pack two complete little-endian words in one vector |
| `kernel u32` | Two arguments and a result with base u32 or i64 | Take each low 32 bits and return a zero-extended word |
| Byte or word map | `data:*mut u8, n:Count` and result `Status` | Keep the checked mutable view, byte count and 0 or 1 status |

A packed pair needs a declared vector context. Write
`let v:[Packed;2]=[Packed(0),Packed(1)];` or supply the literal as
an argument or return value with that type. An untyped pair of integers
does not select the packed interpretation. A vector supports indexing
and value copies. It cannot be sliced into an untyped scalar view.

For maps, either the length or the status or both can use a distinct
integer. The length counts bytes, even for a signed word map. The
other positions retain `usize` and `i32` when unnamed. A length tag
never substitutes for the byte view. Out-of-range counts and partial
groups still return 1 without changing data. Unwrap a named status
before printing it.

`inspect --symbols` and `query` retain the declared types. Object
files, C headers and proofs retain the [physical ABI](kernel-abi.md).
The name check ends at the Gyeol call boundary. An external caller is
responsible for the arguments. These forms introduce no new SIMD
instructions, assembly contracts or scalar proof domains.

## Representation and checking

| Stage | Invariant |
| --- | --- |
| `lex.gy`, `records.gy`, `source.gy` | Reserve rows in source order and resolve record fields once integer bases are known. A pending record has a negative field count. Source starts and ends belong to one physical file. Both record forms require at least one field, so count zero identifies a distinct integer. Extent is the base width in bytes, alignment is zero and the existing name coordinates stay intact. Records, layouts and distinct declarations share a paged type table. Field storage grows with each declaration. |
| `symbols.gy`, `expression.gy`, `statements.gy` | Use `K_NOMINAL_BASE + row index` as the checked type. Kernel signatures keep source types separately from physical formals. The first four and extra formals share the same checks. Direct local reads, nested expressions and staged calls all reach `argument_fits`. The declaration identity survives return checking. |
| `records.gy`, `record_arrays.gy`, `builder.gy` | Distinguish nominal integers from value records. A named vector uses the nominal array tag and one payload word per element. It carries no per-element record header. |
| `expression.gy`, `ir.gy` | Conversion changes the semantic type of one evaluated operand. Hosted IR treats the outer cast as opaque. The freestanding IR records a word cast. The backend keeps its word in the original location without a wrapper, descriptor, tag or conversion call. Inlining and folding can be more conservative. Byte identity for a tested pair does not establish identical code in general. |

The zero-field discriminator depends on rejecting empty structs. Review it
before adding empty records. A second type table or an expanded arena is
unnecessary. The smaller seed reads ordinary compiler source.
Only the full compiler accepts the new application syntax.

## Diagnostics and durable interfaces

* `S305` includes the declared expected and actual names, symbol and
  one-based argument number where applicable. The half-open byte span
  covers the offending expression in the source file, including any BOM
  in the offset calculation. Preserve the existing names for ordinary
  types. `S307` handles arity. `S202` rejects an unsupported base.
  An out-of-range unsigned literal gives `S104`. Unsupported dynamic
  narrowing and an invalid unwrap give `S204` with a specific hint.
* `inspect` schema 1 adds `distinctTypes` only when needed. Each row has
  a dense index, name, base, fileIndex and span. Keep `structs` and its
  indices independent of interleaved declarations. Both reporters read
  the checked declaration through `query_node`. The serialized base uses
  the validated token. `query` retains the named parameter and result
  strings. Tools comparing interfaces must also compare the base from
  the full index. Row numbers are compilation-local, never public type IDs.
* Keep GIC2's compiler identity, input bytes and declaration comparison.
  A changed base must invalidate callers even when the numeric type row
  happens to stay unchanged. `IC_TYPE` is meaningful only together with
  the matched declarations. A bad edit must preserve the old cache and
  publish no output. Workers receive the existing checked arena.
* No new GIR1/GIB1 type code, foreign ABI, link-name rule, header type or
  proof schema. A producer that needs nominal interchange should retain
  the checked source and its index. Future binary interchange requires
  versioned type definitions and a reader that checks references before
  lowering. Arithmetic reports here cover only the exported plain i64
  helper, leaving the conversion and its caller outside the proof.

See [the type tests](../tests/distinct.py), [the boundary cases](../tests/distinct_edges.py) and [record, target and kernel checks](../tests/distinct_usage.py).
