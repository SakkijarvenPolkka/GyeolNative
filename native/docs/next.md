# What to check next

Keep one goal in view. A Gyeol program should be able to implement a compiler
or runtime with predictable machine code, bounded memory access and
diagnostics that retain the original UTF-8 byte spans.

1. Reproduce the Preview 20 scalar contract and GIR allocation regressions.
   Compare schedules through the return instruction. Keep independent
   final-byte checks and the original declared limits.
2. Show validation-time and emitted frame use separately. Exercise nested
   calls, long chains of locals, late argument use and last-word boundaries.
3. Test ordinary byte reads, writes, sums, searches and hashes with checked
   C at two optimization levels. Preserve traps, error order and spans.
   Document the origin, width, mutability and lifetime facts required before
   moving a bounds check across a loop or branch.
4. Specify input aliasing and computation budgets before adding a second
   kernel view. Exercise read-only inputs, overlapping ranges, empty ranges,
   incomplete elements, arithmetic errors and reduction overflow.
5. Test an external caller with a real binary input. Record outputs and
   timings independently. No special cases for workload names or constants.

The [release policy](selfhost.md#release-transition-policy) applies to each
change. Remove replaced paths and keep old experiments in the release record.
