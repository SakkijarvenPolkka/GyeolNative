# Work after Preview 31

Build the same small public program for a hosted process and for an
environment with no OS services. Document who supplies the entry point,
stack, memory and exit. Test the bytes in an independent CPU implementation.

1. Separate explicit raw memory access and target instructions from
   checked views. Require an explicit boundary around operations that
   can corrupt memory. Keep unsupported code out of certified functions.
2. Check the target ABI with an independently built consumer. Permit
   explicit foreign declarations and compare the imported names against
   those declarations. Preserve dependency tests for the compiler and
   the default application builds.
3. Exercise a second instruction set. Include branches, signed values,
   loads and stores, parameters and calls. Check observable results on
   both architectures. Report which targets support which operations.

Keep the [bootstrap transition](selfhost.md#release-transition-policy)
and the [proof boundary](memory.md) reproducible. Repeat
[the paired trial](changes.md#model-trial) with a stronger model and
unseen tasks. Match the prompt, acceptance tests and retry budget.
Record reasoning usage only when the model service reports it. Separate
the effects of the compiler, guide and prompt from the language change.
