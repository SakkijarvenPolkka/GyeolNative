# Scalar proof manifest v1

Apply the [manifest selection rules](scalar-proof-targets.md) to the entire
module first. Among claims that fit the original formula language and
require neither v4 nor [v3](scalar-proof-v3.md), use v1 when every export
has one to three inputs and at most 65,536 concrete evaluations. A
four-input exhaustive export in this profile selects [v2](scalar-proof-v2.md).

A scalar proof manifest names every arithmetic claim in a checked module and binds two exact files, the original proof JSON and the complete object. Keep all three files together. Existing consumers can continue to read the two compiler products directly.

## From a source file

Run the optional [manifest tool](../bootstrap/scalar_proof.py) from the native directory with Python 3 and a trusted compiler. Use a fresh destination. The [example](../examples/scalar_proof.gy) computes a distance and a difference of squares. Its program prints 42.

~~~sh
cc=./build/gyeol-linux-x64
src=examples/scalar_proof.gy
"$cc" dev check --export "$src" --json
python3 -I -B -S bootstrap/scalar_proof.py emit --dev "$src" --compiler "$cc" --target linux-x64 -o build/example-proof
~~~

`emit` runs the public `proof` and `object` commands on the same temporary copy of one self-contained source file. It checks the field relationships and compares the reported arithmetic bytes with the object. On success the new directory contains `proof.json`, `object.bin` and `manifest.json`. The first two files are byte-for-byte compiler output. The status reports `independentReplay=false`. A refusal by the compiler includes its diagnostic under `diagnostic`, preserving the original half-open UTF-8 byte span.

## From existing files

Build the [independent checker](../verify_scalar.gy) with Gyeol. It can replay a proof and its object directly without Python. From the directory containing the files, pass relative paths. The checker exits with 0 for a complete replay, 1 for rejected evidence and 2 for an unsupported profile, budget or syntax. A runtime I/O error is reported separately on stderr.

~~~sh
"$cc" dev build verify_scalar.gy -o build/gyeol-verify
(cd build/example-proof && ../gyeol-verify proof.json --object object.bin --manifest manifest.json)
~~~

On Windows build `build/gyeol-verify.exe`. The optional `check` and `create` commands below use this executable by default. To select another trusted build, pass `--checker PATH`. If it is unavailable, a valid pair returns `checker_unavailable`. Each command requires a complete ordered verdict and both file hashes. A refusal retains the available arithmetic counterexample. Neither command executes the supplied object.

~~~sh
d=build/example-proof
python3 -I -B -S bootstrap/scalar_proof.py check "$d/manifest.json" --proof "$d/proof.json" --object "$d/object.bin"
"$cc" dev proof "$src" -o build/legacy.json
"$cc" dev object "$src" -o build/legacy.o
python3 -I -B -S bootstrap/scalar_proof.py create --proof build/legacy.json --object build/legacy.o -o build/legacy-v1.json
~~~

`check` compares the complete manifest with the projection of the supplied pair and replays the arithmetic. It writes no file. `create` replays a pair and writes a new manifest. These commands report `independentReplay=true` only after agreement. Each operation writes one JSON status to stdout. Exit 0 means success, exit 1 means refusal or file error, and exit 2 means invalid command syntax. Existing outputs are never replaced.

A successful replay covers the arithmetic in the listed exports over their declared ranges. Obtain the intended source or contract from a trusted source and compare the declarations. File digests identify bytes. They establish neither who supplied the files nor whether a producer listed every intended export. The raw report may describe the measured instruction count and other static costs. The native checker compares each supplied metric with its decoding, even without an object. Scope and byte count alone remain valid. These observations do not declare a machine budget or extend the arithmetic verdict.

## Wire contract

See [scalar proof targets](scalar-proof-targets.md) for the supported pairs and a complete native replay.

Use the [JSON Schema](scalar-proof-v1.json) for structural checks and apply the following lexical and relational rules. JSON Schema alone cannot enforce the original number spelling, duplicate keys, exact digests or arithmetic.

* Select v1 only for the exact pair `schema = "gyeol.scalar-proof"` and integer `version = 1`. Missing and unknown versions are unsupported. The compiler version, the legacy proof and the `gyeol_v1_` symbol prefix do not select the manifest version. A new field or changed meaning requires an explicitly supported version.
* Each JSON file contains one UTF-8 object without a BOM. Reject duplicate decoded member names at every depth, trailing values, fractions, exponents and non-finite tokens. Parse signed i64 numbers exactly, including values beyond 2⁵³. Boolean values cannot stand in for integers. Member order and whitespace may vary. Array order is significant. Every manifest object has a closed set of keys.
* The helper accepts eight levels of JSON nesting. The default limits are 4 MiB per report, 16 MiB per manifest and 32 MiB per object. Use `--max-bytes N` to set the local byte ceiling per artifact and `--work N` for the total replay allowance. Concrete work accumulates across every export. Symbolic index reservations use whole units. A report with an unsupported export fails as a whole. Never omit an export, narrow a range or reduce the number of cases to fit.
* Preserve `format`, `abi` and `objectBytes`. The supported pairs are ELF64 with `sysv-amd64` and COFF with `ms-x64`. The size must equal the positive length of the complete object. Keep target-specific metadata in the raw report.
* Set `proofSha256` and `objectSha256` to the 64 lowercase hexadecimal digits of SHA-256 over each complete file. Include any final newline. Do not reformat the raw report before hashing.

Copy exactly five properties from each raw export into the nonempty `exports` array in declaration order. Only standalone scalar i64 `@spec` claims are supported.

| Property | Required value |
| --- | --- |
| `symbol` | Unique ASCII export name starting with a letter. No reserved `gyeol_` prefix or double underscore. |
| `linkSymbol` | Exact emitted name. The prefix `gyeol_v1_` precedes `s` for ELF64 or `w` for COFF, one `i` for the result and each argument, two 16-digit lowercase hexadecimal fields and the symbol. Underscores delimit the signature, hex fields and symbol. |
| `arithmetic` | `exhaustive` or `polynomial`. The compiler can also select either method through `proof:auto`. |
| `inputRanges` | One to three ordered axes. Each carries its zero-based `argument`, inclusive signed `min` and `max` with min ≤ max, and `check = "GYEOL_DEBUG header"`. |
| `spec` | Exact `result`, `cases`, `evidence = "decoded-x86-64"` and `domain = "inputRanges"`. Only polynomial claims require and allow `grid`. |

### Formulas and coverage

Preserve the compiler's reference spelling in `result`, including the case of hexadecimal digits. Reference tokens have no separating whitespace or comments. A term is an in-range input `x0` through `x2`, a signed i64 literal or a binary operator with two comma-separated terms in parentheses. Literals use decimal digits or a lowercase `0x` prefix followed by hexadecimal digits, with an optional leading minus. Allow at most 32 terms and depth 12 with the root at zero.

* Exhaustive references allow `add sub mul div mod min max band bor bxor`. Multiply every inclusive width exactly, including singleton and unused axes. The product must equal `cases`. Evaluate each tuple once with argument zero varying fastest. When a compiler supports conditional and early returns in the body, the claim still covers the complete product once. No path count or conditional reference operator is added.
* Polynomial references allow `add sub mul`. The grid starts at each lower bound and its widths multiply to `cases`. For each axis, a constant has degree zero and that input has degree one. Addition and subtraction take the maximum degree. Multiplication adds degrees. Use the smaller of the interval width and one plus the larger degree of the reference and implementation. The manifest tool checks the reference minimum. Independent replay derives the exact grid from both expressions.
* Require 1 through 65,536 cases per export. Keep the compiler and checker budgets and arithmetic rules, including signed reference bounds and refusal on undefined reference arithmetic. Do not sample the domain.

The [regression](../tests/scalar_proof_manifest.py) runs with `python3 -I -B -S tests/scalar_proof_manifest.py`. The regression builds the checker unless given `--checker PATH`. The default conditional example is `examples/scalar_branches.gy`.
