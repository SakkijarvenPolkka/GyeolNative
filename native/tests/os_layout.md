# x64 C and UEFI layout checks

Run these commands from `native/` with a local compiler in `build/`.
Use `python` in place of `python3` on Windows. The default test uses the
checked-in C measurements and needs only Python and Gyeol.

~~~sh
python3 -I -B -S tests/os_layout.py
~~~

The default checks both EFI images through the Gyeol CLI. It runs the
header validator and page allocator in hosted drivers with input bytes
placed by the [C measurements](os_layout_x64.txt). The loader image
itself runs only in an emulator. To exercise both the ordinary boot
and the stale map key retry, run
`python3 -I -B -S tests/efi_pages.py --ovmf /path/to/OVMF` with QEMU
on PATH. Use `--share DIR` when QEMU needs its data files.

The test also compares the CLI's `inspect` output, executable `sizeof`,
`alignof` and `offsetof` queries and the loader's three declarations with
the C reference. It checks the middle row of a three-row buffer including
untouched padding, a short buffer, an equal-size field swap and incorrect
size and alignment assertions.

## Independent reference

[The C11 program](os_layout_oracle.c) emits one unindented row per type
with its name, size and alignment in bytes. Indented rows give a member
name, offset and width. A dash marks a gap or tail padding. The program
measures the holes without reading uninitialized bytes. To regenerate the
table separately from Gyeol, compile it in a fresh output slot and compare
stdout with `tests/os_layout_x64.txt`.

~~~sh
cc -std=c11 -O2 -Wall -Wextra -Werror tests/os_layout_oracle.c -o build/os-layout-ref
./build/os-layout-ref
~~~

Append one external check to the command. For a host executable, use
`--cc cc` or `--msvc` in an x64 developer shell. For a freestanding
x64 UEFI object, `--zig PATH` checks the same facts as C static assertions.
With `--edk2 DIR` both paths use `DIR/MdePkg/Include/Uefi.h` directly.
The tests do no network access. The snapshot was generated with GCC 16.2
and checked with Zig 0.14.1 against
[EDK II edk2-stable202502](https://github.com/tianocore/edk2/tree/fbe0805b2091393406952e84724188f8c1941837/MdePkg/Include).

~~~sh
python3 -I -B -S tests/os_layout.py --layout --cc gcc --edk2 /path/to/edk2
python3 -I -B -S tests/os_layout.py --layout --zig /path/to/zig --edk2 /path/to/edk2
~~~

The [system and boot services tables](https://uefi.org/specs/UEFI/2.11/04_EFI_System_Table.html)
measure 120 and 376 bytes. The loader uses prefixes ending after
`BootServices` and `ExitBootServices` at bytes 104 and 240 respectively.
The memory descriptor has a four-byte gap after `Type` and occupies 40
bytes. [GetMemoryMap](https://uefi.org/specs/UEFI/2.11/07_Services_Boot_Services.html)
supplies the actual stride. The fixtures step by 40, 48 and 64 bytes.

These checks cover storage widths and positions. The C reference also
includes nested members, arrays and function pointers. The Gyeol probes
use flat scalar storage and check the consumed table prefixes. They do
not establish a by-value calling convention or a function prototype.
