# Hosted distinct integers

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
* Use distinct values in ordinary internal x64 functions and local variables.
  Keep the existing rules for entry points, tail-call signatures, FFI,
  callback signatures, exports and arithmetic contracts. Reject distinct
  fields, array/collection elements, pointees, layout queries and
  bare/UEFI programs. A module can still export a plain i64 helper.

## Representation and checking

| Stage | Invariant |
| --- | --- |
| `lex.gy`, `records.gy`, `source.gy` | Predeclare one bounded nominal row. Source starts and ends belong to one physical file. Both record forms require at least one field, so count zero identifies a distinct integer. Extent is the base width in bytes, alignment is zero and the existing name coordinates stay intact. The shared limit is 128 records, layouts and distinct declarations combined. |
| `symbols.gy`, `expression.gy`, `statements.gy` | Keep `K_NOMINAL_BASE + row index` as the checked type in the formal pair, result and local binding. The first four and extra formals share the same checks. Direct local reads, nested expressions and staged calls all reach `argument_fits`. The declaration identity survives return checking. |
| `records.gy`, `record_arrays.gy`, `builder.gy` | Exclude distinct rows from value records and array snapshots. A declared width of two never requests two words of payload. Scalar-array encoding and collection element descriptors have no new tags. |
| `expression.gy`, `ir.gy` | Conversion changes the semantic type of one evaluated operand. The existing IR coverage check treats the outer cast as opaque. The backend keeps its word in the original location without a wrapper, descriptor, tag or conversion call. Inlining and folding can be more conservative. Byte identity for a tested pair does not establish identical code in general. |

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

See [the type tests](../tests/distinct.py) and [the boundary cases](../tests/distinct_edges.py).
