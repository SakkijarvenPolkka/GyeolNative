# Offline checks of linked scalar arithmetic

A verifier built from [verify_scalar.gy](../verify_scalar.gy) can now match an ordinary hosted program against a fresh trusted build, the native symbol map and the same module's checked scalar object. The existing [v1](scalar-proof-v1.md) and [v2](scalar-proof-v2.md) manifests remain optional for exhaustive and polynomial modules. For [symbolic arithmetic](scalar-symbolic.md) and [piecewise polynomial claims](scalar-pieces.md), provide the raw proof without a v1 or v2 manifest. This mode is an extension of arithmetic replay. The [observation checker](scalar-io.md) handles a different kind of evidence.

## Replay from source

Run from the native directory with a trusted compiler, a new working directory and the same inputs, compiler version, target and profile for each product.

~~~sh
cc=./build/gyeol-linux-x64
src=examples/scalar_proof.gy
target=linux-x64
mkdir build/new-replay
"$cc" build verify_scalar.gy -o build/new-replay/gyeol-verify
"$cc" check "$src" --target "$target" --json
"$cc" proof "$src" --target "$target" -o build/new-replay/proof.json
"$cc" object "$src" --target "$target" -o build/new-replay/claims.o
"$cc" inspect "$src" --target "$target" --symbols > build/new-replay/map.json
"$cc" build "$src" --target "$target" -o build/new-replay/program
"$cc" build "$src" --target "$target" -o build/new-replay/fresh
cd build/new-replay
./gyeol-verify proof.json --object claims.o --image program --reference fresh --symbols map.json > receipt.json
./gyeol-verify proof.json --object claims.o --image program --reference fresh --symbols map.json --certificate receipt.json
~~~

Check the exit status of each command. Substitute `windows-x64` and use native executables on Windows. Preserve the exact stdout bytes in a redirect, for example using the binary redirection supported in PowerShell 7.4. Keep the evidence together and use simple relative paths. When a trusted statement is available, include `--manifest manifest.json` in **both** verifier invocations. Never replace a receipt while checking it.

To exercise a fresh source with both targets through the independent test driver, run the following from the native directory. The destination must be new. The driver uses Python for test orchestration and cross-checks. The replay tool itself has no Python dependency.

~~~sh
python3 -I -B -S tests/scalar_image.py examples/scalar_proof.gy -o build/fresh-image-test
~~~

## What success covers

* In image mode the verifier requires all of `--object`, `--image`, `--reference` and `--symbols`. It never runs any of those files. It independently decodes and evaluates every listed arithmetic leaf using the normal scalar verifier. The existing exhaustive limit is 65,536 cases per export with one through four signed i64 inputs. Polynomial and piecewise replay allow one through three inputs. The piecewise profile requires complete coverage under one shared limit of 65,536 grid points. Its grid and number of pieces are independently derived from the declared formula and decoded instructions.
* The executable must equal the entire trusted reference byte for byte. The verifier checks the supported x64 PE32+ or static ELF64 image layout, then checks function and leaf ranges in the matching native inspection, the exact set of detached arithmetic leaves, their parameter types, lengths, methods and case counts, and the actual code bytes at the indicated offsets against the checked object. Unsupported images or mixed contracts are rejected.
* It recomputes instruction counts, including the final return and each comparison and conditional move. It counts explicit immediate loads, including repetitions. This restricted register-only decoder admits no branch or data-reading instructions. Consequently the verified leaf has zero referenced read-only bytes and no relocations. This conclusion applies only to these leaf instructions. Other program code can legitimately contain branches, tables, calls and allocations.
* On Windows the public COFF symbol names the ABI adapter. Its range, table and relocation metadata are checked. The matched arithmetic bytes live at the leaf offset, separately from the adapter. The ELF symbol names the arithmetic bytes directly.

## Certificate and trust boundary

The successful JSON document has `scope` equal to `scalar-image`, schema `gyeol.scalar-image` and version 1. The verifier emits the same canonical document on successful replay with `--certificate`. Comparison accepts no final newline, LF or CRLF. Other byte differences fail, including extra members or omitted fields. Input endpoints in `linked[].inputRanges` are inclusive signed decimal strings in parameter order. Intervals for file bytes are half open. The document records SHA-256 of the proof, object, image, trusted reference, exact map and optional manifest. COFF records the validated relocation table file interval, actual count, kind and targets per export. Arithmetic results and grid sizes are listed separately from physical measurements.

The caller supplies an independently trusted fresh build and the corresponding compiler symbol map. Different path strings alone cannot establish independent provenance. The certificate is unsigned. A matching digest cannot authenticate its issuer, the compiler, original source or the map. It does not prove control flow from the entry point to a particular leaf, enforce input preconditions in callers, prove adapter behavior or cover unrelated functions. An arithmetic claim can be true while the application returns a wrong answer.

For an extended scalar inspection, immediateLoads and rodataBytes must
either both match the decoded facts or both be absent in an earlier map.
A missing pair does not remove the physical checks on the proof and
object. A partial pair or disagreement is an image mismatch. For
standalone legacy arithmetic the compact proof with just scope and bytes
is still supported. Supplied instruction or effect counts must be exact.
See [decoded evidence](decoded-evidence.md) for the replay boundary.

Exit 0 means replay succeeded. Exit 1 covers mismatches including `image_mismatch` and `certificate_mismatch`. Exit 2 covers usage, unsupported profiles, budgets and file errors. Earlier arithmetic failures retain their original diagnostics. A missing optional input explicitly requested by the caller is an error. Neither portable plans nor floating-point or recursive claims are supported by this mode.
