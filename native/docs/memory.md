# Gyeol module and memory model

[This application](../examples/byte_pipeline.gy) allocates bytes, passes
them through ordinary Gyeol functions and calls a verified kernel. The
same source also exports the kernel as an ELF symbol.

## Module

One UTF-8 .gy module has one declaration order, symbol table, call graph
and diagnostic coordinate system. An executable selects main. The object,
header and proof writers select the contracted functions from that table.
Ordinary functions in a mixed module must also type-check. Output choice
must never weaken a contract. Reject a module before publishing an artifact
if a requested property fails or cannot be checked.

A kernel has one verified byte range. Executable calls adapt the internal
argument registers to the kernel ABI. The adapter and the caller are outside
the measured range. Report this scope explicitly. The ELF symbol contains
the same bytes. Host-side comparisons inspect the actual PE and ELF code.

## Byte views

* A mutable byte slice is a bounded view of initialized bytes. In a Gyeol
  call it is passed by reference. Length is in bytes. The callee can read
  and write elements, and can pass the view to another synchronous callee.
  Returning a view, storing one in aggregates, and converting a number into
  an address are outside this safe profile.
* Each allocation belongs to the activation that made it. Initialization
  clears every byte. Views and collections share 32 MiB. Byte allocations
  grow down and vector/map allocations grow up. They cannot overlap.
  Views stay live through synchronous callees and their aliases.
* On a straight path, a block can recover a suffix of expired byte
  allocations. The validation pass records the last resolved use on each
  view declaration, including call arguments and indexed stores. A borrow
  keeps all possible earlier owners alive. A parent retains live views throughout
  a child. Anonymous argument storage can be reclaimed on return.
  Loop exits preserve any collection that can outlive the iteration.
  A member name or an unrelated declaration in another scope cannot extend
  a view's lifetime. Control flow can still delay reclamation. Two
  simultaneously live 3840 × 2160 × 4 views still exhaust space with
  R023. [The tests](../tests/unified.py) cover both reuse and retention.
* Check an index as an unsigned offset before forming the address. Reject
  negative indices, one-past-end reads and out-of-range byte values.
  Never silently truncate writes. Checked operations retain their original
  half-open UTF-8 byte spans, including generated code.
* A kernel accepts an exclusive mutable byte range for one call. The Gyeol
  caller proves the requested prefix fits the view before exposing its
  payload. The public System V entry accepts a pointer and a byte count.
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
  requires a separate unsafe boundary. These are future ABI decisions.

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
5. Before adding a high-level frontend, run a small parser and emitter that
   pass a shared byte buffer between functions. Verify that a failed lower
   operation maps to the original file and byte interval. No privileged
   compiler-only memory services are allowed in that consumer.

## Contracts on ordinary integer functions

A contract describes a function's observable result and the cost of the
emitted symbol separately. The body is an ordinary `let` / `return` block.
Only the pure, straight-line integer subset is eligible for this
profile. Never drop a call, a trap or a branch to make the body fit.

```gy
@spec { result: add(mul(x0, x1), x2) }
@machine_contract {
    target: x86_64 max_bytes: 32 max_stack: 0 max_branches: 0
    range0: 0 31 range1: 0 31 range2: 0 63
}
fn affine(value:i64, factor:i64, bias:i64)->i64 {
    let product = value * factor;
    return product + bias;
}
```

The contract names arguments by position. Each range is inclusive and its endpoints must fit -32768 through 65535. With
`@spec`, all arguments require bounds and their Cartesian product must fit
65,536 cases. Out-of-domain inputs are rejected at ordinary Gyeol call
sites. External callers must satisfy the declaration. GYEOL_DEBUG enables
the generated header's checks. The structural contract covers the exported
body, including RET, and excludes both caller-side checks and ABI adapters.
The compiler must decode the completed bytes before evaluating the cases.
Removing a reference formula alone must preserve the generated instructions.
A counterexample contains the input tuple, expected and actual values.
Unsupported instructions or domains cannot produce an exhaustive result.

## What to inspect

`inspect` locates the symbol and identifies the file in which to interpret
its half-open byte interval. With `main`, use the executable for the same
host. Without `main`, use the ELF object. The reported machine proof covers
the symbol. The arithmetic evidence identifies the bounded input domain.
A loop proof covers each supported vector and tail path independently.
Neither report measures elapsed time. A client that needs timing must
measure a complete call with its own workload.
