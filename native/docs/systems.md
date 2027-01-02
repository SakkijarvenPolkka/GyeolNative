# Writing code for a board or firmware

The same compiler reads hosted and freestanding Gyeol. Choose the target
when checking the source and again when building it. The build machine
can run Windows x64 or Linux x64. There is no cross assembler or linker
to install.

For `build` and `build-many`, the host is the default target.
For hosted objects, headers and proofs, choose a
[caller ABI](kernel-abi.md#choose-the-caller-abi) with `linux-x64`
(the ELF64 default) or `windows-x64` (COFF).
For [standalone scalar arithmetic](bare-scalar.md), `check`,
`check --export` and `proof` also accept `--target bare-x64`.
This profile checks individual integer functions without generating
an image, object or header.
AArch64 and RV64IM are flat-image targets. They have no hosted compiler,
OS executable or relocatable object output here.

[Library calls and native callbacks](foreign.md) use the two hosted
x64 targets. Firmware and flat images do not use the hosted loader.

## Pick the entry convention

| Target | Artifact | Entry convention | Argument limit per function |
| --- | --- | --- | ---: |
| `linux-x64` | ELF64 program | Gyeol process entry | Hosted rules |
| `windows-x64` | PE32+ program | Gyeol process entry | Hosted rules |
| `bare-x64` | Flat x86-64 code | System V AMD64 | 6 words |
| `bare-arm64` | Flat AArch64 code | AAPCS64 integer registers | 8 words |
| `bare-rv64` | Flat RV64IM code | RISC-V LP64 integer registers | 8 words |
| `uefi-x64` | PE32+ EFI application | Microsoft x64 | 4 words |

The three flat formats contain little-endian, position-independent code.
They have no OS loader, dynamic imports, process startup, allocator or
standard streams. A caller can place the bytes in executable memory and
call offset zero in the indicated ABI. Supply a valid, aligned stack and
return address. Instruction addresses must satisfy the ISA alignment
rules. Flush instruction caches when required by the machine. Absolute
addresses written in the source still name exactly those addresses.

To enter directly from reset code or a loader, put `@boot(stackTop)` on
`fn main()->unit`. Supply a nonzero, 16-byte aligned top in writable RAM
with room to grow down. The entry stub sets the stack, calls main and
spins if it returns. The board owner sets the CPU mode, memory map and
privilege level, starts only the intended CPU, and handles interrupts.
In particular `bare-x64` requires long mode. A flat image alone cannot
start an x86 processor in real mode.

For `uefi-x64`, use `fn main(image:i64,system:i64)->i64`. The firmware
provides the image handle, system table and stack. Return an EFI status.
The image has the EFI application subsystem, a relocation directory and
no ordinary Windows imports. It is unsigned. The example reads the system
table, validates the header and returns to the firmware.

## Run one algorithm with and without an OS

[The shared source](../examples/device/samples.gy) replaces each 16-bit
reading by its absolute change from the previous reading, starting at
zero. The exercise passes 3, 10, 2 and 26. The four stored changes are
3, 7, 8 and 24, and their sum is 42.

From `native/`, choose fresh output paths. On Windows the same commands
work with `build/gyeol.exe`, a Windows executable suffix for the hosted
example, and the shell's own variable syntax.

~~~sh
cc=./build/gyeol-linux-x64
d=examples/device
"$cc" dev build-many -o build/samples "$d/samples.gy" "$d/host.gy"
./build/samples
"$cc" dev check-many "$d/samples.gy" "$d/raw.gy" --json --target bare-x64
"$cc" dev build-many -o build/samples.bin "$d/samples.gy" "$d/raw.gy" --target bare-x64
"$cc" dev check "$d/efi.gy" --json --target uefi-x64
"$cc" dev build "$d/efi.gy" -o build/BOOTX64.EFI --target uefi-x64
~~~

The hosted example prints `42`. The [callable entry](../examples/device/raw.gy)
takes a writable pointer and a signed length, mutates that many aligned
u16 elements and returns the sum. A pointer carries no length. The
caller has to supply a valid extent. Use the same two source files with
`bare-arm64` or `bare-rv64` for the corresponding calling convention.

### Checking an external memory layout

Use an `@layout` declaration for a fixed prefix supplied by a device or
firmware. A layout describes bytes. It has no allocation or length header.
A field can use `u8`, `u16`, `u32`, `i64` or a [distinct integer](distinct.md#freestanding-code)
with one of these bases. A distinct field has the same storage width and
alignment as its base. Freestanding locals and function parameters
carry that identity as a word. The entry ABI and raw pointer rules
remain unchanged.

~~~gy
struct Header @layout(16,8) { tag:u8, flags:u16, length:u32, next:i64 }
const lengthOffset=offsetof(Header,length);

@unsafe fn read_length(base:i64,available:i64)->i64 {
    if base==0 || base%alignof(Header)!=0 || available<sizeof(Header) { return -1; }
    return ptr(*u32,base+lengthOffset)[0];
}
~~~

Here the compiler places the fields at bytes 0, 2, 4 and 8. Every field
starts at a multiple of its width. The largest width determines alignment
and the final size includes tail padding. A field may use `@offset(N)` to
skip unused space, with the same alignment and declaration order checks.
The pair in `@layout(16,8)` asserts the calculated size and alignment.
Omit it to infer both and run `inspect FILE --json` to see the byte counts
under `structs`. The [layout tests](../tests/struct_layout.py) also
exercise fields in a later source file and validate the generated code.

All three queries produce integer constants. Ordinary value records keep
their existing word slots and constructors. Layouts cannot be constructed
or passed by value. The caller must still supply live, readable memory
with a valid extent and the correct byte order. The compiler cannot check
that a manually chosen pointer type matches a particular field.

### Layout constants for GNU as

Build the [standalone example](../examples/layout_constants.gy) from
`native/` with the current compiler. Use new relative output paths. This prototype
adds no compiler command or stable assembly interface.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" dev build-many -o build/layout-constants examples/layout_constants.gy \
    stdlib/text.gy stdlib/decimal.gy stdlib/json.gy
"$cc" inspect examples/device/pages.gy examples/device/efi-services.gy examples/device/efi-pages.gy --json |
    ./build/layout-constants -o build/pages.inc
~~~

Use `.include "build/pages.inc"` once in a GNU assembler source. For
example, `.quad GYEOL_OFFSET_EFIMEMORYDESCRIPTOR_PAGES` emits the byte
offset 24. The writer consumes a successful schema 1 inspection from
a trusted compiler. Pass all source files for one checkable application
or export module to `inspect`. A file of declarations alone can fail
that check. Keep the original `inspect` output. The writer cannot verify
that a report matches the source.

| Field of an inspected `@layout` | Symbol for `Header` above | Value |
| --- | --- | --- |
| `payloadBytes` | `GYEOL_SIZE_HEADER` | 16 |
| `alignmentBytes` | `GYEOL_ALIGN_HEADER` | 8 |
| `fields[].offsetBytes` for `length` | `GYEOL_OFFSET_HEADER_LENGTH` | 4 |

Each line is `.equiv SYMBOL, decimal` with LF termination. The writer
uppercases ASCII identifiers and sorts by symbol, omitting paths, source
positions and record indices. It skips value and owner records, which
lack `alignmentBytes`. An empty selection, invalid inspection status or
duplicate symbol stops the export before it creates a file. For example,
`A_B.c` and `A.B_c` both produce `GYEOL_OFFSET_A_B_C`. Existing files
are preserved.

The writer checks the reported field intervals in declaration order.
It accepts aligned holes, rejects overlaps or fields outside the payload,
and checks the largest storage width against alignment and tail padding.
Only external records can contain `u8`, `u16` or `u32`.
Missing alignment for such a row is an error. An all-`i64` layout with
its alignment removed can be indistinguishable from a value record.

On Linux x64 with GNU as and a C11 compiler, run
`python3 -I -B -S tests/layout_constants.py` from the checkout.
The [test](../tests/layout_constants.py) assembles the include and
compares it with independent [C declarations](../tests/layout_constants.c)
and a [Gyeol program](../tests/layout_constants.gy).
With GNU objcopy, run `python3 -I -B -S tests/layout_constants_matrix.py`
to check [all ordered width triples](../tests/layout_constants_matrix.py)
with and without an explicit gap, long names, full-width constants and
inconsistent reports.

### Reading a large data set on an EFI volume

[efi-files.gy](../examples/device/efi-files.gy) exposes an ordered list of
files as one read-only byte range. Code and metadata for the EFI image
remain subject to PE32+ field widths. Separate data files can span more than
4 GiB in total. A volume whose file system supports 64-bit lengths can
also supply a single large file. On FAT32, split the input into files of
at most 4,294,967,295 bytes each. The parts may have different sizes.

Build the [sample](../examples/device/efi-data.gy) and split an ordinary
input file into a fresh directory. The command below reads 31 bytes from
offset 7 across multiple small parts. Adjust the sizes for your input.

~~~sh
cc=./build/gyeol-linux-x64
d=examples/device
"$cc" dev build-many "$d/efi-services.gy" "$d/efi-files.gy" "$d/efi-data.gy" \
    --target uefi-x64 -o build/data.efi
python3 -IBS "$d/efi_pack.py" "$d/pages.gy" build/parts \
    --part-bytes 13 --offset 7 --length 31
python3 -IBS tests/efi_files.py
~~~

Use a dedicated test volume. Copy the contents of `build/parts` to its
root and start `data.efi` on that volume. The application returns
`EFI_SUCCESS` after checking the length and a sample byte sum. Keep the
files unchanged during each call. The sum is a demonstration of data
consumption and has no authentication property.

The [packing tool](../examples/device/efi_pack.py) takes an optional
`--part-bytes` argument, defaulting to the FAT32 file size limit. It
copies a block at a time. The sample's `DATA.IDX` begins with five
little-endian words of eight bytes each in this order.

1. Total byte length
2. Starting byte offset
3. Number of bytes to read
4. Number of parts
5. Sum of the requested bytes modulo 2⁶⁴

Each part contributes one NUL-terminated UTF-16LE basename following the
header. Use trusted inputs. The sample reserves space for the index, path
pointers and requested range. An application can choose a smaller window
and make repeated calls.

The reusable API uses [EFIAPI helpers](../examples/device/efi-services.gy)
and the UEFI Loaded Image, Simple File System and File protocols. It
operates before `ExitBootServices`.

1. Call `file_begin(image,system)` with the firmware entry parameters. A
   nonzero result owns a loader pool context and an open volume root.
2. Call `file_read_parts(ctx,names,count,request)`. Supply an aligned array
   of pointers to live CHAR16 paths and three aligned i64 request words
   holding offset, byte count and destination address. The caller provides
   distinct writable storage for the requested bytes. The API gets each
   size via `SetPosition` to EOF and `GetPosition`, checks the running sum,
   seeks to each intersection and resumes positive short reads. The return
   value is the total logical size, or −1 on failure. Discard the output on
   failure. Sizes and positions are nonnegative signed 64-bit values.
3. Release caller-owned allocations and call `file_end(ctx)` once. Only
   one request may use the context at a time.

[The test](../tests/efi_files.py) checks the resulting EFI image. On Linux
x86-64 it also uses a C compiler to link the emitted text unchanged at an
entry symbol. A [firmware model](../tests/efi_files.c) provides Microsoft
x64 ABI callbacks backed by real sparse files. It exercises high file
positions, part boundaries, truncated indices, input changes, short reads,
failed allocations and cleanup. This test does not boot firmware.

### Taking pages after ExitBootServices in QEMU

The [x64 QEMU image](../examples/device/efi-pages.gy) takes over the
virtual machine and never returns. Use it only in the emulator. It
asks `GetMemoryMap` for the required space. It allocates a loader pool
with one extra page for new descriptors and repeats the query if the
map grows again. Only version 1 descriptors are accepted. After a
successful read it calls `ExitBootServices` with that map's key. If the
key is stale, it refreshes the map in place and retries once. At this
stage a larger map stops the guest before any page is taken.
Calls through the firmware table use explicit x64 instruction
bytes, including the stack argument for `GetMemoryMap`.

After success, the [allocator](../examples/device/pages.gy) needs only
the immutable map, its byte length, the firmware stride and a separate
zero-initialized cursor word. Its layout checks a 40-byte descriptor prefix.
A firmware stride of 48 or 64 bytes still steps over the extra bytes.
Keep one cursor per map on a single CPU.
It scans for the next nonzero 4 KiB frame in ascending physical order,
using only `EfiConventionalMemory` without the runtime flag. Reserved
ranges win even on overlap. Zero signals exhaustion or malformed input.
The example does not free pages, replace page tables or reclaim loader
and boot services memory. It assumes the firmware's identity mappings.

~~~sh
cc=./build/gyeol-linux-x64
d=examples/device
"$cc" dev check-many "$d/pages.gy" "$d/efi-services.gy" "$d/efi-pages.gy" --json --target uefi-x64
"$cc" dev build-many -o build/pages.efi "$d/pages.gy" "$d/efi-services.gy" "$d/efi-pages.gy" --target uefi-x64
python3 -I -B -S tests/efi_pages.py
python3 -I -B -S tests/efi_pages.py --ovmf /usr/share/OVMF
~~~

The [test](../tests/efi_pages.py) compares the hosted build of the same
allocator against sets of eligible frames on synthetic maps. With
`--ovmf`, it also boots the EFI image on a single q35 CPU with 128 MiB.
Put `qemu-system-x86_64` on PATH and use `--share DIR` if QEMU needs its
data directory. The guest writes and reads two frames, sends their
addresses, descriptor stride and map to debugcon, then exits via
isa-debug-exit. A second boot deliberately invalidates the first key.
Each boot must return exit code 85 and both addresses must match the
independent calculation for that boot's final map.

### Booting the two QEMU virt examples

From `native/` on Linux, use one CPU with 128 MiB. The entry files
choose the RAM addresses, UART and shutdown mechanism for each board.
Build the images on either host. Only the boot commands need the
corresponding QEMU system emulator.

~~~sh
cc=./build/gyeol-linux-x64
d=examples/device
"$cc" dev check-many "$d/samples.gy" "$d/virt-rv64.gy" --json --target bare-rv64
"$cc" dev build-many -o build/rv.bin "$d/samples.gy" "$d/virt-rv64.gy" --target bare-rv64
qemu-system-riscv64 -machine virt -m 128M -bios none -nographic \
  -monitor none -serial stdio -net none \
  -device loader,file=build/rv.bin,addr=0x80000000,cpu-num=0,force-raw=on

"$cc" dev check-many "$d/samples.gy" "$d/virt-arm64.gy" --json --target bare-arm64
"$cc" dev build-many -o build/arm.bin "$d/samples.gy" "$d/virt-arm64.gy" --target bare-arm64
qemu-system-aarch64 -machine virt -cpu cortex-a57 -m 128M -nographic \
  -monitor none -serial stdio -net none \
  -device loader,file=build/arm.bin,addr=0x40200000,cpu-num=0,force-raw=on
~~~

On Windows, build the images from `native` in PowerShell.

~~~powershell
.\build\gyeol.exe dev check-many examples\device\samples.gy examples\device\virt-rv64.gy --json --target bare-rv64
.\build\gyeol.exe dev build-many -o build\rv.bin examples\device\samples.gy examples\device\virt-rv64.gy --target bare-rv64
.\build\gyeol.exe dev check-many examples\device\samples.gy examples\device\virt-arm64.gy --json --target bare-arm64
.\build\gyeol.exe dev build-many -o build\arm.bin examples\device\samples.gy examples\device\virt-arm64.gy --target bare-arm64
~~~

Each example transmits the single byte 42 (`*`) and a newline, then
requests shutdown. [RV64](../examples/device/virt-rv64.gy) uses the
virt UART and test device. [AArch64](../examples/device/virt-arm64.gy)
leaves space for the device tree and uses the PL011 and PSCI over HVC.
Check the board manual before adapting either example to real hardware.

## Raw memory and inline assembly

Mark the function `@unsafe` to use pointers, inline assembly or calls to
other unsafe functions. This requirement propagates through direct calls.
A hosted main using unsafe code must also opt in. The attribute does not
disable ordinary checks on byte views, owner borrows or indexed arrays.
For hosted source, `inspect` and `query` mark each unsafe declaration
with `"unsafe":true` so tooling can identify it without scanning text.

~~~gy
@unsafe fn main()->i64 {
    let storage=bytes(8);
    let samples=ptr(*mut u16,addr(storage));
    samples[1]=65537;
    return samples[1];
}
~~~

This hosted example returns 1. A raw store writes the low bits. The
index is a signed word scaled by the element width. A read through
`*u8`, `*u16` or `*u32` yields a zero-extended i64, and `*i64` preserves
the full word. The corresponding `*mut` types permit writes. `ptr` takes
an i64 bit pattern. `addr` accepts a named pointer or byte view and
returns the address of its data, including a slice's start offset.

The programmer is responsible for valid addresses, alignment, aliasing,
access permissions, initialization and storage lifetime. A cast can
discard all of that information. Never write to an immutable allocation,
return an address into released storage or let another CPU retain a
pointer past its lifetime. These accesses are ordinary loads and stores.
Raw reads and writes do not provide synchronization. Device registers
may require specific widths, barriers or privileged instructions.

An inline assembly expression evaluates two i64 inputs in order. It
returns the first register as an i64. The scratch registers start with
unspecified values. Instructions end in a semicolon.

| ISA selector | Inputs and result | Scratch | Example body |
| --- | --- | --- | --- |
| `x86_64` | rax, rcx → rax | r10, r11 | `add rax rcx;` |
| `aarch64` | x0, x1 → x0 | x9, x10 | `add x0 x0 x1;` |
| `riscv64` | a0, a1 → a0 | t0, t1 | `add a0 a0 a1;` |

~~~gy
@unsafe fn sum(a:i64,b:i64)->i64 {
    return asm(x86_64,a,b) { mov r10 rax; add r10 rcx; mov rax r10; };
}
~~~

All three targets accept `mov`, `add`, `sub`, `mul`, `and`, `or`, `xor`
and `nop`. The x86 form uses two operands. ARM and RISC-V arithmetic
uses a destination and two sources. Target instructions include x86
`pause` and `bswap`, AArch64 `dmb` and RISC-V `fence`. To encode other
instructions use `byte` on x86 or `word` on ARM and RISC-V. The compiler
checks the selector, syntax, named registers and literal widths. It does
not decode these arbitrary instructions. Preserve all other registers,
the ABI, stack, machine state and control flow on return. Raw operations
and their effects are outside the independent machine proofs.

## Image and instruction limits

The compiler measures the emitted code, including entry and return
sequences. Storage grows with the program within the linked address
span and the target's format and displacement limits. The optional boot stub counts toward
the image size. The EFI header and relocations are outside the code.
Images of at most 4 MiB with every function at most 64 KiB keep the
complete Preview 37 layout. Flat and EFI images already use the actual
code length, so larger images need no fixed slot or extra section.
The output buffer grows on demand. The compiler checks sizes and offsets
as signed 64-bit quantities before writing the existing instruction fields.
A small program keeps its original encodings. A branch still has to reach
its destination from the instruction that transfers control.

| Device transfer | Displacement in bytes | Origin |
| --- | --- | --- |
| AArch64 B and BL | −134,217,728 through 134,217,724, in steps of four | Address of B or BL |
| RV64 AUIPC and JALR | −2,147,483,648 through 2,147,481,596, in steps of four | Address of AUIPC |
| Flat x64 and EFI x64 rel32 | −2,147,483,648 through 2,147,483,647 | End of the displacement field |

The RV64 upper immediate must include the carry from the signed low
12 bits. On AArch64 and RV64 an inverted condition skips the existing
transfer sequence. A reference outside its range fails with S362.
AArch64 images larger than the reach of B can still work when each
individual edge fits. Stack frames keep their ABI alignment and x64
frame offsets must fit the signed instruction fields. The board owner
must still supply enough writable stack memory.

A flat image consists only of code, including any boot stub. The EFI
application counts the actual executable section before file padding.
It has a 1,024-byte file header and 512-byte file alignment. The
virtual image uses a 4 KiB header page, the code rounded up to pages
and a final relocation page. Flat file sizes use checked i64 arithmetic. The EFI address span, including
padding, data and constant tables when present, must fit the unsigned
32-bit size field. Individual branches and references must also fit
the target instruction encodings. S405 covers the code budget and S411 covers the
link layout. The flat targets have no separate constant or data section.

The [device boundary checks](../tests/device_bounds.py) run the compiler's
size calculations and reconstruct signed displacements from the emitted
words. Pass `--reference PATH` to compare against a previous compiler.
The [function tests](../tests/device_functions.py) measure real entry
and return code, then build functions below, at and above 64 and 128 KiB.
With a local Unicorn 2 directory, the optional [image test](../tests/device_span.py)
builds many reachable functions across the 4 and 64 MiB boundaries.
It includes exactly 4 MiB. The nearest size on each side is four bytes
away for AArch64 and RV64 and one byte away for x64. It executes calls
from the front of each image to its end and back.
Use one target and one boundary per invocation.

~~~sh
python3 -I -B -S tests/device_span.py --unicorn-dir "$UNICORN_DIR" --target bare-arm64 --mib 4 --reference "$P37"
python3 -I -B -S tests/device_span.py --unicorn-dir "$UNICORN_DIR" --target bare-rv64 --mib 64
~~~

## Language and verification boundary

Freestanding code supports i64, bool, raw pointers and unit results,
direct calls, integer operations, local bindings, branches, short-circuit
logic and loops. A bool passed at the boundary occupies a word containing
0 or 1. Integer overflow wraps, shift counts use the low six bits and
signed division of the minimum word by negative one wraps. Division by
zero causes a CPU exception. Recursion consumes the stack the caller
provided. There are no hosted R004 checks or other process diagnostics.

The device backends consume checked function IR. Instructions, values,
blocks and loop records grow by pages with the function. The parser's
ordinary code and expression limits still apply. A truncated body, unsupported
operation, invalid ABI or missing entry stops output. This release
does not lower hosted storage, text, file services, floating point,
GIR1, timed builds or verified kernel exports to these device targets.
Use [the hosted backend](backend.md) and [the contract ABI](kernel-abi.md)
for the scope of existing machine checks. S360 identifies the unsafe
boundary, S361 an invalid assembly block and S362 an unavailable device
operation or image.

The ordinary suite includes [hosted checks](../tests/raw.py) and
[cross-target tests](../tests/freestanding.py). The optional
[execution harness](../tests/boot.py) also runs generated code. On
Linux x86-64 with a system C compiler, QEMU system emulators for x86,
AArch64 and RISC-V, and OVMF 4M firmware, run

~~~sh
python3 -I -B -S tests/boot.py --ovmf /usr/share/OVMF
~~~

The harness uses an external caller for the x86-64 function and starts
three virtual machines for the firmware and two boards. The C compiler
and emulators are test tools only. The tests check arithmetic and control
flow against independent expected results. They cannot establish
correctness for physical hardware or arbitrary machine code.

## Firmware execution of the data application

Use a clean native x64 build on Linux. The C test double checks the
launcher ABI locally. The following two commands run independent tests.
The second requires QEMU x86-64 and OVMF 4M firmware, supplied on Ubuntu
by the `qemu-system-x86` and `ovmf` packages. Missing firmware or an
unavailable emulator fails the boot test.

~~~sh
python3 -IBS tests/efi_boot.py --model
python3 -IBS tests/efi_boot.py --ovmf /usr/share/OVMF
~~~

[The test launcher](../tests/efi_launcher.gy) runs only on new test
volumes prepared by [the runner](../tests/efi_boot.py). It reads a
fresh ticket, obtains the volume's device path and calls the firmware
LoadImage and StartImage services on the unchanged data application.
The ticket provides a random nonce and the media path. The host compares
the nonce and the returned status from QEMU's debug console with its own
expectation. The guest receives no expected status. A missing piece or
an in-range edit must fail. A change outside the requested range, a clean
multipart volume and a single file must succeed. The same executable runs
in all seven cases. Two cases reuse a 16 MiB prefix file in the ordered
index so the requested range straddles or starts beyond 4 GiB. The
suffix contains different bytes from the same offset in the prefix.
This exercises a large logical range on a small physical volume. Use `--seed` to vary the source data, file names, chunk
sizes and offsets. The model returns `firmwareBoot: false`. It checks the
child's code and launcher protocol calls with C callbacks and returns the
child status through a separate test entry.

The repository's **Native cache and firmware evidence** workflow rebuilds
from pinned RC1 executables, verifies convergence and runs native cache
replay on each host. Windows runs with `--require-windows --large-data`.
The Linux job also boots the two page allocator cases, including a stale
map key. Each job archives reports for its own runner and source commit.
A firmware validation result covers the tested virtual board only.
