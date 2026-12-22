# Work after Preview 25

Gyeol is an independent low-level language for x86-64. Its seed and
compiler are written in Gyeol and Gyeol assembly. The goal is to build
a high-level language from the ground up on this foundation. Keep the
[seed boundary](selfhost.md) explicit and the [current checks](changes.md)
reproducible. Use the public language to find what the next compiler needs.

1. Check the remaining differences between [scalar and packed loops](backend.md).
   A loop that writes before a possible exit needs a way to preserve that
   prefix exactly. Keep testing first hits, very short inputs, skipped
   traps and overlapping reads. Before applying the byte-view analysis
   to other containers, describe their width, origin and invalidation
   rules in the same IR.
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
