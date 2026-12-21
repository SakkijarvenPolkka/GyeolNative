# Working on Gyeol

Work on the active compiler in `native/`. The [pre-migration tree](https://github.com/SakkijarvenPolkka/GyeolNative/tree/224e9d46a66a2ca4c6ead5128ea1999d407cc89c) retains the old implementation and its archived measurements. Keep historical experiments out of current packages.

## Refactor with each change

* Find the existing path for the behavior first. Change the shared implementation and remove the superseded path in the same change. Explain any remaining duplication and the boundary that requires it.
* A new output format must consume the checked module. Keep declaration parsing, type checking, liveness and instruction selection independent of the artifact writer. Do not branch on example names or specific benchmark constants.
* Keep the decoder independent of the encoder. Share decoded facts across analyses. A trace can improve diagnostics but cannot establish which bytes executed.
* For a new operation, include a positive test, a wrong implementation with a counterexample, and an unavailable or out-of-budget case that fails without writing the artifact. Keep source locations in half-open UTF-8 byte intervals.
* Test the same module through check, build, object, header and proof when applicable. Compare the actual bytes in the program with the exported symbol. Keep structural checks, arithmetic results and timings separate.
* Treat declared formulas, ranges and resource limits as user intent. Repair the implementation first. Widening a contract or removing a check requires an explicit change in requirements.
* Update the language catalog and generated guide together. Edit the Gyeol assembly sources directly. Check output behavior before updating hashes. Require the previous released compiler to build its successor and compare the result against a rebuild from the smaller Gyeol seed. Include new source and test files in the distribution manifest.

The project aims to provide an independent low-level target for compilers and AI agents. Demonstrate new capabilities with executable Gyeol code using public language features. Test tools and optional C consumers stay outside the native compilation path.
