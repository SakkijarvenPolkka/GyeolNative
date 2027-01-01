# Local incremental builds

Use the full native compiler on Windows or Linux. Add `--incremental FILE`
to `build`, `build-many` or `rebuild`. Use a new output path by default.
On `build` and `build-many`, add either `--force` or `--overwrite` once
to replace a previous output on success, including a cache hit.
Use a new path on `rebuild`. Name a private cache file in an existing writable directory.
The compiler reads the usual source files on every invocation.

Run these commands from `native/` after bootstrapping the compiler.

```powershell
.\build\gyeol.exe build examples\sum.gy -o build\first.exe --incremental build\sum.gic
.\build\gyeol.exe build examples\sum.gy -o build\next.exe --incremental build\sum.gic
.\build\next.exe 100
```

```sh
./build/gyeol-linux-x64 build examples/sum.gy -o build/first --incremental build/sum.gic
./build/gyeol-linux-x64 build examples/sum.gy -o build/next --incremental build/sum.gic
./build/next 100
```

The example prints `5050`. Omit the flag to force an ordinary build.
Include every module in the desired order on `build-many`. Moving
`--target`, `--incremental` or [`--jobs N`](parallel.md) with its value
preserves a matching snapshot. Changing only the job limit also preserves
the snapshot. The seed remains a
bootstrap tool. Use the full compiler for incremental self-rebuilds.

## What the response means

An opted-in success has an extra `incremental` object.

| Field | Meaning |
| --- | --- |
| `cache` | `written` published a new snapshot. `hit` reused the entire image. `bypass` produced the artifact without updating the cache. |
| `invalidated` | Number of functions invalidated by the dependency analysis, including callers. A cold indexed build starts with all functions invalid. |
| `reusedBodies` | Prior native body fragments copied during final resolution. |
| `reusedProofs` | Previously discharged arithmetic sweeps used after the current safety and budget checks. |

On a whole-image hit the counters stay at zero because no function pass ran.
A clean function may still require generation. A zero count alone says
nothing about the speed of a build.

## Invalidation and proof checks

* Cache identity covers the producing compiler itself, its fingerprint,
  the command, target, ordered paths and normalized options, every input byte in
  the joined source, file boundaries and BOM flags. Self-rebuilds also
  bind the source manifest and platform inputs. Output and cache names
  select destinations and have no effect on machine bytes. The output
  replacement option changes neither the key nor the cache write rules.
* A whole-image hit requires byte equality for the compiler and all the
  keyed inputs. Edits return through ordinary declaration collection.
  Signatures, imports, exported contracts, constants and structure layouts
  share one conservative dependency on the declaration text. Changing that
  text invalidates every function even when an edit would be harmless.
* Changes inside bodies are compared in source order, with the entry
  point located independently of its numeric ID. Resolved call edges,
  text effects, frame requirements, depth and instruction plans are
  checked again. Changes propagate through the reverse call graph to all
  callers, including inline consumers and recursive components.
* Changing shared frame storage or region services invalidates the module.
  On a transition into or out of recursion, the extended layout records
  inherited frame requirements for each function. Those facts let the
  compiler keep independent declarations and proof results. A compact
  guard without inherited frame data still invalidates the module. The
  compiler never copies a native body across a layout or guard transition.
* Local instruction decisions are stored in source order, independent of
  the hash buckets used to find them. A preceding edit may shift all
  absolute token positions without altering a later function's decisions.
* A counted loop with two local integer bounds can record its checked
  condition site, resume token and both slots. A match avoids invalidating
  unrelated callers. It never makes a loop body eligible for replay.
  Each edit still checks the complete body, emits the loop with current
  register assignments and propagates any change through the call graph.
  Separately evaluated ranges, view bounds, general predicates, calls
  inside the schedule and vectors keep their conservative barriers.
* The reusable fragments are closed scalar bodies with no further calls,
  relocations, trap sites or unknown plans. The compiler constructs
  parameter homes, checks the active layout and finishes each function
  through the normal backend. Unsupported fragments follow normal code
  generation. Cached bodies do not waive size limits.
* A prior arithmetic sweep requires identical contract and producer,
  matching verifier version, the same case count, a successful prior
  sweep and byte equality with the current decoded leaf. The current
  proof scheduler checks the current export's work allowance before reuse. A changed
  contract, failed proof or unsupported case keeps the ordinary diagnostics.
  Correctness comparisons use complete files, including headers and tables.

The verifier revision for scalar conditionals is 2. The snapshot format
remains GIC2. A different compiler or verifier cannot consume a previous
arithmetic sweep. The optional [scalar manifest](scalar-proof-v1.md)
is a separate format. A build never reads it as a cached proof.

## Cache ownership and failures

Treat the cache like a private executable and source archive. Use a
directory you control. It contains the compiler image, arguments,
manifests, source bytes, dependency records and executable. The format
is private to the compiler. Two rolling checksums detect
accidental damage. They cannot authenticate files supplied by others.

A missing file starts a fresh build. An unreadable or corrupt file
causes a full build. The compiler preserves unrecognized files and
reports `bypass`. Choose a fresh cache path to resume reuse. A valid
but stale generation is replaceable. Cache and artifact must have
separate paths, distinct from all inputs. The [executable](parallel.md#output)
is published first. A snapshot uses an exclusive temporary sibling in
the cache directory. Multiple writers can safely populate
one cache with different artifacts. The next reader checks whichever
complete generation it opened. Only one writer can create a new output
name. Serialize replacements of an existing output.

On Windows a reader may keep its current generation open during replacement
if it shares delete and the filesystem supports the extended rename operation.
The compiler checks the existing name's delete access and sharing before
publishing a new generation. The writer closes before the name changes.
A second handle pins the new file for the rename and admits readers
that share delete. Older systems use a normal rename. A sharing
violation leaves the previous generation intact and the build reports
`bypass` when its artifact succeeded.

A killed process can leave an unpublished sibling. Readers never scan
for these files. This scheme covers process interruption during writes
and makes no power-loss durability guarantee. Linux needs `renameat2`
for exclusive atomic publication.

## Snapshot size and memory

GIC2 keeps signed 64-bit byte lengths and offsets. The compiler checks
the header against the length of the opened file. It pins that handle
and scans the file in windows, retaining two rolling checksum states per
boundary. Before using a window again, it checks a refill against the
saved states. The first window also checks the header words outside the
checksum. A name replacement leaves the opened generation unchanged.
A pre-existing checksum mismatch discards the private file and starts
a normal build with `bypass`, keeping the damaged generation unchanged.
A failed refill, or a checksum mismatch accompanied by a change reported
on the open handle, stops publication with S501.
The checksums detect accidental damage and do not authenticate a cache.

For a snapshot of N bytes, the reader chooses a power of two W that holds
the fixed header and at least 16 × ceil(N/W) bytes of checkpoints. Starting
from the smallest such W keeps the file window and index together at
O(sqrt(N)) bytes. Its private allocation is W + 112 + 16 × ceil(N/W)
bytes. Linux uses positioned reads. Each Windows reader seeks on its
own synchronous handle. The compiler streams a whole-image hit from
checked slices into the normal exclusive output. For a parallel edit the
controller freezes only approved bodies into sparse pages before scheduling
workers. Neither host gives workers a contiguous snapshot.

The reader checks the producing executable including its overlay against
a separately opened handle while computing the rolling checksums. A change
to the opened snapshot or an unavailable status hint causes a fresh byte
comparison. File status alone cannot authorize a hit.

After the producer comparison, the reader extends its checksum frontier as
the compiler requests further data. Skipped graph bytes participate in the
same uninterrupted scan. Backward reads require a match with the recorded
window checkpoints. On an edit, the compiler completes both checks before
licensing graph reuse or snapshot replacement.

When the complete key and inputs agree, the compiler writes artifact bytes
to an anonymous Linux file or a delete-pending Windows file during this
same scan. Only a successful comparison of both final states permits the
link or rename. This removes a second full read of the artifact. Strict
integrity still costs one linear pass over the generation and the producer,
plus source reads and boundary refills. There is no metadata-only shortcut.

The writer uses a directory of zeroed pages for the generated header,
file boundaries and graph. The page width and directory follow the same
size rule as the reader, applied to the generated byte count. The compiler
itself occupies one read window of size determined by the producer length.
Arguments, manifest, source and executable are written from their existing
views. The writer folds the same GIC2 checksums in file order and carries
up to seven bytes between spans. It rewinds the exclusive temporary handle
to finalize the header before closing and renaming. No step requires a
contiguous copy of the producer, the snapshot or its prefix.

The practical limits include signed file offsets, address space, available
memory for the compiler's original inputs, generated metadata and output,
and disk space for both generations until publication completes. On Linux
the compiler checks the file size limit before writing a snapshot.
When only the executable fits, the build reports `bypass` and preserves
the prior cache. An allocation failure during optional cache generation
also leaves the successfully built executable intact. Ordinary builds
reserve none of these snapshot buffers.

## Differential tests

On Linux, run `python3 -IBS tests/incremental_stream.py` to measure a
working address-space quota and replay an executable and snapshot that
both exceed it. This test also covers a cross-window metadata word,
high-offset proof and body reuse, and damage near the end of the file.
It then creates a private producer with a file overlay larger than the
entire address quota. It checks cold publication, reuse, producer changes
and corruption under the quota. On systems with Linux task I/O accounting
it measures bytes read during producer-heavy and artifact-heavy hits,
including page-cache reads. The test also flips the last artifact byte
and verifies clean fallback or no publication under a tight quota.

Run `python -IBS tests/native_cache_replay.py --require-windows --large-data`
on a Windows x64 machine with a matching compiler. This checks a full
self-rebuild, executes the cache-produced compiler, tries a changed
cache and reads ranges across the 2 GiB and 4 GiB boundaries. The test
records the actual host and refuses Linux results with this option.

Run `python3 -I -B -S tests/incremental_wide.py` for a small snapshot
round trip. On a host with room for two full snapshots, the compiler copy
and working memory, run the large-file test separately. Select a local
filesystem that allows execution of temporary binaries.

```sh
python3 -I -B -S tests/incremental_wide.py --bits 31 32 --work build
```

The test appends trailing data to a private compiler copy. It checks real
snapshots above 2 GiB and 4 GiB without generating huge programs. The
test compares the entire emitted image to a fresh build, checks body and
proof reuse on an edit, changes an artifact byte at a high offset and
checks rejection of an overflowing file-boundary count.

For the two-file companion to the [Preview 41 comparison](parallel.md#compare-an-existing-program-before-and-after-a-patch),
run the following from `native/` with a private `build/` directory.

```sh
python3 -I -B -S tests/build_determinism_bounds.py --compiler build/gyeol-linux-x64 --reference /path/to/previous/gyeol-linux-x64 --observe-workers
```

Omit `--reference` for a single compiler. Omit `--observe-workers` when
the host cannot admit or count two workers. The report then leaves worker
counts unset. On Windows use `python` and the corresponding `gyeol.exe` paths.

The [test](../tests/build_determinism_bounds.py) makes private copies of
the affine function and a caller. It checks all 65,536 native answers in
order against Python arithmetic. A same-size caller edit reverses the bias
order while keeping the file timestamp, sum and frequency of every output
unchanged. Reverting must restore both program and snapshot bytes.

The test caps the reference at 1,024, the maximum over the original input
box. Moving only the bias range from 0–63 to 1–64 keeps the case count
and implementation fixed. Only the last input `[31, 31, 64]` exceeds the
cap. A cached build must reject that edit, a wrong multiplication and an
over-budget range, with the same diagnostics as a fresh build. It must
leave the last valid snapshot intact. Both hosted targets are built on
each run. Only host programs execute.

Run `python -I -B -S tests/incremental_g03.py` from `native/`. For the
longer audits, choose separate fresh output directories and run each
suite on its own. Adjust the compiler path for Windows.

```sh
python3 -I -B -S tests/incremental_g03_audit.py --compiler build/gyeol-linux-x64 --out build/race-audit --suite race
python3 -I -B -S tests/incremental_g03_audit.py --compiler build/gyeol-linux-x64 --out build/self-audit --suite self
python3 -I -B -S tests/incremental_loop_g03.py --compiler build/gyeol-linux-x64 --out build/loop-audit
python3 -I -B -S tests/incremental_spans_g03.py --compiler build/gyeol-linux-x64 --out build/self-spans
python3 -I -B -S tests/incremental_g03_audit.py --compiler build/gyeol-linux-x64 --out build/random-audit --suite random
python3 -I -B -S tests/incremental_g03_audit.py --compiler build/gyeol-linux-x64 --out build/self-random-audit --suite self-random
```

The self-spans audit uses the optimized compiler to rebuild the Windows
target. It checks the source intervals of all ABI functions after binding
the maximum number of PE variables, compares a body edit with a clean
rebuild and verifies that an excess binding preserves the last snapshot.

The random suites each include 512 edits with a reproducible seed. The
application suite changes operations and constants across files. The
self-host suite permutes complete functions in a private compiler source
copy. Each step runs a new cache-off build and compares the complete
artifact or expected failure. Self-host permutations exercise broad
invalidation. The separate self-host policy edit exercises body reuse.
