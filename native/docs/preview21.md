# Preview 21 · Gyeol bootstraps Gyeol

Start with the [rebuild guide](selfhost.md). The Windows and Linux archives
include an optimizing compiler and a Gyeol seed. A trusted native executable
remains the starting point. Building, assembling and linking require only
the source texts and the OS. The source ZIP carries optional Python tests
and packaging tools, plus C and C++ comparison harnesses.

## What changed

* The [seed](../seed/sources.txt) has 13 source units. It parses declarations
  and emits stack code for the compiler subset. The [full compiler](../platform/sources.txt)
  has 66 units. Each uses the same native assembler and platform ABI.
* Edit [Windows](../host/windows.gya), [Linux](../host/linux.gya),
  [programs](../host/program.gya), [services](../host/services.gya) and
  [checkpoints](../host/history.gya) directly. The initial transcription
  used the previous release's assembler traces. These files now own their
  implementations. The corresponding generators and both hexadecimal
  template collections have been retired.
* Program startup, checked faults and OS calls are assembled during the
  compiler build. The basic profile reserves 84 MiB of virtual work space.
  Collections use 32 MiB more. Runtime backing is separate from the virtual
  reservation. The previous release's smallest profile reserved 64 MiB.
  A freestanding ELF object still has no application runtime.
* An older release knows its own assembler grammar. The [CI transition](selfhost.md#release-transition-policy)
  starts from the previous release and makes an intermediate for this
  boundary. The two application profiles share a single instruction source.
  Every target image changed. Cross-host hashes follow the new startup code.
* [Source sensitivity](../tests/selfhost.py) and [archive tests](../tests/packages.py)
  exercise rebuilding with an empty PATH. [The comparison compiler](../bootstrap/seed.py)
  supplies another implementation of the core while sharing the host.
  A fixed point checks reproducibility. It cannot prove the first binary's provenance.

## How to compare releases

Current checks count compiler, program and package behavior. The previous
suite also counted validation of stored measurements and a token accounting
utility. Those records, tests and the old Node implementation remain in
[the pinned tree](https://github.com/SakkijarvenPolkka/GyeolNative/tree/224e9d46a66a2ca4c6ead5128ea1999d407cc89c).
Use its [experiment records](https://github.com/SakkijarvenPolkka/GyeolNative/tree/224e9d46a66a2ca4c6ead5128ea1999d407cc89c/native/docs)
to reproduce historical reports. The current compiler still runs the
mutation, diagnostic, source mapping, rebuild and cross-target tests.

The optimized memory-loop, scalar contract and frame-diagnostic issues
reported against Preview 20 are separate from the bootstrap change.
[The earlier backend notes](preview20.md) describe which paths share
an allocator. The in-place SIMD kernels measure a specific workload.
They do not predict the speed of ordinary indexed loops.
