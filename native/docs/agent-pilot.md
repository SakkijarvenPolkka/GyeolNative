# Blind pilot and full-session accounting

## What happened

The [protocol](../bench/pilot.json), [runner](../bench/pilot.py) and generated test
oracles were frozen before authoring. Six separate model contexts each saw
one task and one language guide. No tools, other solutions or hidden tests
were shown. The shared pilot cap was 4,096 visible o200k_base tokens with
one possible repair after public tests. This was a visible-text cap only.
[Submissions](../bench/submissions.json) contain the author outputs and
coordinator observation timestamps. [Raw clocks](windows-pilot.json) contain
the frozen hashes, public checks and subsequent blinded correctness check.
The tasks and oracles are now public. Future runs on them are fixed replays.

On Windows x64, Preview 15 at f420e85 and CPython 3.14.4 each passed
three tasks at the first attempt. Each arm passed nine public and 60 hidden
checks with no retries. One author per language per task is a small pilot.

| Task | Gyeol Q1 / median / Q3 ms | Python Q1 / median / Q3 ms |
|---|---|---|
| bins | 11.8647 / 12.8196 / 13.2373 | 46.2752 / 50.8055 / 52.2495 |
| loads | 36.2062 / 38.7277 / 40.7888 | 1128.1119 / 1147.6961 / 1192.7042 |
| labels | 13.7964 / 14.8938 / 15.5945 | 43.5927 / 45.6207 / 46.6811 |

Each row uses 21 interleaved processes per arm. Process time includes
startup. Build times in the raw data are single checks. Internal compute,
RSS and end-to-end author time through the first complete test gate were
unavailable. The coordinator dispatched authors separately and batched
validation. Response arrival times have one-second resolution.
The visible prompt plus response totaled 1,570 tokens for Gyeol and
1,063 for Python. The per-task guide alone cost 210 and 47 respectively.
The authoring interface supplied no provider usage receipts. The primary
metric is missing in both arms. No token advantage or investment decision
can be inferred. No Go author was run.

~~~sh
python -I -B -S bench/pilot.py --freeze
python -I -B -S bench/pilot.py --compiler PATH_TO_PREVIEW15
~~~

Use a local o200k_base vocabulary with --vocab for visible counts.
Archive the model, tool policy, prompts, documentation and test hashes
before starting any new trial. New prompts and private oracles are needed.

## Primary metric for future trials

Count **every API input plus output token** from before the first context
injection through the first complete passing gate. Include system and
developer instructions, retrieved context, diagnostics, tool feedback,
retries and repeated inputs. Cached inputs and reasoning outputs already
occur inside provider totals. Each charged response appears exactly once.
The benchmark coordinator is trusted to supply the complete request
ledger and verified test results. Offline accounting detects inconsistencies.
It cannot authenticate a provider receipt or discover unlogged requests.

~~~sh
python -I -B -S bench/session_usage.py receipt < response.json
python -I -B -S bench/session_usage.py record < trial.jsonl > reduced-session.json
python -I -B -S bench/session_usage.py compare experiment.json
python -I -B -S tests/usage.py
~~~

The first two commands accept private input locally. Keep originals private.
Use an opaque response ID and no sensitive labels. Redacted receipts carry
the provider model, ID, object type and aggregate usage only. No API calls,
keys, network access or paid authoring jobs are part of these commands.
The [synthetic test](../tests/usage.py) exercises both supported API formats.

1. Freeze a schema 1 manifest with model, budget, policySHA256, arms,
   tasks and sessions. Each task has id, promptSHA256, testsSHA256 and
   the positive full test count tests. Hash the common task separately
   from language-specific context. The common policy fixes tools, effort,
   the full-session token limit, timeouts, retries and gate behavior.
2. Start a stream per fresh arm and task. Its first line has kind=start,
   start=before_context, arm, task, budget, policySHA256, promptSHA256
   and contextSHA256. Write one JSON object per line. Number subsequent
   events from seq=1. Use monotonic elapsedMs from that start.
3. Supply kind=response and response with the actual final usage event.
   A response with absent usage invalidates the metric. Use kind=gate
   with testsSHA256, sourceSHA256, run and failed after each verification.
   Include every public repair and every response. Keep the hidden oracle
   private. Finish at the first complete pass or with kind=abort.
4. End with kind=seal and the independent requestCount. Put the reduced
   session objects into the manifest's sessions list and run compare.

Exit 0 means every arm completed every task within its budget. Only then
do totals compare equal successful work. Exit 2 means incomplete evidence,
failure or budget overrun. Accounting retains all known charges, including
failed tasks and partial sessions, and withholds comparative totals.
Exit 1 rejects malformed, reordered, duplicated or inconsistent evidence.
Missing data never count as a zero-cost win.
