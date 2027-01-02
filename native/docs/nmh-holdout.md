# NMH independent holdout

Run from `native/` with a locally issued host tool set. Use a new private
output directory on every invocation. This test issues synthetic policies
inside its own temporary folder. It has no authority to approve your project.

```sh
python3 -IBS tests/nmh_grammar_test.py
python3 -IBS tests/nmh_holdout.py --tools build/bill-tools --lane grammar --cases 4 --out build/draw
python3 -IBS tests/nmh_holdout.py --tools build/bill-tools --replay build/draw/case-0.json --out build/replay
```

The default draw reads and pins the compiler, independent verifier, broker
sources, issuer and test grammar **before** sampling each 256-bit seed. A
separate installation step checks the tool digests and draws the challenge
used for the five production families. Keep failed seeds and their original
inputs. Replay with the same candidate checks identical challenges, images
and receipts. Use `--regression FILE` to test a saved input against new tools.
Replays and regressions do not count as fresh holdouts.

The generator first constructs an independent integer expression tree and
an input domain. It produces a named version 2 policy, numeric annotations,
direct code, a separate equivalent implementation and invalid controls.
The oracle evaluates every point with checked arithmetic. The tested compiler
never selects a grammar branch or supplies a result to the generator.
The test inspects all five independent decisions under the original budgets,
executes the certified image, checks both sides of each range and replays
the image, proof, header and object through the public CLI. A changed price
or input table requires a fresh approval and rejection of stale code.

| Lane | Additional obligation |
| --- | --- |
| `grammar` | Arithmetic, bitwise, aliasing, distribution, direct calls and changed requirements |
| `equal-roles` | An equal-valued scalar and table element cannot exchange roles or indices |
| `dead-term` | Erasing an argument by multiplying it by zero is rejected |
| `zero-literals` | Every family fits an actual zero-immediate machine contract |
| `folded-data` | A product of approved data survives as a named dependency |
| `byte-budget` | A real machine-code overrun is rejected with a measured size |

Run each lane explicitly. `--continuous` retains the last completed record and
the current draw. It reports an interrupted run separately. These programs
exercise the supported scalar subset and known failure classes. None of the
tests establishes the absence of arbitrary hardcoding. Record timing and
optimization coverage separately from arithmetic results.
