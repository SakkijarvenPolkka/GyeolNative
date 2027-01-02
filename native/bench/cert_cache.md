# Compare the certified build cache

Use [cert_cache.py](cert_cache.py) with an already issued host installation and its reviewed, single-file project. The benchmark runs the normal certified CLI. It never changes the project's source, policy, installation or existing cache. It keeps the operating system's file caches in place. The generated program is never executed.

## Run from native

Start with the [installation instructions](../../README.md). For a separate tools ZIP, copy its native directory into the matching platform tree. The platform tree and offline kit include the policy installation guide at `native/docs/closed-project.md`. After reviewing the example and issuing a trusted `build/bill-tools` installation, choose a fresh report directory.

~~~sh
python3 -I -B -S bench/cert_cache.py --tools build/bill-tools --source examples/certified-bill/bill.gy --rounds 6 --out build/cache-bill
python3 -I -B -S tests/cert_cache_bench.py
~~~

The same command accepts another reviewed `.gy` file with its adjacent `gyeol.policy.json` and the matching trusted tools. A policy mismatch stops the benchmark. Python 3.11 or newer and the tools overlay are required for a release archive.

## What changes between builds

| Mode | CLI option | Snapshot before launch | Required outcome |
|---|---|---|---|
| off | omitted | absent | No snapshot, no incremental result |
| cold | `--incremental snapshot.gic` | absent | Published nonempty snapshot and engine state `written` |
| warm | `--incremental snapshot.gic` | copy of a fixed snapshot | Unchanged snapshot bytes, engine state `hit` and `cacheSnapshotPresent=true` |

One preparation build creates the snapshot. A separate `verify` invocation replays the prepared image and receipt. The benchmark checks the approval, tool identities, source digest and challenge and requires every measured image and receipt to match the replayed pair byte for byte. Each measurement starts a new process in a separate work directory. The source name, output name and relative cache name stay fixed. Copying the prepared snapshot before each warm measurement allows any ordering, including warm first.

Each round includes all three modes. Rotation and reversal cover all six permutations per cycle. One round is useful as a smoke test. Prefer a multiple of six rounds for comparisons. The wall clock starts before launching the compiler and stops when the process and its captured output return. It includes CLI startup, certification, internal cache handling and publication. Input setup, benchmark hashing and checking, and the preparation and replay commands are excluded from the summaries. This measures the incremental snapshot of the original variant inside a complete certified build. A hit does not imply that the whole project verification was reused.

## Read report.json

Use only completed reports with `ok=true`. A refusal, changed result, missing hit or invalid sample stops measurement and leaves a failed report without a summary. The remaining fields preserve the evidence collected before failure. Keep the report from each host and installation separate.

- `setup` contains preparation and independent replay. `rounds` contains the measured rows in invocation order with arguments, raw wall nanoseconds, status, decoded decision, snapshot metadata and result digests.
- `summary.wallNs` gives median, minimum, maximum and median absolute deviation (MAD). Every measured observation contributes.
- `summary.paired["warm/cold"]` divides warm by cold within each round before summarizing. A median above 1 means more elapsed time on a hit. Delta is the first mode minus the second in nanoseconds. The off comparisons isolate the cost relative to a build without a cache. Timing differences never change the certification verdict.
- Keep these values separate from RC3's single-invocation `coldNs` and `warmNs` and from its program-execution `medianNs`. Comparing different machines, project revisions or policy installations requires a separate experiment.
