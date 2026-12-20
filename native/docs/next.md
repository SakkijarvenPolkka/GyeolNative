# After Preview 16

The project is a native compiler experiment and a checked editor workflow.
The [release notes](preview16.md) and [backend design](backend.md)
separate measured programs, proved conditions and unsupported paths.
Keep the reproduction cases in the release even when they become fast.

## Next decision

Pause broad feature expansion at this checkpoint. Apply the
[decision gate](decision.md) with new, private tasks and matched tools
before increasing the scope. Include a maintenance task, a data-processing
task and a small command-line application. Measure from before each
language guide through the first complete hidden test pass. Keep both
failures and charges. Do not reuse the now public pilot as blind evidence.

## Maintenance and investigation

1. A differential mismatch, incorrect diagnostic or lost live value blocks
   adoption of a new optimization. Keep checked controls for every change.
   Test aliases, early exits, functions, nested ownership and repeated reuse.
2. The [idle control](verification16.md#windows-working-set-with-no-rows)
   reproduces Windows first-launch growth without input. Text-only loops
   no longer reserve collection space, but the first and second working
   sets still differ. Investigate that difference separately from live bytes.
   Retain the 32 MiB text and owner limits.
3. Continue replacing internal row offsets with checked, typed accessors.
   A layout-valid column can still be the wrong one. The initial platform
   assembler, host prefixes and preassembled tables remain trusted inputs.
4. Consider broader scheduling only with independent program inputs.
   Current paths are bounded. Loops with arbitrary memory effects or
   control transfers still rely on the ordinary emitter. Predicate checks
   apply to verified leaves. Wrappers, process setup and I/O cost extra.
5. Keep local owners, exact UTF-8 equality and restricted file creation
   explicit. No owner transfer, arbitrary pointers, general FFI, OS
   sandbox, extra CPU target or replacement version-control system is
   scheduled for this cycle. The [offline project driver](editing.md)
   is for trusted local projects.
