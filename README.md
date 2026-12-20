# 결 · Gyeol

**Gyeol** is a small statically typed language for Windows x64. Its native compiler reads UTF-8 source, checks types and writes a PE32+ console executable directly. Both the compiler and generated programs run using Windows system libraries. Source builds and the test harness use Node.js.

결은 윈도우 x64용 정적 타입 언어입니다. 컴파일러는 결 소스로 작성한 프런트엔드와 자체 x64 기계어 생성기를 사용합니다. 작은 문법과 위치가 포함된 JSON 진단을 제공하며, 생성된 EXE의 실행에는 별도 언어 런타임 설치가 필요 없습니다.

## Quick start

Use Windows x64 and Node.js 24. Run these commands in the repository root. The build uses Node built-ins only.

```powershell
node .\bootstrap.mjs
.\build\gyeol-seed.exe --version
.\build\gyeol-seed.exe check .\examples\histogram.gy
.\build\gyeol-seed.exe run .\examples\histogram.gy 10
.\build\gyeol-seed.exe build .\examples\histogram.gy -o .\build\histogram.exe
.\build\histogram.exe 10
node .\tests\run.mjs
```

Both executions print `23`. The compiler creates a new destination and refuses to overwrite existing files. Choose a fresh output name for another build. Only run trusted sources and executables. Programs run as ordinary Windows processes.

## A program

```text
fn main(n: i64) -> i64 {
    var counts: [i64; 4] = [0; 4];
    for i in 0..n {
        let k: i64 = i % 4;
        counts = array_replace(counts, k, counts[k] + 1);
    }
    assert(array_sum(counts) == max(0, n));
    return counts[0];
}
```

The upper endpoint is excluded. With input `10`, the result is `3`. Array lengths participate in the type. Replacement has value semantics, so previously assigned values remain independent. Signed integer addition, subtraction and multiplication wrap to 64 bits.

## Compiler and tools

| Path | Contents |
|---|---|
| [src](src) | Lexer, signatures, type checking, control flow and code generation written in Gyeol |
| [bootstrap](bootstrap) | Stage-zero parser, x64 instruction encoder and Windows image support |
| [win64](win64) | Native compiler host, PE layouts and machine instruction templates |
| [examples](examples) | Small executable programs |
| [tests](tests) | Source diagnostics, executable results and cross-profile checks |
| [editor](editor) | Optional TextMate syntax and snippets for VS Code |

See the [grammar](docs/grammar.ebnf), [machine-readable language description](docs/language.json), [Korean language guide](docs/COMPATIBILITY.md), [CLI](docs/CLI.md) and [diagnostics](docs/ERRORS.md). The JSON file includes runnable examples. The tests compile and execute those examples on Windows.

## Scope

This is a preview compiler for local arithmetic and data processing. It supports signed `i64`, `bool`, immutable UTF-8 strings, fixed-size integer arrays, branches, loops, functions and bounded recursion. Its entry point accepts zero to four integer arguments and prints one signed integer. The compiler checks array and text accesses, stack depth and division by zero. It does not yet provide modules, user-defined structures, variable-sized collections, general file I/O or other CPU targets. Full self-hosting remains a project goal.

## Contributing

Build and run the tests above before submitting changes. Include a small reproducer and the expected result or diagnostic. For performance changes, compare equivalent output, separate compilation from execution and record the machine and sample counts. Keep compiled binaries and personal machine reports out of commits.

## License

[MIT](LICENSE) © 2026 Gyeol contributors.
