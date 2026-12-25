# Preview 34 · Windows x64 object export

A Windows application can link a checked Gyeol function directly.
The compiler writes the COFF object, header and evidence on either
Windows or Linux. This release adds no syntax or runtime dependency.

## Call a Gyeol function from Windows

From `native` in a Windows x64 developer shell, choose fresh output
names and run the following commands.

~~~powershell
.\build\gyeol.exe check --export examples\affine.gy --json --target windows-x64
.\build\gyeol.exe object examples\affine.gy -o build\affine.obj --target windows-x64
.\build\gyeol.exe header examples\affine.gy -o build\affine.h --target windows-x64
.\build\gyeol.exe proof examples\affine.gy -o build\affine.json --target windows-x64
~~~

Save this optional consumer as `build/caller.c`.

~~~c
#include <stdio.h>
#include "affine.h"

int main(void) {
    if (!gyeol_valid_affine(12, 3, 5)) return 1;
    printf("%lld\n", (long long)affine(12, 3, 5));
    return 0;
}
~~~

~~~powershell
cl.exe /nologo /O2 /std:c11 build\caller.c build\affine.obj /Fobuild\caller.obj /Febuild\caller.exe
.\build\caller.exe
~~~

The program prints `41`. Only the caller needs a C toolchain.
Use the same target option on all commands. The default and explicit
`--target linux-x64` select System V ELF64, even for a name ending in
`.obj`. The kernels archive pairs each Windows object with its own
header and proof under `win64/`. The root contains the ELF equivalents.

## Read the evidence

[The example](../examples/affine.gy) declares its reference expression
and input ranges separately from the implementation. The compiler
compares the decoded body with that expression for all 65,536 inputs.
Change `product + bias` to `product - bias` and the first counterexample
is `[0, 0, 1]`. The expected result is 1 and the actual result is −1.
A budget below the size of the body also fails with `S324`.

In a COFF report, `offset` and `hex` identify exactly the same leaf
instructions as the corresponding ELF report. The public Windows
symbol starts at `entryOffset` and occupies `adapterBytes`. The adapter
calls the leaf, adapting arguments and preserving Windows nonvolatile
registers. Its own stack and call are outside the leaf budget. The
[object checker](kernel-abi.md#microsoft-x64-entry-and-unwind-records)
validates the final transfer instructions, target, padding, relocation
tables and unwind records. Invalid layout stops publication with `S352`.

## Reproduce the checks

With the matching tools archive installed, run the portable suite on
either host. In a Windows x64 developer shell the second command links
and runs C and C++ consumers with MSVC. For Zig use `--zig PATH_TO_ZIG`.

~~~powershell
python -I -B -S tests/coff.py
python -I -B -S tests/coff.py --msvc
~~~

The [object suite](../tests/coff.py) compares targets, exercises short
and long symbol names, checks both sides of the 65,535 relocation
boundary and corrupts the final object before publication. The
[Windows caller](../tests/check_coff.c) covers signed and unsigned
words, one through four vector arguments and an in-place byte buffer.
It asks Windows to unwind seven entries at all six instruction
boundaries from entry through the completed prologue. The Windows
[image and PCM tests](../tests/link_kernels.py) also check the actual
linked instructions against the evidence.

[Bootstrap from Preview 33](selfhost.md#release-transition-policy) ·
[Previous changes](https://github.com/SakkijarvenPolkka/GyeolNative/blob/v0.2.0-preview.33-dev/native/docs/changes.md)
