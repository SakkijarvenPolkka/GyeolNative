# Work after Preview 24

Gyeol aims to be an independent, predictable x86-64 target for compilers
and runtimes. Reproduce the [current checks](changes.md) before broadening
the checked subset.

1. Measure branches and early exits in ordinary loops. Use the same input,
   result, bounds behavior and caller cost for Gyeol and C. Report the
   programs that still use the ordinary path.
2. For multiple kernel views, first specify ownership, length, partial
   overlap, empty views, signed arithmetic and errors before the first
   store. Require an independent check at each exit. Give every runtime
   parameter an explicit proof domain and a cost for that domain.
3. Test a small parser, emitter and binary consumer using the public
   language. Keep original UTF-8 spans across translation. A public
   compiler example must work without private host services.

Keep the [release policy](selfhost.md#release-transition-policy).
Place old measurements and release notes with their tagged sources.
Retain fixtures still consumed by tests. Remove any superseded
implementation in the change that replaces it.
