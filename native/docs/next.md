# After Preview 19

The goal is an independent low-level compiler that another language can target. [Preview 19](preview19.md) lets a program and a library use the same checked function. The next work should extend that common path.

## Decisions before adding syntax

1. Choose one typed representation for blocks, parameters, memories and source spans. Move existing scalar and buffer operations into it in small groups. Remove each replaced lowering path after byte and result parity. Keep the decoder independent.
2. Define buffer ownership, overlap, signed widths, error behavior and the ABI for a checked function taking multiple views. Exercise aliasing on copy and a reduction, plus zero lengths, address overflow and unwritable outputs. A new parameter must have a defined proof budget.
3. Expand resource checks to new control flow only when every outgoing edge, register state and stack effect can be checked on the final bytes. Distinguish a proved counterexample from an unsupported proof. Keep the original source span in both cases.
4. Use the [small translator](../examples/contract_compiler.gy) to test the public language interface. Next exercise binary I/O and a reusable parser state without privileged memory slots. Require a complete generated program and a failing source-level test before designing a broader upper language.

## Release gates

* Retain the two independent checks for old and new examples. An unknown result must never count as verified. Keep invalid and deliberately mutated implementations in the suite.
* Compare the same symbol in both executable formats and the ELF object. Run the native code against an independent reference. Treat timings as measurements with a machine and a workload attached.
* Build with two generations, vary the source manifest, test ordinary modules above the old capacity limits, and record remaining byte and resource limits. Check Windows and Linux separately.
* Stop adding special cases if a new workload needs a named formula or benchmark rule. Generalize the operation and delete any path it replaces before moving on.

Native Windows COFF export, arbitrary pointers, a proof for unrestricted loops and a complete high-level language are open. AI editing speed and token savings require independent measurements.
