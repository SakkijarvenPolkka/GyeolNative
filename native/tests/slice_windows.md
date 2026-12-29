# Nested byte view checks

Run from `native/` with the full compiler in `build/`. Use a fresh output path.
The [Gyeol sample](slice_windows.gy) prints `4250` for the example below.

~~~sh
./build/gyeol-linux-x64 check tests/slice_windows.gy --json --target linux-x64
./build/gyeol-linux-x64 build tests/slice_windows.gy -o build/slice-smoke --target linux-x64
./build/slice-smoke 4096
python3 -I -B -S tests/slice_windows.py
~~~

On Windows use `build/gyeol.exe`, `windows-x64`, a fresh `.exe` destination
and Python 3. The [independent suite](slice_windows.py) takes an optional
`--compiler PATH` for a candidate. Run it separately on each host. Both
targets produce artifacts on either host. Only the native program runs.

## Reference and limits

Run `python3 -I -B -S tests/slice_windows.py --p41-baseline` on
`v0.2.0-preview.41-dev` (`cb0fdc167832beb471545b49284a84ed6cfe0274`).
This adds two historical rejection checks. The typed helper alone with a
scalar entry gets S362 at `byte_slice` on bare-x64, bare-arm64, bare-rv64
and uefi-x64. A local `[i64;3]` passed directly to `byte_slice` gets S305
on the host. Both checks require an absent output. Keep these expectations
separate from the candidate gate.

The ordinary hosted driver initializes `bytes(n)` from a local integer array
element by element. The sample also borrows a packed read-only byte table.
Direct slicing of a fixed local array and device execution remain open.

| Observation | Independent acceptance rule |
| --- | --- |
| Partial and empty views | For root lengths 0 through 5, enumerate all 252 ordered endpoint tuples with repetition. Add 15 unaligned cases around group and length boundaries through 257 bytes. Compare both lengths, a weighted read through an alias and every byte of the root with a Python memoryview model. |
| Child origin | For an eight-byte root, parent [2,7) and child [1,4), the observed sum must be 164. A valid call that uses the root as the parent gives 478. |
| Kernel extent | Record the full root before and after an oversized prefix, then again after the largest valid four-byte prefix. The first call returns 1 and leaves every byte unchanged. The second returns 0 and swaps lanes 0 and 2 only in complete groups. |
| Runtime bounds | Invalid child ranges, reads, writes and byte values exit with status 2, empty stdout and R007 at the mapped UTF-8 interval. Include empty endpoints, offsets within the owner but outside the parent, 32-bit wrap candidates and signed 64-bit extrema. |
| Permission and escape | For each rejection, compare the diagnostic code and half-open UTF-8 span across check, build, object, header and proof on both hosted targets. Reject permission gain, expired names, rebinding, return and field escape. Require every requested output to stay absent. |
| Retained view | After temporary parents, loop exits and another live allocation, the retained byte stays 37 and the later allocation reads 19. Run with 5, 4096 and 20000000 bytes. |

Only the existing `swap_components` kernel has a verified symbol. Compare the
ELF and COFF symbol bytes with the corresponding program leaf via `inspect`.
The host observations cover callers, alias behavior and runtime guards.
The kernel proof covers its own arithmetic and resources.
