# Work after Preview 32

Exercise a real external API from [an unsafe function](systems.md).
Keep the compiler and ordinary builds independent of foreign language
runtimes. Give external declarations a concrete platform ABI.

1. Compare imported symbol names with the program's declarations and
   verify arguments, return values, stack alignment and register
   preservation using an independently compiled caller and callee.
2. Run a worker thread to completion. Check the lifetime of its inputs
   and avoid sharing the process runtime's mutable state across threads.
3. Send and receive a message through a local socket. Cover errors and
   cleanup. Keep OS-specific constants in the consumer.

Repeat [the paired trial](https://github.com/SakkijarvenPolkka/GyeolNative/blob/v0.2.0-preview.31-dev/native/docs/changes.md#model-trial) with a stronger model
and unseen tasks. Report per-attempt results and the actual token
fields provided by the service. Keep [bootstrap](selfhost.md) and
[proof boundaries](memory.md) reproducible across releases.
