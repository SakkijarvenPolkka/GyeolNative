# External calls and callbacks

To call a checked Gyeol function from an external application, use the
[object export interface](kernel-abi.md#choose-the-caller-abi).

The compiler and seed still run without a C runtime. An application that
declares an external function acquires a dependency on its library. The
compiler reads the prototype and emits loader metadata without opening
that library. The operating system resolves it when the application
starts, even if the function is never called.

## One call

On a Linux x86-64 system with glibc, the following program prints its own
process ID.

~~~gy
@extern("libc.so.6","getpid") fn process_id()->i32;

@unsafe fn main()->i64 {
    return process_id();
}
~~~

For Windows x64, replace the first line with the following declaration.

~~~gy
@extern("KERNEL32.dll","GetCurrentProcessId") fn process_id()->u32;
~~~

The first string is an ASCII library basename. Its first and last
characters must be letters, digits or underscores. It may also contain
dots, hyphens and plus signs. The second string is an exact symbol name
and may additionally contain `?`, `@` and `$`. Paths, escape sequences
and empty names are rejected. Supply trusted libraries through the
platform's loader configuration. Basename checks cannot establish the
identity or safety of the code the OS loads.

The last name, `process_id`, belongs to the Gyeol module. It follows
ordinary lookup, type checking and left-to-right argument evaluation.
Calls require an unsafe context. A prototype ends in a semicolon.
`inspect` marks a declaration with `"form":"extern"` and a native
callback with `"form":"callback"`. Both carry `"unsafe":true`.

## Which target checks an import

An export can contain a foreign declaration even if no exported
function uses it. The [four export commands](kernel-abi.md#choose-the-caller-abi)
select the same scope for each declaration. Without an explicit target,
all four select System V on both hosts. With `main`, ordinary `check` and
`inspect` examine an application and default to the host. Without `main`,
a module of contracted exports follows the object rules.

For example, two libraries may both declare `foo` under separate Gyeol
names. Microsoft x64 permits that combination for two different DLLs.
The System V export rejects it with `S363` because both names resolve
in one symbol table. If the Gyeol declaration name is also duplicated,
the name error `S301` can occur first. Specify the same target when
checking and producing a file. See the [command matrix](../tests/export_cli_matrix.py)
for the implicit, explicit and multi-file cases.

## Signatures

The declaration must match the actual library ABI. Verify the calling
convention, argument count, widths, signedness, return type and lifetime
requirements against the library documentation.

| Declaration | Value used by Gyeol |
| --- | --- |
| `i64` | One 64-bit word |
| `i32`, `u32` | An i64 supplies the low 32 bits. Results sign-extend or zero-extend to i64. |
| `f64` | A binary64 value |
| `*T`, `*mut T` | A typed, unchecked address, with the same widths as [ordinary raw pointers](systems.md) |
| `unit` | No result |

The 32-bit spellings apply only at the import boundary. Structures,
variadic calls, vector arguments and callbacks that use floating point
are outside this ABI. `S363` rejects an invalid foreign declaration or
call. Unsupported operations in a callback can also produce `S362`.
`S360` diagnoses a missing unsafe boundary. Failure to find a library
or symbol at program startup is an OS loader error.

## Run the examples

Each example has a shared algorithm and one binding file per operating
system. From the `native` directory choose fresh output names and use
the binding file for the target.

~~~sh
./build/gyeol-linux-x64 dev build-many -o build/thread examples/ffi/thread.gy examples/ffi/thread-linux.gy
./build/thread
./build/gyeol-linux-x64 dev build-many -o build/udp examples/ffi/udp.gy examples/ffi/udp-linux.gy
./build/udp
~~~

~~~powershell
.\build\gyeol.exe dev build-many -o build\thread.exe examples\ffi\thread.gy examples\ffi\thread-windows.gy
.\build\thread.exe
.\build\gyeol.exe dev build-many -o build\udp.exe examples\ffi\udp.gy examples\ffi\udp-windows.gy
.\build\udp.exe
~~~

Both programs print `42`. The [worker](../examples/ffi/thread.gy)
receives a pointer to four words, sums the three payload words and
writes the result into the first word. Its caller waits for completion
before reading the result. The [socket example](../examples/ffi/udp.gy)
binds an IPv4 datagram socket to the loopback address with port zero,
asks the OS which port it received, sends three bytes to itself and
validates the reply. It closes the socket on success and on transfer
failure. It needs permission to use local UDP.

## Callbacks and lifetimes

An `@unsafe` function can pass `addr(worker)` to an imported API.
Declare `worker` with `@callback`, with i64 or raw pointer arguments
and a word, pointer or unit result. It has no captures. A callback
uses a private stack frame and the platform's native calling convention.
It can call another callback or a compatible import. It cannot call
ordinary application functions, allocate hosted storage, use I/O
intrinsics or touch the hosted activation chain. For scalar operations
it uses the same restricted backend as the [device targets](systems.md).
Calling it directly from hosted code is rejected.

Keep each owner alive until the foreign API and all workers have
finished using its address. Taking a raw address creates no lifetime
extension. The example accesses the owner after joining the worker.
Specify synchronization through the platform API. Passing overlapping
writable storage to concurrent workers can introduce a data race.
An unchecked pointer, an incorrect declaration, a foreign exception
crossing the boundary or excessive native recursion can terminate the
process. A callback does not use the hosted R004 guard. The compiler
cannot verify arbitrary imported code or handwritten instructions.

## Platform details

| | Linux x86-64 | Windows x64 |
| --- | --- | --- |
| Calling convention | System V AMD64 | Microsoft x64 |
| Integer arguments | RDI, RSI, RDX, RCX, R8, R9 | First four positions in RCX, RDX, R8, R9 |
| Floating arguments | XMM0 through XMM7, independently numbered | XMM0 through XMM3 by position |
| Further arguments | Consecutive stack words in source order | Consecutive words after 32 bytes of shadow space |
| Binding | ELF64 dynamic table and GLOB_DAT relocations | PE32+ import descriptors and name thunks |

The fixed outgoing frame supplies up to 1,008 bytes for stack arguments,
including Windows home space. In a callback the same area also holds
local values and temporaries. The compiler rejects a layout that cannot
fit. Scalar integer and pointer results use RAX. A double uses XMM0.

A Linux import selects `/lib64/ld-linux-x86-64.so.2`. The executable
lists each requested library once. ELF symbols are resolved in a shared
scope, so duplicate symbol declarations are rejected even across
libraries. Normal dynamic loader lookup and interposition rules apply.
A Windows import uses the DLL's case-insensitive name. Different DLLs
may export the same spelling. The application keeps its static tables
read-only and uses separate writable import slots. Neither host adds
a dynamic language runtime dependency to an ordinary program.

The imports are available only in hosted, untimed Gyeol applications.
No proof claim includes an ABI thunk, callback, operating system service
or external code. See [kernel exports](kernel-abi.md) for the opposite
direction, in which another language calls a verified Gyeol kernel.

## Independent checks

[Foreign call tests](../tests/foreign.py) read the actual loader
structures on both targets, reject altered symbol names, examine
multi-page tables and run the worker and socket examples.
[Standalone checks](../tests/runtime_deps.py) inspect the default
images separately.

The optional [ABI oracle](../tests/link_abi.py) compiles a small
[test library](../tests/abi_oracle.c) inside a temporary directory.
Run `python3 -I -B -S tests/link_abi.py` with a C compiler on PATH.
You can also pass `--zig` and a local Zig executable or use `--msvc`
in a Windows x64 developer shell.

A generated prototype fills the outgoing stack area. The library
weights each argument by its position. The driver checks 126 integer
arguments on Windows and 132 on Linux. The [import tests](../tests/foreign.py)
also require the first excess argument to fail without producing an
executable. Other cases mix 18 integers and doubles, test pointer
writes, and pass ten words to a callback twice. That callback calls
back into the library to sign-extend and zero-extend 32-bit values
on both sides of each target's register boundary.
These checks run only in the optional development tools.
