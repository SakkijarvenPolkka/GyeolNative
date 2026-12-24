# Preview 30 · One spelling in the Gyeol core

The core and the [language above it](#writing-a-program) serve different
readers. A tool generating .gy can determine a function's inputs and
result from its header and find the end of a statement without examining
indentation. Existing high-level programs keep their syntax.

## Migrating a core source

Use one form for a function, including one-line helpers.

~~~gy
fn add(a:i64,b:i64)->i64 {
    return a+b;
}

fn main()->i64 {
    vec values:i64;
    vec_push(values,add(17,25));
    map counts:str,i64;
    let k="total";
    counts[k]=map_get_or(counts,k,0)+values[0];
    return counts[k];
}
~~~

* Give each field and parameter its own type. Declare every result,
  including `->unit`. Use braces for the body and `return value;` for a
  value path. A unit function may fall through. Forward calls use the
  declared signature. Omission is diagnosed as S333.
* Terminate simple statements and assembly instructions with semicolons.
  Newlines are whitespace. Use commas between list elements. Put a nested
  condition inside an else block. Use the `0x` prefix for hexadecimal.
* Use `=` for assignment. To update an indexed value, bind a key with
  effects first. In `let k=f(); a[k]=a[k]+g();`, the call to `f` happens
  once. If the read fails, `g` never runs. If `g` shrinks the vector, the
  store checks the index again. Keep parentheses around a compound
  right operand when expanding subtraction, division or multiplication.
* Declare both map types and the vector element type. Append with
  `vec_push`. Read and replace with brackets. A missing map entry raises
  R024 unless a fallback was supplied with `map_get_or`. Its fallback is
  eager. Local type annotations remain useful for checking a type or
  borrowing a mutable view as read-only.
* Write `kernel` for an expression kernel. Declare scalar ranges before
  the result in `@spec`. Follow it with a space-separated
  `@machine_contract` only when needed. A resource-only declaration
  can carry its own ranges. See [the example](../examples/affine.gy).

The [syntax tests](../tests/syntax.py) check rejected inputs, missing
artifacts on failure, evaluation order, traps and array snapshots.
The compiler no longer schedules an inference pass across function bodies.
The [catalog generator](../bootstrap/catalog.py) derives the embedded
help and examples from [the catalog](language.json). Both the checked-in
Gyeol assembly and the source archive are ready for a native rebuild.

## The upper language

[contrast.txt](../examples/contrast.txt) finds the largest absolute
difference between adjacent bytes of a nonnegative integer. Its
[translator](../examples/frontend.gy) is written in public Gyeol.
Both operating systems run the translator and the final program without
a separate language runtime.

~~~text
fn distance(a: 0..255, b: 0..255) @spec max(a,b) - min(a,b) {
    let d = a - b;
    return max(d,-d);
}
~~~

The reference gives the width of the interval between the inputs. The
implementation computes the magnitude of a signed difference. Inside
the main loop, `if gap > best { best = gap; }` updates the running maximum.
The proof covers `distance`. The [execution tests](../tests/frontend.py)
cover the loop and its calls.

## Try the complete path

Run from `native` with a matching platform archive and fresh output names.

~~~sh
./build/gyeol-linux-x64 build examples/frontend.gy -o build/translate
./build/translate examples/contrast.txt build/contrast.gir
./build/gyeol-linux-x64 proof build/contrast.gir -o build/contrast.json
./build/gyeol-linux-x64 build build/contrast.gir -o build/contrast
./build/contrast 10752
~~~

~~~powershell
.\build\gyeol.exe build examples\frontend.gy -o build\translate.exe
.\build\translate.exe examples/contrast.txt build/contrast.gir
.\build\gyeol.exe proof build\contrast.gir -o build\contrast.json
.\build\gyeol.exe build build\contrast.gir -o build\contrast.exe
.\build\contrast.exe 10752
~~~

The last line prints `42`. The input is `0x2A00` and its two bytes are
42 and 0. Input `65280` gives 255. A negative input returns −1.

The translator creates a single [text GIR1 entry](target-v1.md#embedded-declarations).
The Gyeol compiler checks the contracts during `check`, `proof` and `build`.
Inspect `exports[0]` in `contrast.json`. The decoder compares the function
bytes with the reference on all 256 × 256 input pairs. A successful
translation alone does not establish the result.

* Change `a - b` in a copy to `a + b`. Translate again. The compiler
  rejects the result with S324 and the first counterexample `[1, 1]`.
  The expected value is 0 and the actual value is 2.
* Change the first range to `0..256`. The 65,792 pairs exceed the
  verification budget. The compiler reports `spec_budget` and produces
  no executable. It never substitutes sampling for an exhaustive check.
* An input outside a proved domain traps with R008 at the original call
  site. The reference, choice of domain and surrounding control flow
  still require review.

## Writing a program

Each function accepts zero or more signed i64 arguments and returns one
i64. The entry is `main`. Define functions in any order, including mutual
recursion. Use ASCII names and decimal integer literals. A `//` comment
runs to the end of its line. The translator reports half-open byte spans
in the source. No name can shadow a visible binding.

* `let` names an immutable value. Use `var` and assignment to update a word.
  `if`, `else if`, `else` and `while` take braced blocks. Each arm has
  its own local bindings. Every live path must return. Statements after an
  unconditional return are rejected.
* From low to high, precedence is `||`, `&&`, equality (`==` and `!=`),
  ordered comparisons (`<`, `<=`, `>` and `>=`), addition and subtraction,
  multiplication, division and remainder, then prefix `!` and `-`.
  Use parentheses for grouping. Nonzero is true. Comparisons and logical
  operations yield 0 or 1. The right operand of `&&` or `||` runs only
  when necessary. For example, `x == 0 || 100 / x > 2` never divides by zero.
* `let b = bytes(n);` creates a zero-filled local buffer. Read with `b[i]`
  and write with `b[i] = value;`. Each executed write checks 0 through 255.
  A value such as 300 produces R007 at the assignment. The low-level
  `to_u8` conversion still permits explicit truncation. Each buffer is
  released on scope exit, including early returns.
* A checked definition declares one to three inclusive signed ranges,
  followed by `@spec` and a result expression. It can use immutable
  bindings, a final return, `+`, `-`, `*`, unary minus, `min` and `max`.
  A reference may also use `/` and `%`. Names in the reference are the
  parameters. A program with inline checks reserves `min` and `max` as
  function names. The ordinary entry and its loops remain outside the
  straight-line profile. For a separate machine budget or a pre-existing
  checked symbol, [use an external declaration](../examples/brightness.txt)
  and `build-many` with the [corresponding Gyeol unit](../examples/brightness.gy).

The translator uses explicit stacks for expressions and control flow.
Branches pass the changed values of live variables as block arguments.
An arm that returned contributes no edge. Short-circuit operands occupy
different blocks, so a skipped computation cannot raise a runtime trap.
Both arms still undergo name, type and static memory checks.

## Independent references

In Gyeol itself, `@spec` works alone for a supported scalar or buffer
function. Declare each scalar range once before `result` in `@spec`.
A following `@machine_contract` can still limit bytes,
branches and instructions. A standalone proof reports actual instruction
counts without inventing user limits. [Supported signatures and arithmetic](kernel-abi.md)
still apply. A scalar formula has at most 32 terms in postfix form and
nesting depth at most 12. Its intermediates must fit signed i64.

For a buffer example, [the BMP filter](../examples/bmp.gy) specifies
`(29B + 150G + 77R + 128) / 256` and preservation of the fourth byte.
Its implementation uses SIMD shuffles, word operations and packing.
The verifier checks all 24 color bits for the channel calculation.
[Separate tests](../tests/binary.py) exercise the parser, row padding,
file handling and the 24-bit fallback.

## What the token counts measure

[Six paired programs](../bench/frontends.py) use the same tasks, inputs
and expected outputs. Both paths run on each of the 39 input tuples.
The checked pair also has identical proved bytes, ranges and case count.
We count complete source with `o200k_base`, including the declarations
and both implementations of the checked function. The example's opening
comment is omitted. The generated GIR and build commands are excluded.
| Task | Direct Gyeol | Translated language |
| --- | ---: | ---: |
| Greatest common divisor | 48 | 42 |
| Prime sieve | 79 | 82 |
| Collatz steps | 64 | 60 |
| Longest run of one bits | 77 | 73 |
| Leap year | 40 | 36 |
| Checked adjacent distance | 154 | 133 |
| **Total** | **462** | **426** |

Explicit signatures and updates cost 19 additional direct-source tokens
across these six programs compared with Preview 29. The high-level sources
are unchanged. These measurements cover 78 execution results and the
size of finished sources. No model participated in these trials. Reasoning
tokens, retries and model success rates remain unknown.

The [ten core cases](../bench/sources.json) also run under the previous
release using the same source bytes. All 39 inputs match on both compilers.
The previous parser stays out of the current executables. The historical
syntax comparisons in CI run from their pinned Preview 29 tree.

~~~sh
python3 -I -B -S bench/frontends.py --vocab PATH --save build/pairs.json
python3 -I -B -S bench/tokens.py --peer PATH_TO_PREVIOUS_COMPILER --vocab PATH
~~~

Omit `--vocab PATH` to run the correctness checks without counting source
tokens. Both tests check the digest of the supplied vocabulary.

[Bootstrap from Preview 29](selfhost.md#release-transition-policy) ·
[Preview 29 changes](https://github.com/SakkijarvenPolkka/GyeolNative/blob/v0.2.0-preview.29-dev/native/docs/changes.md)
