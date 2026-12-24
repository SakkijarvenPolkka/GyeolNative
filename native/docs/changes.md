# Preview 32 · Running Gyeol without a process

[The same function](../examples/device/samples.gy) now runs as part of a
hosted program, as a callable block of machine code and on two virtual
boards. It reads four 16-bit sensor samples, writes their differences in
place and returns the sum. [Build and boot the examples](systems.md)
from a Linux or Windows compiler. A separate
[UEFI entry](../examples/device/efi.gy) checks a firmware table and
returns a status to the caller.

| Target | What starts it | What the compiler emits |
| --- | --- | --- |
| `bare-x64` | Long-mode caller or loader | Flat System V AMD64 code |
| `bare-arm64` | AArch64 caller or loader | Flat AAPCS64 code |
| `bare-rv64` | RV64IM caller or loader | Flat LP64 code |
| `uefi-x64` | UEFI firmware | EFI application with Microsoft x64 entry |

The three flat formats can use a caller's stack or an explicit
`@boot(stackTop)`. The compiler selects an entry stub from that
declaration. Board addresses, CPU setup and the decision to stop or
return live with the caller or the program. The integer backends use
the same checked functions, evaluate call arguments in source order and
preserve live results across nested calls. A partially recorded function
is rejected before publishing an image.

## Opting into machine access

Both hosted and device code support `@unsafe` functions, typed raw
pointers, `addr`, `ptr` and target-specific inline `asm`. A raw u16
store keeps the low 16 bits. Ordinary byte views still check their
bounds and the value supplied to a store. Reading arbitrary addresses
or executing a raw instruction can corrupt memory or stop the machine.
[Read the calling rules](systems.md#raw-memory-and-inline-assembly)
before using the new operations. They are outside the verified ranges
of `@spec` and `@machine_contract`.

## What was checked

[Hosted tests](../tests/raw.py) check width, offsets, aliasing, evaluation
order and failure cases. [Cross-target tests](../tests/freestanding.py)
inspect flat images and the EFI header and reject wrong instructions,
unsupported services and invalid entry declarations.
[Execution tests](../tests/boot.py) compare generated code with a separate
integer evaluator. On Linux x86-64 this includes a native System V
caller, two QEMU virt machines and x86-64 OVMF firmware. Each runs
340 cases. The two board examples also send byte 42 followed by a
newline. No physical board or firmware installation was tested.

The full process runtime, text, collections, floating point and verified
kernel exports remain on hosted x86-64. Bare targets use the integer and
pointer subset in [the target guide](systems.md#language-and-verification-boundary).
The compiler, seed and default applications still have no external
language runtime. Test and release tools remain optional.

Windows startup now rounds available stack space down before reserving
diagnostic space. This stabilizes R004 locations across processes with
different stack offsets. The [call tests](../tests/call_effects.py)
exercise mutual recursion repeatedly under both compilation profiles.

[Bootstrap from Preview 31](selfhost.md#release-transition-policy) ·
[Core migration and the upper language](frontend.md) ·
[Preview 31 measurements](https://github.com/SakkijarvenPolkka/GyeolNative/blob/v0.2.0-preview.31-dev/native/docs/changes.md#program-costs) ·
[Model trial](https://github.com/SakkijarvenPolkka/GyeolNative/blob/v0.2.0-preview.31-dev/native/docs/changes.md#model-trial)
