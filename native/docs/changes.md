# Preview 35 · Page allocation after firmware exit

[The QEMU example](systems.md#taking-pages-after-exitbootservices-in-qemu)
uses the firmware's final memory map to allocate two distinct pages.
The same [allocator](../examples/device/pages.gy) runs in an ordinary
hosted program against synthetic maps. This release adds no syntax
or required runtime library.

## From firmware to the first two pages

Run the guest only in QEMU. It takes control of the virtual machine
and does not return to firmware. From `native` on Linux x86-64, install
the matching tools overlay and use QEMU with OVMF 4M firmware.

~~~sh
python3 -I -B -S tests/efi_pages.py --ovmf /usr/share/OVMF
~~~

Without `--ovmf` the same command builds the EFI image and checks the
allocator on the host. Tests cover unsorted and overlapping descriptors,
a map above 64 KiB, addresses at the x64 physical limit, invalid sizes,
cursor aliasing and exhaustion. With OVMF it also inspects the guest's
actual map and both addresses, including a second boot where the first
key is deliberately stale.

Keep one cursor and an immutable map on one CPU. Only conventional
memory without the runtime flag can supply a page. Reserved ranges
take priority. The demo assumes identity mapping. It has no free list
or hardware driver and makes no claim about physical machines.

## One instruction for a low 32-bit mask

A write to a 32-bit x86 register clears its upper half. In a scheduled
integer loop the compiler can use that property for either order of
`value & 0xffffffff`, including a write back to the same register.
The [tests](../tests/bits.py) exercise negative inputs, adjacent masks
and zero iterations. This operation is also used for unsigned 32-bit
[external results](foreign.md). No bitwise operator changed meaning.

## Check the calling convention independently

The [optional ABI test](foreign.md#independent-checks) exercises the
last available integer argument and callbacks that call out again.
The [scalar contract test](../tests/scalar_contract.py) checks the
executable result of a noncommutative function over all 25 input pairs.
It then changes temporary copies of the compiler. Swapping two argument
registers in the emitter alone fails verification. Making the same
mistake in the checker hides the error from the proof. The independent
caller detects the 20 unequal pairs. The original compiler must return
the correct result for every pair.

[Bootstrap from Preview 34](selfhost.md#release-transition-policy) ·
[Previous changes](https://github.com/SakkijarvenPolkka/GyeolNative/blob/v0.2.0-preview.34-dev/native/docs/changes.md)
