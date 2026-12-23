# Preview 27 · A compiler written in public Gyeol

[frontend.gy](../examples/frontend.gy) translates a small expression language
to GIR1. Both the translator and the generated executable run directly on
the target OS. The translator uses only public Gyeol features. It reads
`src/app.lang` as bytes and creates `build/app.gir` once.

## Try the complete path

Use the following source in `src/app.lang`. Create `src` and `build` first.
Choose new output names if you have already run the example.

~~~text
fn main(x) {
    let y = twice(x + 1);
    if y < 0 { return 0 - y; }
    return y;
}
fn twice(x) { return x * 2; }
~~~

~~~sh
./build/gyeol-linux-x64 build examples/frontend.gy -o build/translate
./build/translate src/app.lang build/app.gir
./build/gyeol-linux-x64 build build/app.gir -o build/app
./build/app -22
~~~

~~~powershell
.\build\gyeol.exe build examples\frontend.gy -o build\translate.exe
.\build\translate.exe src/app.lang build/app.gir
.\build\gyeol.exe build build\app.gir -o build\app.exe
.\build\app.exe -22
~~~

The last line prints `42`. Change `twice(x + 1)` to `twice(unknown)`.
The translator reports the offending byte interval before it creates a
file. For an execution error try `return 100 / x;` and pass zero. The
`R001` location refers to the slash in the input. File ID 1 appears
as 1001 in the runtime location convention.

Each function takes one i64 argument. Use immutable `let` bindings,
returning guards of the form `if expression { return expression; }`
and a final return. Expressions support variables, decimal integers
from 0 to 9223372036854775807, calls, parentheses, `+`, `-`, `*`, `/`,
`<` and `>`. Comparisons produce zero or one. Identifiers are ASCII.
Line comments may contain UTF-8. A missing operand, unknown name or
duplicate binding stops translation. Function order is free. Recursive
and mutually recursive calls are legal. The separate GIR verifier still
checks the resulting program against its own resource and type rules.

[Consumer tests](../tests/frontend.py) compare expression results with
an independent evaluator, compile both GIR and GIB, check original byte
ranges, exercise chains of 82 and 512 functions and reject malformed inputs.
The longer chain follows 40 MiB of comment data. The test checks the
generated program and the byte offset of a division trap near the end.
[Source locations](selfhost.md#source-locations) preserve independent
64-bit endpoints in Gyeol source maps, GIR and GIB.
These tests measure correctness. No model reasoning token savings have
been measured.

## Native execution and independent tooling

The Windows seed, compiler and history tool now implement their host
services in Gyeol assembly. The compiler uses Windows APIs for argument
decoding, file handles and child processes. Formatting, copying and
comparison run in the executable. The seed and compiler import only
KERNEL32 and SHELL32. History also uses bcrypt. Ordinary programs use
ntdll to open file components relative to directory handles. Linux
programs make system calls directly.

[Import checks](../tests/runtime_deps.py) read the PE import directories
and ELF program headers of the compiler, seed, history tool and generated
programs. They also reject deliberately altered copies in memory. The
checks cover direct executable dependencies. OS internals remain outside
their scope.

The source archive and both platform archives contain only native sources,
data and documentation, plus the appropriate executables on each platform.
The separate tools archive holds the optional Python test and release
scripts, comparison implementations and external link checks. Copy its
`native/` contents into the matching source or platform tree to run them.
The overlay requires no file replacements. See [self-hosting](selfhost.md)
for the two bootstrap paths from Preview 26.

## Storage and control flow

* [Byte I/O](memory.md#binary-files-and-constant-tables) accepts nested
  relative paths and raw stdin and stdout. The [BMP filter](../examples/bmp.gy)
  works on files or a binary pipe.
* Stable mappings replace the 32 MiB shared allocation budget. Byte roots
  can remain live while vectors and maps grow. The text arena has a
  separate 32 MiB budget and each string is limited to 1 MiB.
* `const LUT: []u8 = [0,127,255];` packs one byte per entry. Integer
  tables and local literals share the source and token budget. Only used
  table pages are included in the file. The old 8 KiB pool is gone.
* Ordinary deep calls check an OS-derived stack floor. Their extension
  storage grows by call depth and is reused by siblings. Stack exhaustion
  reports `R004`. Use `@tailrec` for constant-space tail calls.
* [GIR1](target-v1.md) uses the shared 512-block workspace. Immediate
  dominators and enclosing loop headers replace single-word masks.
  The verifier checks dominance and cross-function use without relying
  on a bit position for each ID. Internal calls check the stack before
  entering the callee. The former 32-function quota and cycle rejection
  are gone. The current 4,095-operation and 4,095-value budgets remain.

The public language still uses fixed-size by-value arrays, a bounded
compiler input and checked frame storage. The independent machine decoder
continues to verify only the contracted byte ranges described in the
[memory model](memory.md). Ordinary applications, the translator and the
runtime are covered by tests and separate implementation checks.

[Preview 26 changes and measurements](https://github.com/SakkijarvenPolkka/GyeolNative/blob/v0.2.0-preview.26-dev/native/docs/changes.md)
