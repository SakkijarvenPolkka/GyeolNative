# Preview 33 · Native library calls

[Call an external function or start a worker](foreign.md). The examples
share one implementation of each operation across Windows and Linux.
Their platform files declare the functions and handle platform-specific
setup and cleanup. The [worker](../examples/ffi/thread.gy) passes a
callback and a pointer to an OS thread. The [UDP round trip](../examples/ffi/udp.gy)
sends a packet containing both zero and 255 through a local socket.

## How the boundary works

* An `@extern` declaration gives a library basename, an exact symbol
  name and a typed signature. A call from an ordinary safe function
  fails with `S360`. Inside an unsafe function, arguments are evaluated
  once in source order and passed to the platform ABI.
* `@callback` emits a function for a native caller. Its local state
  stays on the calling thread's stack. It can call compatible imports
  and other callbacks. It has no access to the hosted allocation cursors.
* The [shared declaration table](../src/foreign.gy) groups imports by
  library. [Loader metadata](../src/imports.gy) is generated from this
  table. Programs without imports keep their existing dependency rules.
  Compiler builds and checks never execute a declared library.

## What was checked

[Loader tests](../tests/foreign.py) read PE and ELF images, check
interleaved declarations and exercise tables that span several pages.
The tests change an imported name in a copy and require rejection.
They also execute the examples on each host. The [ABI tests](../tests/link_abi.py)
compile a separate shared library and compare the two sides of a call
including mixed register and stack arguments, return values and a
callback into Gyeol. All external-language test code remains in the
optional tools archive.

The compiler cannot establish that a declaration matches an installed
library, or prove the effects of its code. Only the supported Gyeol
function bodies and kernel symbols are covered by machine contracts.
See [the memory model](memory.md) and [signature limits](foreign.md#signatures).
The bare targets, UEFI and GIR keep their existing calling conventions.

[Bootstrap from Preview 32](selfhost.md#release-transition-policy) ·
[Preview 32 changes](https://github.com/SakkijarvenPolkka/GyeolNative/blob/v0.2.0-preview.32-dev/native/docs/changes.md)
