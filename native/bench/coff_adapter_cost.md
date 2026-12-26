# Windows x64 COFF adapter cost

This optional experiment measures the Windows adapter in Preview 36.
The driver binds the external names from the generated proofs.
It uses a local Zig C driver for the caller and assembly controls. Gyeol
builds the program, objects, header and proofs. No compiler sources or
generated objects are patched. Run from `native` with the verified
`build/gyeol.exe` for the source tree and Python assertions enabled.

~~~powershell
$zig = 'C:\tools\zig.exe'
python -B tests/coff.py --zig $zig
python -B bench/coff_adapter_cost.py --zig $zig --out build/cost-1
~~~

Each output directory must be new. The driver builds from the public
affine, premul, RGBA assembly and byte pipeline examples. It checks the
same source with both export targets and runs the Windows program. The
existing independent readers check ELF, COFF, and the linked PE exception
table. The driver follows the direct calls in the loaded DLL to the
actual entry and leaf addresses before timing. If the adapter shape
changes, review these controls against the new unwind and entry checks
before using the results.

## Scope and preservation

The proof's `verified-leaf` scope starts at `offset`, with the bytes in
`hex`. The public symbol starts at `entryOffset`. Each of the four
bodies has zero explicit stack bytes, calls and spills. Only three have
arithmetic annotations. The generated C header is used for 65,536 scalar
inputs and 65,536 independently checked vector lanes. These observations
do not turn `premul` into an arithmetic proof.

The driver checks each entry's linked `RUNTIME_FUNCTION` and asks
[Windows to unwind](https://learn.microsoft.com/en-us/windows/win32/api/winnt/nf-winnt-rtlvirtualunwind)
a synthetic stack at its nested call. The decoded instructions provide
the other check on depth. Two pushes use 16 bytes. The 72-byte subtraction
includes 32 home bytes, 32 saved XMM bytes and 8 alignment bytes. From
adapter entry RSP, the frame is 88 bytes and the nested return PC takes
it to 96. From the outer caller just before its CALL the total descent
is 104 bytes. The caller's pre-reserved home space is outside this count.
Saving and restoring two GPRs and two XMMs transfers 48 bytes each way.
This is a frame calculation, independent of the process stack reservation.

The assembly witness calls the RGBA kernel on 16 bytes using each ABI.
It checks RDI, RSI, XMM6 and XMM7 and restores its own caller's values.
The private call changes all four, the Windows call preserves all four,
and both must produce the same reference pixels. A blanket removal of
preservation would fail this case.

## Reading adapter-cost.json

Each timed iteration prepares arguments, performs the indicated operation
and folds its result into a checksum. Vector arguments are prebuilt,
aligned copies. Buffer tests repeatedly swap channels in the same hot
buffer, including the empty and tail paths. The driver checks every
batch result and guard bytes outside the clock interval. It warms each
path, alternates AB and BA, rotates pair positions and retains all samples.

| Contrast | What changes |
| --- | --- |
| `public - leaf` | Enter the linked Windows adapter versus map the same arguments in the loop and call its exact private leaf directly. Both preserve nonvolatiles once around the outer batch. |
| `leaf - inline` | Replace a direct call and return with the same branch-free arithmetic bytes in the loop, excluding RET. |
| `public - full` | Check placement sensitivity using a byte-matched control with its own relative displacement to the same leaf. |
| `full - no_xmm` | Omit the two XMM stores and two loads on the scalar and register-vector profiles. |
| `full - no_gpr` | Replace the two pushes and pops by reserving their space on the register-vector profile. |
| `full - no_saves` | Omit both save pairs for that vector profile. The two other contrasts repeat each omission with the other pair already removed. |

The controls keep the same frame depth and nested call. Their unwind
records are checked too. The private entry is internal to the experiment.
The public call difference includes one extra call boundary and frame
work. The direct control retains argument mapping. Neither measures
standalone instruction latency or end-to-end application speed.

For a repeat on an idle machine select an available logical CPU and vary
the model's offset modulo 64. Only the benchmarking thread is pinned.
Use a fresh output prefix on the next repetition.

~~~powershell
foreach ($phase in 0,16,32,48) {
    python -B bench/coff_adapter_cost.py --zig $zig --cpu 0 --phase $phase --rounds 32 --iterations 1000003 --out "build/cost-2-$phase"
    if ($LASTEXITCODE) { throw 'COFF measurement failed' }
}
~~~

Report the paired A-minus-B median and its quartiles in nanoseconds per
iteration, both order medians, and the observed system load. The median
difference need not equal the difference of the medians. The separate
[Windows thread cycle counter](https://learn.microsoft.com/en-us/windows/win32/api/realtimeapiset/nf-realtimeapiset-querythreadcycletime)
includes timing overhead and kernel work. Keep it in cycles. Compare
the sign and magnitude with the placement control across runs. If load,
order or placement masks a small difference, leave it unresolved.
