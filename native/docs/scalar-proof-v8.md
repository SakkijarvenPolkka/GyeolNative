# Signature-sized scalar proofs

Select the [v8 companion](scalar-proof-v8.json) for the whole module if
any native scalar export takes more arguments than the six integer
registers of System V AMD64. The threshold selects a calling sequence
and a wire format. There is no second arity cutoff. Smaller signatures
keep their previous layout, encoding and link symbols, even in v8 modules.
[Selection rules](scalar-proof-targets.md) apply to the whole module.

## Inputs and identity

There must be at least one argument. Every position N in declaration
order owns an inclusive range and is referenced as xN. Indices use decimal
digits without leading zeros. The order of range declarations in source
does not affect the argument order in the proof. The [v7 type and bit
encoding rules](scalar-proof-v7.md) apply to every position. The schema
checks structural fields. Both the companion tool and the independent
checker also validate the signature, positional indices, the binary32
bounds at each matching position, and the length and values of a polynomial
grid. One export can use one method and another a different method.

For wide signatures the link binding replaces the legacy bit mask with
the count followed by a presence word for each input. A present word is
followed immediately by the two signed bounds. Arithmetic proofs require
every position. A machine-only contract can be sparse. The postfix
encoding uses 65537 + N for an input, keeping the operator space,
immediate literals and extended literal marker disjoint. Narrow signatures
retain their original input encodings. As in earlier profiles, authenticate
the manifest separately if the identity of the requested claim matters.

## Executed bytes

The shared arithmetic leaf consumes integers from RDI, RSI, RDX, RCX,
R8 and R9, and both floating types from XMM0 through XMM7 in an independent
sequence. Arguments that do not fit their own bank occupy successive
eight-byte slots in declaration order. The first slot starts at RSP + 8
at leaf entry. Each read uses base RSP, no index and a declared displacement.
A binary32 argument read uses four bytes. Other reads use eight. Slot zero
holds the return address and cannot supply an operand.

A private scratch frame changes these displacements by its exact size.
The compiler first tries register placement and recomputation. When both
fail, the allocator saves live words in reusable eight-byte slots. Each
decoder verifies the page probes, single allocation and matching restoration,
the first store before each reload and separation from the return address
and read-only incoming arguments. It checks the measured high-water mark
and store count against `stackBytes` and `spills`. COFF uses separate,
ordered unwind records for allocating leaves and entry adapters. For long
probe sequences the protected range starts at the stack adjustment.
Before that instruction the return address is still at RSP.

A wide leaf first preserves the incoming floating registers in XMM8
through XMM15, then reads their low lanes as needed. This leaves the
arithmetic and temporary registers independent of the number of parameters.
The result is returned in RAX or the low lane of XMM0. Windows uses a
checked [adapter and unwind record](kernel-abi.md#microsoft-x64-entry-and-unwind-records).
The compiler and the standalone replay tool each reconstruct the locations
from the declared types. Always provide the object to check the physical
symbols, adapter, unwind entries and code bytes.

## Reproduction

From the native directory on a Linux host with the rebuilt tools, use a
fresh output directory.

```sh
python3 -IBS bootstrap/scalar_proof.py emit --dev examples/scalar_stack.gy \
  --compiler build/gyeol-linux-x64 --target linux-x64 -o build/wide
(cd build/wide && ../gyeol-verify proof.json --object object.bin --manifest manifest.json)
python3 -IBS tests/scalar_stack.py --gcc
python3 -IBS tests/scalar_stack_adapter.py --gcc
```

The example mixes both register banks and two stack positions. The tests
also change a load in the object and the reported bytes together. A matching
byte interval still fails if it names a return address, a misaligned or
absent slot, an incorrect width, or an unauthorized instruction.

The source, code, frame, unwind encoding, register pressure, input file
sizes and proof work still have finite bounds. Incomplete checks fail.
The incoming argument area belongs to the caller and is separate from
a leaf's own stack allocation. Callers must satisfy the selected ABI,
the ranges and the floating environment. Portable linked image checks
use [a separate verifier mode](scalar-portable.md).
