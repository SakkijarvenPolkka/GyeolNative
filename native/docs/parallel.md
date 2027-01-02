# Parallel builds on x64

> For development in 0.2.0, use the explicit `dev` commands below. They do not issue a project certificate. The authenticated default path still requires the separate project policy and independent verifier. Historical commands describe the original comparison protocols.

The Linux and Windows compilers accept a positive decimal job limit on `dev build` or `dev build-many`. Keep `--jobs` and the count together.

```sh
build/gyeol-linux-x64 dev build --jobs 4 examples/affine.gy -o result
build/gyeol-linux-x64 dev build-many --jobs 2 -o program main.gy helpers.gy
build/gyeol.exe dev build --jobs 2 main.gy -o program.exe --target windows-x64
build/gyeol.exe dev build-many --jobs 4 -o program main.gy helpers.gy --target linux-x64
```

Add [`--incremental FILE`](incremental.md) before or after `--jobs N` to combine the two options. A whole-image hit launches no workers.

The default is one. The request must fit in a signed 64-bit integer. The actual worker count also depends on the number of functions, CPU affinity and available memory. The compiler checks resources before each round. A request that admits fewer than two workers takes the ordinary path before launch. Multiple builds have separate budgets. The operating system can impose tighter limits, particularly inside containers or nested Windows jobs.

## What runs in parallel

The coordinator owns input order, declarations, source diagnostics, type checking, contracts, proof, graph discovery, schedule selection and the final link. It partitions an optimized replay into contiguous intervals of function IDs. For each half of the worker ranks it chooses the closest feasible function boundary to the proportional byte extent measured in the preceding pass. Earlier IDs break ties and each range has at least one function. No worker opens a destination or cache file. Before parallel replay the controller collects eligible body bytes into sparse pages. This makes the cache contribution to the frozen state depend on the reusable code and its directory. A large cached image and the file reader stay outside the worker exchange.

The first independent round measures body lengths at an aligned origin. Each worker starts at the same local offset and keeps the module's function IDs. Only the coordinator builds the compact directory, using final offsets. The coordinator uses the ordinary prologue, epilogue, alignment, bounds and unwind code to assign final locations. It never publishes bytes from a provisional address. A checked machine section retains the serial measurement that records its absolute leaf range. Resolution includes both wrapper and leaf.

The resolving round uses the recorded entries and return targets. Each worker checks its final cursor. The coordinator waits for every worker and validates all completion records and byte extents before accepting the ordered results. The same relative branches, placement limits and target encodings apply for every job count. The existing size or expression-depth recovery still handles a typed optimizer rejection. A negative completion must agree with the sizing rejection before any recovery is attempted. Failed or incomplete workers stop the build with S501.

Single-function builds, passes without an independent optimized replay, growing per-function literal pools, UTF-8 cache discovery, foreign import tables, bare targets and compiler rebuilds keep the serial path. Query, proof, header and object commands keep their existing interfaces. A job request does not guarantee a speedup.

## Host isolation

Linux forks after checking the module. Each child owns a copy-on-write arena. A private coordinator plan identifies the exact process to reap. The shared mapping holds a launch word, output spans, lengths and completion records. Each child waits for the coordinator to record the process IDs before generating code. If a launch stops early, the coordinator releases the children it created, reaps them and rejects the incomplete round. A parent-death signal and a parent identity check cancel orphaned work. The memory budget accounts for free RAM, observed peak resident size and shared result space. On Linux with the standard cgroup v2 mount, the compiler also reads CPU, process and memory limits from the visible hierarchy, including its ancestors. It never writes controller settings. Hidden ancestors, custom mounts and concurrent claims can still impose lower limits. In that case a refused launch or failed worker aborts the build.

On Windows, each admitted worker runs a new instance of this compiler. The coordinator obtains the current executable path from Windows. The command line contains a fixed internal operation, a rank and two numeric mapping handles. An explicit handle list limits inheritance to the two anonymous sections. The normal program runner is separate. A worker never opens a source or image by name. It maps the checked core with copy-on-write access. A separate read-only view holds the source and the occupied indirect pages. Each worker copies and rebases sparse directory nodes in the same order used to serialize them. Dense and sparse leaf slots keep their read-only address until a store needs a private copy. The worker publishes the new slot only after allocation and copying succeed. A missing page is allocated as usual. Process exit releases the private pages. The core uses the same RIP-relative record address as Preview 37, including on the first bootstrap generation. A large resolved range reserves address space up to its measured end and commits only the owned pages.

The coordinator assigns the workers to a private Windows job at creation. Once it records the last process handle and ID, it publishes the worker count in the shared batch header. Workers can prepare their local views during launch. Each waits for the complete count before generating code. A partial launch leaves the batch closed. The only job handle closes on coordinator death, so Windows terminates the remaining workers even during a partial launch. Windows must support process attribute lists with job assignment at creation. A restriction on nested jobs or process creation can prevent launch. The coordinator checks the process exit status, process ID, rank, bounds, completion and any reported compiler rejection before merging in rank order. A failed launch or failed validation cannot enter the linker.

Each admission checks affinity, job quotas, physical memory, commit headroom and peak process commit. Windows keeps at least half the measured physical and commit headroom outside a batch's budget. It also honors tighter limits on process count, process commit and job commit. Reserve the coordinator section, plan, result span and frozen view once. The worker estimate covers the copy-on-write core, stack, compiler records, page rounding and the part of peak private commit outside the live leaf payload, including directories. Reserve that observed payload once more as a pool for first stores. The pool is an estimate. The kernel enforces the remaining private byte ceiling on all the workers in this batch together. Allocation or worker failure stops publication. A new batch gets a fresh admission decision.

For qualification, `tests/parallel_large.py --full` checks the published preflight before each compiler launch. The host needs at least 2,064 MiB available and Windows also needs 3,400 MiB of commit headroom. The script verifies the serial compiler and complete images against the pinned release receipt and captures actual child lifetimes. `tests/parallel_receipt.py --require-all` independently rejects partial results, smaller runs, missing concurrency, changed replies and mismatched artifacts. A requested count alone cannot qualify a build.

## Output

By default a competing destination is preserved. Only one successful writer can create the same name. The loser receives S503. A complete file can survive interruption after commit. Neither host promises directory durability across a power loss.

The Linux writer pins the destination directory, writes and syncs an anonymous inode and creates the public name in one exclusive link. The filesystem must support `O_TMPFILE` and linking that inode. On older kernels an unprivileged process may need `/proc/self/fd`. An unsupported filesystem can reject a build before publication.

The Windows writer creates an exclusive sibling with a `.tmp` suffix. It requests deletion before writing the payload, flushes the completed file and publishes it by handle with replacement disabled. A kill before the deletion request or between clearing it and the rename can leave an empty or fully written temporary file. A partial write never uses the requested name. The publishing handle shares read access only. Once the rename succeeds, a reader that shares write and delete access can open the complete image before the publisher closes its handle. Other writers and deleters remain excluded until close. The Windows test `python -I -B -S tests/publish_readers.py --compiler build/gyeol.exe` pauses a private compiler copy at the rename and compares it with a no-sharing control.

### Replacing an output

For `build` and `build-many`, both hosts write to the exact path after `-o`.
On Windows, omitting `--target` accepts a filename with no suffix or a
case-insensitive `.exe` suffix. Dots in parent directories and a leading
dot in the filename do not count. To use another suffix, specify the
target explicitly. For example, `--target windows-x64 -o sample.dat`
produces a Windows executable. Use `.exe` when you plan to launch it.
For a name starting with a dash, use a path such as `./--target`.
A bare option in that position is an argument error (S500).

To replace an existing regular output, pass either `--force` or `--overwrite` once to `build`, `build-many`, `object`, `header`, `proof`, `ir-pack` or `ir-dump`. Keep compiler rebuilds on new paths. Protect inputs and cache files by keeping their names separate from the output.

From `native/`, choose a fresh name for the first build and use the same name after editing the source.

```sh
./build/gyeol-linux-x64 dev build examples/sum.gy -o build/answer
./build/gyeol-linux-x64 dev build examples/sum.gy -o build/answer --overwrite
```

On Windows use `build/gyeol.exe` and an output such as `build/answer.exe`. A compile or write failure preserves the previous file. A successful replacement installs a complete new file with the usual output permissions. Its identity and metadata can change. A cache hit follows the same output rules.

The writer checks an existing destination's identity when reading inputs and again before replacement. Linux also needs access to `/proc/self/exe`. It links the completed inode under a separate name and renames it in the destination directory. Windows enables replacement for the final rename by handle. A sharing conflict can prevent the rename. Keep one writer per destination because another process can change the name between the last check and the rename. A name missing at the first check retains exclusive creation.

### Why an output was refused

On failure, read `code` first. An invalid option combination or invalid
CLI output form can stop at `S500`. When a file already exists and
replacement was not requested, the compiler keeps the compact
`{"ok":false,"code":"S503"}` response for compatibility. Use a new path.
With `--force` or `--overwrite`, even a concurrent creation after
the initial check reports a detailed refusal. In detailed records,
`S503` reports the first refusal in `outputReason` with a
human-readable `message`. Use the code for automation. A failed OS
operation also supplies its positive `win32` or `errno` value when
available. In that case, `outputStage` identifies the operation.
For instance, a Windows denial during `commit_output` means the final
rename failed. The OS may use error 5 for both permissions and an open
destination. The error code alone cannot distinguish these cases. A successful
identity check that discovers an input alias has no OS error.
The command exits with status 1.

| `outputStage` | What failed |
| --- | --- |
| `resolve_path`, `open_parent` | Resolve the destination or open its parent directory. |
| `inspect_file`, `recheck_identity` | Inspect file metadata or confirm the destination still names the same file. |
| `create_temporary`, `commit_output` | Create the temporary output or publish it under the final name. |

| `outputReason` | What to do |
| --- | --- |
| `destination_exists` | Choose a fresh path or request replacement once if appropriate. |
| `input_alias`, `compiler_alias`, `cache_alias` | Choose a different file. A hard link still identifies the protected file. |
| `directory`, `link`, `not_regular`, `read_only` | Use a writable regular output file. |
| `parent_not_found`, `parent_not_directory`, `invalid_path`, `path_too_long`, `link_loop` | Check each path component. The compiler does not create parent directories. |
| `access_denied`, `file_in_use`, `read_only_filesystem`, `no_space` | Check directory permissions, locks and storage. |
| `destination_changed`, `temporary_conflict` | Check for a concurrent writer and use independent output paths. |
| `inspection_failed`, `input_identity_failed`, `compiler_identity_failed`, `cache_identity_failed` | Verify that the compiler can inspect the named file and compare identities. |
| `parent_open_failed`, `path_resolution_failed`, `temporary_creation_failed`, `publication_failed` | Check the reported step and native error on that host. |

For example, in a fresh test directory containing a disposable `main.gy`,
`gyeol dev build main.gy -o main.gy --target linux-x64 --force`
reports `input_alias`. The explicit target keeps the example independent
of host-specific executable suffix checks. See the
[refusal tests](../tests/cli_output_reasons.py) for both spellings,
cache hits and file identity checks.

## Check parallel placement across 65,536 functions

The [large-module test](../tests/parallel_large.py) builds a tree of
70,000 reachable functions. Check both release generations. RC1 uses the
[released Preview 42 compiler](https://github.com/SakkijarvenPolkka/GyeolNative/releases/tag/v0.2.0-preview.42-dev)
as the serial reference. RC2 uses the unoptimized compiler built directly
by the fourth generation of the Gyeol seed. The Stream runtime changed
hosted image bytes even for serial builds. The test compares the complete
PE and ELF files within each generation at each job
limit from one through four, runs the native programs and checks four
answers using the binary path to each node. Use `--functions N` for a
different tree size. Start each run with an unused output directory.

The [G07 suite](../tests/parallel_codegen_g07.py) also compares diagnostics
byte for byte. The original RC1 harness retains its size rejection. In
the supplied RC2 harness the oversized body has a local serial control.
The 70,000-function test always uses the independent serial issuer.
The edit workload keeps the original Preview 38 reference for RC1 and
uses the independent seed-built compiler for RC2. Each run must pass.

From the native directory, run the bootstrap script after building the
compiler. Check out RC1 commit a3e2e4a4d34d2035a4d0306c9f21f74fa45ac6ca
under historical-rc1 at the repository root for its original tests. The
bootstrap script checks the release archive and both issuers by SHA-256, builds
four generations of each and requires the seed-built compiler to reproduce
the optimized compiler. Use a clean output directory for each replay.

~~~sh
python3 -I -B -S ../.github/scripts/rc2_bootstrap.py
python3 -I -B -S ../historical-rc1/native/tests/parallel_large.py --compiler build/compare/rc1 --reference /path/to/p42/gyeol-linux-x64 --out build/rc1-large
python3 -I -B -S tests/parallel_large.py --compiler build/gyeol-linux-x64 --reference build/compare/serial --out build/large
python3 -I -B -S ../historical-rc1/native/tests/parallel_codegen_g07.py --compiler build/compare/rc1 --reference /path/to/p42/gyeol-linux-x64 --out build/rc1-g07
python3 -I -B -S tests/parallel_codegen_g07.py --compiler build/gyeol-linux-x64 --reference build/compare/serial --out build/g07
~~~

~~~powershell
python -I -B -S ../.github/scripts/rc2_bootstrap.py
python -I -B -S ../historical-rc1/native/tests/parallel_large.py --compiler build/compare/rc1.exe --reference C:\p42\gyeol.exe --out build/rc1-large
python -I -B -S tests/parallel_large.py --compiler build/gyeol.exe --reference build/compare/serial.exe --out build/large
python -I -B -S ../historical-rc1/native/tests/parallel_codegen_g07.py --compiler build/compare/rc1.exe --reference C:\p42\gyeol.exe --out build/rc1-g07
python -I -B -S tests/parallel_codegen_g07.py --compiler build/gyeol.exe --reference build/compare/serial.exe --out build/g07
~~~

Both checks use the existing process observer. On Linux it needs
`strace`. G07 also needs GNU `objdump` on either host. Allow at least four
CPUs and enough memory and process slots for the coordinator and its
workers. A lower job count can still produce correct bytes on a busy
machine. It fails the strict observation check. Each round must contain
the requested number of distinct, successfully terminated workers with
a common live interval. This measures process lifetimes. It makes no
claim about speed or the number of cores busy at once.

### Observe completion order on balanced work

[parallel_balanced.py](../tests/parallel_balanced.py) runs the original
G07 command once, then checks a separate module. Use the same arguments
as above with a new output directory.

~~~sh
python3 -I -B -S ../historical-rc1/native/tests/parallel_balanced.py --compiler build/compare/rc1 --reference /path/to/p42/gyeol-linux-x64 --out build/rc1-order
python3 -I -B -S tests/parallel_balanced.py --compiler build/gyeol-linux-x64 --reference build/compare/serial --out build/order
~~~

~~~powershell
python -I -B -S ../historical-rc1/native/tests/parallel_balanced.py --compiler build/compare/rc1.exe --reference C:\p42\gyeol.exe --out build/rc1-order
python -I -B -S tests/parallel_balanced.py --compiler build/gyeol.exe --reference build/compare/serial.exe --out build/order
~~~

The original `report.json` keeps its own status and observations. In
[an earlier Windows run](https://github.com/SakkijarvenPolkka/GyeolNative/actions/runs/52672994147)
all 103 cases matched. All 84 rounds were rankable, but none of the 36
groups had two different exit orders. The original suite returned 2.
That result stands.

The combined check requires all original cases, worker counts, overlapping
lifetimes, byte comparisons and in-flight publication checks. Only a missing
change of exit order can be supplied by the additional input. Other gaps
and all errors stop the check. The separate `balanced.json` records the
original exit code, summary and report digest alongside the new results.

The new module adds 8,192 weighted absolute distances in a binary tree.
Leaf and sum functions alternate in source order. A flat sum checks five
answers for each native image. For each target and each of two, three
and four workers, the test builds the same source four times. Every
file must match its generation’s serial file byte for byte. The observer
checks the actual workers and both rounds of each build.

The new input must itself exhibit at least two different exit orders
within one target, worker count and round, even if the original inputs
already did. A tie in creation or exit times supplies no permutation.
The test never pools hosts, inputs, stages or separate invocations.
If the new observation is missing, it returns 2 and CI fails.

## Independent checks

### Compare an existing program before and after a patch

Run [build_determinism.py](../tests/build_determinism.py) from `native/` with
two trusted host compilers and a writable private `build/` directory.
Use the same test checkout and the unchanged [Preview 41 example](../examples/affine.gy)
for both. The first command checks one compiler. The second also compares
the candidate with a saved pre-patch compiler.

```sh
python3 -I -B -S tests/build_determinism.py --compiler build/gyeol-linux-x64
python3 -I -B -S tests/build_determinism.py --compiler build/gyeol-linux-x64 --reference /path/to/previous/gyeol-linux-x64 --observe-workers
```

On Windows use `python` and the corresponding `gyeol.exe` paths.
`--observe-workers` requires two admitted workers and a Windows job or
Linux `strace` with `-z`. It counts successful launches. A hit must launch
none. Without this option the report shows `workers: null`. A requested
limit alone cannot establish that workers ran.

For each compiler and hosted target, the test compares complete program
bytes from default, one-job and two-job builds. It checks separate snapshots
after a cold build and a caller edit, then reads each with the opposite
job limit. Only native programs run. Their answers must change from 41
to 42. The edit must reuse the checked arithmetic proof. A wrong body and
a one-byte budget must produce S324, preserve both snapshots and leave
no artifact. The test also binds the original object, header and proof
to the checked body in both programs.

Keep the existing regression suites and expected hashes fixed. The paired
run requires identical programs, exports and rejection diagnostics across
compilers. Compare snapshots only within one compiler because they include
the producer. Investigate any reported byte difference before accepting
a changed baseline. Put new syntax, targets or options in separate tests
for the candidate, with their own expected results and refusal cases.
Repeat on both operating systems. Cross-compilation only checks the other
system's files.

### Exercise broader edits and failure paths

`tests/parallel_edits.py --compiler PATH --reference BASELINE --out NEW` generates 500 deterministic edits of a two-file project. It checks the full file from every target, executes host products against independent arithmetic and records every input recipe in the new directory. Use `--cache` to compare incremental and fresh results in the same run. Cache hits must survive a change of job count and rejected edits must preserve the previous snapshot.

Run these commands from `native/`. For the 0.2.0 `parallel_linux.py` and `parallel_windows.py` suites use a released RC3 compiler as the reference. Both sides run `dev` and the tests compare complete output and diagnostic bytes. Use the historical source and its Preview 38 reference together for the earlier protocol. The worker checks require at least four allowed CPUs, a matching CPU quota, and enough process slots and memory for up to five workers.

```sh
python3 -I -B -S tests/parallel_partition.py build/gyeol-linux-x64
python3 -I -B -S tests/parallel_weights.py build/gyeol-linux-x64
python3 -I -B -S tests/parallel_linux.py --compiler build/gyeol-linux-x64 --reference /path/to/reference --faults
```

```powershell
python -I -B -S tests/parallel_partition.py build/gyeol.exe
python -I -B -S tests/parallel_weights.py build/gyeol.exe
python -I -B -S tests/parallel_records.py build/gyeol.exe build/gyeol-seed.exe
python -I -B -S tests/parallel_windows.py --compiler build/gyeol.exe --reference C:\path\to\reference.exe --faults
python -I -B -S tests/worker_admission.py --compiler build/gyeol.exe
```

The optional `tests/parallel_plans.py --compiler PATH --reference BASELINE --out NEW` test builds a private observer. It checks the registered ranges against function positions decoded from the reference PE. It also rejects truncated and misaligned plans.

Both tests compare complete images on both targets, execute native files and compare source diagnostics and verified artifacts. The optional private variants perturb completion order and simulate partial launches and bad results. The interruption tests stop a private compiler during live worker activity and halfway through writing the image. They check both an absent destination and one with existing content. Linux uses SIGKILL and Windows uses process termination. The Windows variants record actual process IDs and completion timestamps, require the first rank to finish last and verify that a terminated coordinator leaves no surviving workers. A separate test interrupts a partial launch. Another lets a Windows worker finish its exact interval, verifies its PID belongs to the fresh test job and terminates it before it can exit successfully. The Linux variant raises a signal at the same boundary. Both must reject the completed bytes. The Windows limits tests exercise a sparse affinity mask, a hard CPU quota, limits on processes and commit, and distinguish an early loader failure from S501.

The Windows runner adds each suspended coordinator to a fresh job, then starts the timed interval for execution. It reports whole launch time and time from resume separately. The kernel peak covers concurrent committed memory charged to that job across all coordinators and descendants. A denied allocation can appear in the counter. Windows can charge shared sections separately. A separate simultaneous trial samples resident working sets and reports the number of distinct observed processes and the maximum polling gap. Short-lived processes can escape sampling, and shared pages can count more than once. Timing trials run without polling. The records test checks every core entry in the PE unwind table against the original record address. Add `--cache` to either host test to include the cached edit and interruption cases.
