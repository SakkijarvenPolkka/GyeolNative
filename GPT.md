> Run these commands from the native directory.

# 결 / Gyeol 0.2.0-preview.15 · GPT

Generated from [language.json](native/docs/language.json). Run `python -I -B -S bootstrap/catalog.py --write` after an intentional spec update.

## Start

Use `build/gyeol.exe` on Windows x64 and `build/gyeol-linux-x64` on Linux x64. Run `context --budget 2000` before generating source.
Use `check FILE --json` and inspect the first diagnostic. Apply byte offsets to the original UTF-8 bytes. Check the source again before building.

## Language

- Use UTF-8, optional initial BOM, ASCII identifiers, // comments. Strings support \\, \", \n, \r, \t, \0. No Unicode normalization.
- Exactly one main takes 0..4 i64 arguments or 1..4 str arguments. A nullary main that uses arg_count or arg_text accepts up to 64 UTF-8 arguments. Return i64 for automatic decimal output, or unit for explicit print. Every value path must return.
- let and parameters are immutable. var enables assignment. Local types can be inferred from the initializer. Conditions require bool. && and || short-circuit. Arguments evaluate once left to right.
- i64 wraps modulo 2^64. Division truncates toward zero. INT64_MIN/-1 wraps, remainder 0. Zero divisor raises R001. No implicit bool/int conversion.
- Ranges ascend and exclude the upper bound. Both bounds evaluate once. Use else { if ... } for a nested condition.
- UTF-8 byte counts differ from Unicode scalar counts. Indexing and slicing use zero-based scalar indices. Slice end is exclusive. stdin_text caches a complete redirected stream.
- Arrays hold N i64 elements and have value semantics. array_replace returns a new value. Negative or out-of-range indices stop with R007. A mutable local supports xs[i]=v with the same checks and private value semantics.
- A statement assert(false) raises R008 even if a program declares a function called assert. The intrinsic is not a value. Other intrinsics can be shadowed.
- check-many and build-many only read explicitly listed files. A file can start with module M; then import N; declarations. Qualify imported calls as N.f(). Unnamed files share the entry namespace. Exactly one main there is the entry. Structs remain global. A qualified assert stays protected.
- read_file and write_file_new accept one local basename, no separators, no leading dot, 1..240 UTF-8 bytes. Text reads are checked, existing output files are never overwritten. Creation returns false on collision. Other failures stop with R018 or R019. This restriction is not an OS sandbox.
- read_line reads a redirected UTF-8 stream and includes the LF when present. Empty str indicates EOF. Do not combine with stdin_text. A timed build rejects read_line and write_file_new because warmup would consume input or repeat side effects.
- has_sse2, has_sse41 and has_avx2 return runtime hardware flags. Branch explicitly to select an implementation. AVX2 also requires OSXSAVE and enabled XMM/YMM state.
- Declare builder b; inside a function. append(b,text) and append_join(b,separator,text) copy bytes into a geometric buffer. finish(b) returns an independent immutable str. The builder cannot be copied, returned, indexed or passed to user functions. str_join(sep,...) uses one temporary builder. write(text) emits UTF-8 without a line ending.
- The compiler recognizes a fresh empty var s immediately followed by a for loop containing only s = str_concat(s, part); with no other uses of s and no function or struct overriding str_concat. Arbitrary concatenations retain immutable copies. All text uses the same 32 MiB arena and 1 MiB result limit.
- Ordinary functions take up to eight parameters. main and machine kernels keep a four-register ABI. Recursive call graphs and paths over 256 frames use the checked stack floor. R004 stops a call before it crosses the limit.
- Source indexing grows on demand above 262144 tokens or 1048576 newlines. Fixed arrays up to 2048 elements use checked frame storage for large literals. The separate 4480-word activation, constant pool and emitted code limits still apply.
- Declare struct Point{x,y:i64}, equivalent to struct Point{x:i64,y:i64}. Point(2,3) constructs a value in declaration order. Access p.x. Fields are immutable. Assign a complete replacement value. Nominal types never convert implicitly.
- Each struct owns a length word followed by 1..16 payload words. Scalar fields occupy eight bytes. @offset(N) chooses a distinct payload-relative byte offset divisible by eight from 0 to 120. A group shares its type and occupies successive words from its first offset. Default offset is declaration index times eight. Padding is zeroed.
- Result holds either Ok(i64) or Err(str). Check is_ok(r) and read value_or(r,defaultNumber) or error_or(r,defaultText). Fallbacks evaluate eagerly. There is no unchecked payload access.
- An optional @id("unique.name") before fn remains stable across renames and moves. Follow it with optional @intent("description"). IDs are 1..128 ASCII identifier, dot or hyphen bytes. Intents are one-line UTF-8, 1..2048 bytes without control characters, quotes or backslashes. Neither enters the executable string pool.
- str_slice keeps 256 small cursor slots separate from eight random-access index pages. Short moves up to 16 scalars in either direction use the resident cursor. Larger jumps use checkpoints every eight scalars. Eviction can cause rescanning. A direct byte_len(str_slice(...)) or codepoint_count(str_slice(...)) checks the same range without materializing a temporary. Other slices are immutable values.
- Local types and function result types may be omitted. A final outermost expression without a semicolon returns its value. All returns must agree. Fallthrough without a value infers unit. Inferred dependencies may be forward references. Annotate a result on every cycle and every machine kernel (S333). Parameter types remain explicit.
- A statement can end at a physical newline or a closing brace after its full expression. A continuing operator binds across lines. Write an explicit semicolon between statements on one line and inside a kernel where required. A bare return before another statement needs a semicolon.
- xs[i] = v is supported on var arrays. Evaluate the index then the value exactly once, check unsigned bounds, and update the private snapshot. The ordering and R007 trap match array_replace. Fields and parameters remain immutable.
- Adjacent parameters can share their type, e.g. fn add(a,b:i64) = a+b. A single expression can follow = instead of a function block. End with a semicolon or on a new declaration line. All parameter types stay explicit.
- A compound update like a[f()] += g() evaluates and checks f() once, then reads the old element, evaluates g() once, applies i64 arithmetic and stores. An invalid index traps before evaluating g().

## CLI

### both

~~~text
--version
--help
spec --json
capabilities --json
context --budget N
stdlib --json
examples --compact
explain array
explain S305
check FILE [--json [--fix-suggestions]]
check-many FILE ... [--json --fix-suggestions]
build FILE -o NEW [--timed] [--target OS]
build-many [--timed] -o NEW FILE ... [--target OS]
rebuild -o NEW
inspect FILE ... [--symbols] [--json]
query FILE ... --function NAME|@ID
extract FILE ... --function NAME|@ID
~~~

### windowsOnly

~~~text
run FILE [i64 ...]
run-text FILE [TEXT ...]
test FILE ...
~~~

Windows output uses .exe. Never overwrite a build destination. Run rebuild from the compiler source directory. Windows needs platform/windows-x64.gyl.
--timed executes a silent warmup then a measured invocation. The final output line is ticks and ticks per second.
context budgets are conservative UTF-8 byte ceilings from 32 to 1000000. They are not observed GPT token counts.
inspect emits JSON after a successful check. Use the same source order and default host build to interpret machine body and optional leaf ranges in the ordinary output image. reservedWords counts per-frame aggregate storage.
query returns direct dependencies, direct callers and transitive impact including the selected function. extract emits its exact declaration bytes without an extra line ending. Use module.name for a named module or @id for a stable target. Unknown selectors fail with S509.

## Spans

- `offset` zero-based physical UTF-8 byte offset
- `line` one-based
- `column` one-based UTF-8 byte column, initial BOM excluded
- `span` [start,end) physical UTF-8 bytes
- `fileIndex` one-based for multiple files
- `argIndex` one-based, null outside arguments
- `types` S305 expected and actual are type strings
- `arity` S307 expected and actual are counts
- `suggestions` S303/S306 and unknown named fields on a known struct (S329) return distinct {name,distance,compatible} suggestions. Single edits include adjacent swaps. Order by expected result type then ASCII. Independent inferred results are resolved before reporting. Compatibility is null for unresolved or unknown types. Multiple candidates are ambiguous. auto_fix is always false.
- `recovery` check and check-many with --json --fix-suggestions report up to 16 errors. Recover after an independent semicolon-delimited outer statement or move to another body. Lexing and header errors stop recovery. complete:false on failure. No writes.
- `inspect` Function, body and call spans use physical UTF-8 byte offsets. Functions have zero-based indices with main at 0. Names, module, optional id and intent, inferred types, fields, resolved call sites and ordinary host image offsets come from a complete check.

## Limits

~~~json
{
  "sourceBytes": 4194304,
  "sourceFiles": 64,
  "tokensIncludingEOF": 1048576,
  "functions": 1024,
  "arguments": 8,
  "activeSlots": 32,
  "identifierBytes": 128,
  "arrayElements": 2048,
  "constantArrayPoolBytes": 8192,
  "stringLiteralPoolBytes": 16384,
  "computedArrayWordsPerFrame": 4480,
  "expressionDepth": 64,
  "blockDepth": 48,
  "bodyBytes": 65536,
  "codeBytes": 4194304,
  "textBytes": 1048576,
  "textArenaBytes": 33554432,
  "commandLineArgs": 64,
  "mainArguments": 4,
  "kernelArguments": 4,
  "structs": 128,
  "fields": 16
}
~~~

## Grammar

~~~ebnf
program = sourceUnit, {sourceUnit} ;
function = [identity], [intent], [contract], "fn", name, "(", [param,{",",param}], ")", ["->",result], functionBody ;
param = name,{",",name},":",type ;
type = scalar | "[", "i64", ";", uint, "]" | structName | "Result" ;
result = type | "unit" ;
block = "{", {stmt}, "}" ;
stmt = "builder",name,terminator | binding | update | invocation, terminator | "return", [expr], terminator | ("continue" | "break"), terminator | "if", expr, block, ["else",block] | "while",expr,block | "for", name, "in", expr, "..", expr, block ;
binding = ("let" | "var"),name,[":",type],"=",expr,terminator ;
update = name, ["[",expr,"]"], ("=" | "+=" | "-=" | "*=" | "/=" | "%="), expr, terminator ;
expr = operand, { binop, operand } ;
operand = { "!" | "-" }, primary, [ ("[",expr,"]") | (".",name) ] ;
primary = name | uint | string | "true" | "false" | invocation | array | "(",expr,")" ;
invocation = [moduleName,"."], name, "(", [expr,{",",expr}], ")" ;
array = "[", [expr, ({",",expr} | ";",uint)], "]" ;
binop = "||" | "&&" | "==" | "!=" | "<" | ">" | "<=" | ">=" | "+" | "-" | "*" | "/" | "%" ;
contract = "@machine_contract","{",field,{ [","],field },[","],"}" ;
field = name,":",(uint | name | "true" | "false") ;
kernel = ("kernel" | "simd"),lane,"{","return",expr,";","}" | "asm",lane,"{",{instruction},"ret",[";"],"}" | "machine","x86_64","{",{hexbyte},"C3","}" ;
lane = "u16x8" | "u32" ;
instruction = name,name,",",name,(";" | newline) ;
name = asciiLetterOrUnderscore, {asciiLetterOrUnderscore | digit} ;
uint = digit,{digit} ;
hexbyte = hexDigit,hexDigit ;
string = doubleQuote,{utf8ScalarOrEscape},doubleQuote ;
scalar = "i64" | "bool" | "str" ;
struct = "struct", structName, "{", member, {",",member}, [","], "}" ;
structName = name ;
member = name,{",",name},":",scalar, ["@offset","(",uint,")"] ;
sourceUnit = ["module",moduleName,";"], {"import",moduleName,";"}, {struct | function} ;
moduleName = name ;
identity = "@id(", doubleQuote, stableName, doubleQuote, ")" ;
intent = "@intent(", doubleQuote, intentText, doubleQuote, ")" ;
stableName = idCharacter, {idCharacter} ;
idCharacter = asciiLetterOrUnderscore | digit | "-" | "." ;
intentText = oneOrMorePrintableUtf8BytesExceptDoubleQuoteAndBackslash ;
functionBody = ("{", ( {stmt}, [expr] | kernel ), "}") | ("=",expr,equationEnd) ;
terminator = ";" | physicalNewlineAfterCompleteStatement | beforeClosingBrace ;
equationEnd = ";" | endOfFile | newlineBeforeNextDeclaration ;
~~~

Precedence from lowest to highest, `||`, `&&`, `== !=`, `< <= > >=`, `+ -`, `* / %`, `unary ! -`, `index`.

## Intrinsics

~~~text
assert(bool)->unit
print(i64|bool|str)->unit
min(i64,i64)->i64
max(i64,i64)->i64
byte_len(str)->i64
codepoint_count(str)->i64
codepoint_at(str,i64)->i64
array_len([i64;N])->i64
array_replace([i64;N],i64,i64)->[i64;N]
array_sum([i64;N])->i64
array_contains([i64;N],i64)->bool
array_find([i64;N],i64)->i64
stdin_text()->str
str_concat(str,str)->str
str_slice(str,i64,i64)->str
int_text(i64)->str
char_text(i64)->str
arg_count()->i64
arg_text(i64)->str
read_file(str)->str
write_file_new(str,str)->bool
read_line()->str
has_sse2()->bool
has_sse41()->bool
has_avx2()->bool
append(builder,str)->unit
append_join(builder,str,str)->unit
finish(builder)->str
str_join(str,str...)->str
write(str)->unit
Ok(i64)->Result
Err(str)->Result
is_ok(Result)->bool
value_or(Result,i64)->i64
error_or(Result,str)->str
~~~

## Source libraries for build-many

### stdlib/decimal.gy

~~~text
decimal_digit(c: i64) -> bool
decimal_parse(s: str) -> [i64; 2]
~~~

### stdlib/expression.gy

~~~text
calc_number(s: str, start: i64, neg: bool) -> [i64; 3]
calc_atom(s: str, start: i64, depth: i64) -> [i64; 3]
calc_product(s: str, start: i64, depth: i64) -> [i64; 3]
calc_sum(s: str, start: i64, depth: i64) -> [i64; 3]
calculate(s: str) -> [i64; 3]
calc_reason(code: i64) -> str
~~~

### stdlib/json.gy

~~~text
json_error(code: i64, at: i64) -> [i64; 4]
json_quad(s: str, start: i64) -> [i64; 2]
json_string(s: str, start: i64) -> [i64; 4]
json_digits(s: str, start: i64) -> i64
json_number(s: str, start: i64) -> [i64; 4]
json_literal(s: str, start: i64, word: str, kind: i64) -> [i64; 4]
json_container(s: str, start: i64, depth: i64, object: bool) -> [i64; 4]
json_value(s: str, start: i64, depth: i64) -> [i64; 4]
json_check(s: str) -> [i64; 4]
json_kind(kind: i64) -> str
~~~

### stdlib/ledger.gy

~~~text
ledger(s: str) -> [i64; 3]
~~~

### stdlib/lines.gy

~~~text
line_end(s: str, start: i64) -> i64
line_text(s: str, start: i64, end: i64) -> str
~~~

### stdlib/text.gy

~~~text
text_at(s: str, i: i64) -> i64
text_space(c: i64) -> bool
text_skip_space(s: str, start: i64) -> i64
text_matches(s: str, part: str, start: i64) -> bool
text_find(s: str, part: str, start: i64) -> i64
text_starts(s: str, part: str) -> bool
text_ends(s: str, part: str) -> bool
text_count(s: str, part: str) -> i64
~~~

## Machine kernels

~~~json
{
  "scope": "Leaf only. Excludes conversion, storage, calls from wrappers, implicit RET stack access and the rest of the image.",
  "sse2": "1..4 matching [i64;8] low-16-bit lanes or [i64;2] packed little endian. XMM0..3 in order, XMM0 output, XMM4..5 scratch. Only initialized registers may be read.",
  "u32": "Two i64 parameters truncated to EDI, ESI. Return zero-extended EAX. sub_sat(a,b) saturates to zero.",
  "registers": "Use asm u16x8, asm u32 or machine x86_64. Machine tokens are checked and re-encoded. No arbitrary addresses, system calls, memory operands or branches.",
  "operations": [
    "psubusw",
    "paddusw",
    "psubw",
    "paddw",
    "pmullw",
    "pand",
    "por",
    "pxor",
    "pcmpeqw",
    "movdqa"
  ],
  "expressions": [
    "sub_sat",
    "add_sat",
    "sub_wrap",
    "add_wrap",
    "mul_lo",
    "and_bits",
    "or_bits",
    "xor_bits",
    "eq_words"
  ],
  "constraints": [
    "target",
    "max_bytes",
    "max_stack",
    "max_branches",
    "allow_heap",
    "allow_calls",
    "allow_spill",
    "require_simd"
  ],
  "lowering": "Acyclic calls to validated SIMD leaves of at most 32 operations can be inlined. Simple single-update range loops keep the accumulator and read-only inputs in XMM registers. Zero iterations preserve all i64 bits. Other shapes retain per-call conversion or the regular ABI."
}
~~~

## Examples

~~~text
fn main()->i64{return 42;}
~~~
{"output":"42"}

~~~text
fn main(n:i64)->i64{var s:i64=0;for i in 0..n{s+=i;}return s;}
~~~
{"args":["5"],"output":"10"}

~~~text
fn main()->unit{print(codepoint_count("결"));}
~~~
{"output":"1"}

~~~text
fn main()->i64{let x:[i64;2]=[4,7];return array_replace(x,1,9)[1];}
~~~
{"output":"9"}

~~~text
fn main()->unit{print(str_concat("input=",stdin_text()));}
~~~
{"stdin":"hello","output":"input=hello"}

~~~text
fn main(a:str,b:str)->i64{return codepoint_count(a)+byte_len(b);}
~~~
{"args":["\uc11c\uc6b8","\uacb0"],"output":"5"}

~~~text
fn main()->unit{print(arg_text(1));}
~~~
{"args":["one","two"],"output":"two"}

~~~text
fn main()->unit{builder b;append(b,"a");append_join(b,",","b");write(finish(b));}
~~~
{"output":"a,b"}

~~~text
struct P{x:i64,y:i64} fn main()->i64{let p=P(3,4);return p.x+p.y;}
~~~
{"output":"7"}

~~~text
fn main()->i64{let r=Ok(42);return value_or(r,0);}
~~~
{"output":"42"}

~~~text
fn main(n:i64){var total=0
for i in 0..n{total+=i}
total}
~~~
{"args":["5"],"output":"10"}

~~~text
fn main(){var a=[1,2];let copy=a;a[0]=40;a[0]+copy[1]}
~~~
{"output":"42"}

~~~text
fn main(){inc(41)} fn inc(n:i64){n+1}
~~~
{"output":"42"}

~~~text
fn add(a,b:i64) = a+b
fn main() = add(17,25)
~~~
{"output":"42"}

~~~text
fn main(){var a=[21];a[0]*=2;a[0]}
~~~
{"output":"42"}

## Unsupported by the core

f64, unrestricted assembly, dynamic arrays, network, OS sandbox, ARM64, WASM
