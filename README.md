> **Native preview.16** · [Build and run the new x86-64 Linux and Windows compiler](native/README.md). The version below is the preserved preview.11 toolchain.

# 결 · Gyeol 0.2.0-preview.11

Gyeol is a statically typed language that compiles UTF-8 source directly to x86-64 PE32+ console programs for Windows. The compiler and compiled programs use Windows system libraries. The initial source build and test tools use Node.js 24 and its built-in modules.

결은 Windows x64 기계어를 직접 생성하는 언어입니다. 결로 작성한 렉서와 타입 검사기, 코드 생성기를 사용합니다. 명령행으로 한글이나 식을 받아 여러 소스 파일에 나눈 로직을 실행하고 원하는 결과만 출력할 수 있습니다.

## Quick start

From the repository root on Windows x64, run these commands in PowerShell.

~~~powershell
node .\bootstrap.mjs
$cc = '.\build\gyeol-seed.exe'
& $cc --version
& $cc run-text .\examples\echo.gy '결🌱'
& $cc run .\examples\packing.gy 48 150 7
& $cc test .\examples\selftest.gy
~~~

The first program prints the original text, its UTF-8 byte length `7` and its Unicode scalar count `2`. The knapsack program prints `1038`. Only run trusted sources. Generated programs are ordinary Windows processes.

## Build an expression calculator

~~~powershell
$files = @('examples\calc.gy', 'stdlib\text.gy', 'stdlib\decimal.gy', 'stdlib\expression.gy')
& $cc check-many @files
& $cc build-many -o .\build\calc.exe @files
.\build\calc.exe '2 + 3 * (9 - 4)'
~~~

The result is `17`. The executable accepts further expressions without recompiling. The compiler always creates a new file. Choose an unused name for another build. The [calculator](examples/calc.gy) calls a [recursive parser](stdlib/expression.gy) with explicit error positions and a depth bound. It evaluates integer operators only.

## Language

~~~text
fn show(s: str) -> unit {
    print(s);
    print(codepoint_count(s));
}

fn main(s: str) -> unit {
    if s == "" { return; }
    show(s);
}
~~~

- `main` accepts a single `str` or zero to four `i64` arguments. Its result is `i64` for a final decimal line or `unit` for explicit output only. Procedures can return early with `return;`.
- Values include signed wrapping 64-bit integers, booleans, immutable UTF-8 strings and fixed-length integer arrays. Functions, loops, short-circuit conditions, bounded recursion and checked access are supported.
- `check-many` and `build-many` combine up to 64 explicit source files in one function namespace. The limit is 1 MiB including boundary bytes, 262,144 tokens, 256 functions and a 4 MiB code section. Errors include the one-based input file index, original file byte offset, line and byte column.
- The source library provides [text search](stdlib/text.gy), [checked decimal parsing](stdlib/decimal.gy) and [integer expressions](stdlib/expression.gy). See the [library guide](docs/LIBRARY.md) and [examples](examples).

[Grammar](docs/grammar.ebnf) · [Machine-readable examples and limits](docs/language.json) · [Language guide](docs/COMPATIBILITY.md) · [CLI](docs/CLI.md) · [Diagnostics](docs/ERRORS.md)

## Verify

~~~powershell
node .\tests\run.mjs
node .\bench\verify-multiply.mjs
node .\bench\verify.mjs
~~~

The first command builds three compiler profiles, runs the language and source library tests, inspects native images and checks independent processes in two shells without Node on PATH. The benchmark verifiers check stored observations and generated code. The [current multiplication experiment](bench/MULTIPLY.md) kept the default code generator because the change fell within the variation of an unchanged control. The [preview.10 Python and x64 comparison](bench/RESULTS.md) is historical data for its listed workloads, inputs and laptop.

## Project map

| Directory | Purpose |
|---|---|
| [src](src) | Lexer, type checking, lowering and code generation written in Gyeol |
| [bootstrap](bootstrap) | Stage-zero parser, x64 assembler and Windows image support |
| [win64](win64) | Windows host, console, calling convention and PE layouts |
| [stdlib](stdlib) | Source library units linked from the command line |
| [tests](tests) | Execution, differential, boundary and diagnostic checks |
| [editor](editor) | Optional TextMate grammar and VS Code snippets |

## Limits and contributing

This preview targets Windows x64. Namespaced imports, user-defined structures, variable-size collections, general file I/O and complete self-hosting are still open work. See [implementation notes](docs/IMPLEMENTATION.md) and [next steps](docs/NEXT.md).

Run the tests before contributing. Include a small reproducer with expected results or diagnostics. For performance changes, record equivalent output, the machine, input and sample counts, and separate compilation, whole-process execution and computation. Keep binaries and personal machine reports out of commits.

[MIT](LICENSE) © 2026 Gyeol contributors.
