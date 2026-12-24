# Work after Preview 30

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
and the [proof boundary](memory.md) reproducible. In any model trial
hold the prompt, model, accepted behavior and retry budget constant.
Report token counts only for fields supplied by the measurement system.
