> Run these commands from the native directory.

# 결 / Gyeol 0.2.0-preview.29-dev · GPT

Generated from [language.json](native/docs/language.json). Run `python -I -B -S bootstrap/catalog.py --write` after an intentional spec update.

## Start

Use `build/gyeol.exe` on Windows x64 and `build/gyeol-linux-x64` on Linux x64. Run `context --budget 2000` before generating source.
Use `check FILE --json` for programs or `check --export FILE --json` for exports. Keep `@spec` and `@machine_contract`. Use `proof FILE -o NEW.json` for verified exports. Inspect the first diagnostic. Apply byte offsets to the original UTF-8 bytes. Check the source again before building.

## First contract

~~~gy
@spec { result: add(mul(x0, x1), x2) }
@machine_contract {
    target: x86_64 max_bytes: 32 max_stack: 0 max_branches: 0
    range0: 0 31 range1: 0 31 range2: 0 63
}
fn affine(value:i64, factor:i64, bias:i64)->i64 {
    let product = value * factor;
    return product + bias;
}

fn main()->i64 {
    return affine(12, 3, 5);
}
~~~

The executable prints 41. The same source can produce an object, header or proof for affine. Its reference covers 65,536 input tuples.
Read contractFailure and origin before editing. Preserve the declared ranges, result formula and resource limits unless the requested behavior changes.

## Language

- Use UTF-8, optional initial BOM, ASCII identifiers, // comments. Strings support \\, \", \n, \r, \t, \0. No Unicode normalization.
- Exactly one main takes 0..4 i64 arguments or 1..4 str arguments. A nullary main that uses arg_count or arg_text accepts up to 64 UTF-8 arguments. Return i64 for automatic decimal output, or unit for explicit print. A value path must return or exit. eprint writes a line to standard error. The exit(status) statement ends the process with 0..255 and no automatic output. Other status values raise R026. Timed builds reject exit (S326).
- let and parameters are immutable. var enables assignment. Local types can be inferred from the initializer. Conditions require bool. && and || short-circuit. Arguments evaluate once left to right.
- i64 wraps modulo 2^64. Division truncates toward zero. INT64_MIN/-1 wraps, remainder 0. Zero divisor raises R001. No implicit bool/int conversion.
- Bitwise &, |, ^ and ~ operate on all 64 bits of i64. << wraps, >> sign-extends and >>> zero-fills. All shift counts use count & 63, including negative counts. Addition binds tighter than shifts. Bitwise operations bind tighter than comparisons.
- Ranges ascend and exclude the upper bound. Both bounds evaluate once. Use else if or else { if ... } for nested conditions.
- UTF-8 byte counts differ from Unicode scalar counts. Indexing and slicing use zero-based scalar indices. Slice end is exclusive. stdin_text caches a complete redirected stream. bytes_text(view) copies the exact view into a UTF-8 str, preserving embedded zeroes and rejecting malformed input with R013.
- Arrays hold N values of one scalar or nominal struct type and have value semantics. array_replace returns a new value. Negative or out-of-range indices stop with R007. A mutable local supports xs[i]=v with the same checks and private value semantics.
- A statement assert(false) raises R008 even if a program declares a function called assert. The intrinsic is not a value. Other intrinsics can be shadowed.
- check-many and build-many only read explicitly listed files. A file can start with module M; then import N; declarations. Qualify imported calls as N.f(). Unnamed files share the entry namespace. Exactly one main there is the entry. Structs remain global. A qualified assert stays protected.
- File APIs accept ordinary relative paths below the working directory, with / or backslash separators. Existing directories and leading dots are allowed. Reject absolute paths, empty components, parent traversal, device names, and links during lookup. read_file checks UTF-8. read_bytes returns raw mutable bytes. write_file_new and write_bytes_new never overwrite and return false on a name collision. Invalid paths raise R018 and failed operations R019. This is not an OS sandbox.
- read_line includes LF when present and returns an empty str at EOF. stdin_bytes reads remaining redirected input into mutable bytes and returns an empty view after EOF. Mixing read_line, stdin_text and stdin_bytes raises R021. write_bytes sends the exact view to stdout without adding a newline. Timed builds reject these byte stream calls, read_line, write_file_new and write_bytes_new.
- has_sse2, has_sse41 and has_avx2 return runtime hardware flags. Branch explicitly to select an implementation. AVX2 also requires OSXSAVE and enabled XMM/YMM state.
- Declare builder b; inside a function. append(b,text) and append_join(b,separator,text) copy bytes into a geometric buffer. finish(b) returns an independent immutable str. A helper may borrow the builder for the duration of a call. Copying, indexing or returning it is invalid. str_join(sep,...) uses one temporary builder. write(text) emits UTF-8 without a line ending.
- The optimizer tracks resolved string assignments in for loops. It can append to one private builder when every read of that outer variable is the prefix of str_concat for a matching write and no other use observes it. Other uses, including aliases taken inside the loop, keep immutable snapshots. Text storage grows in stable OS mappings. The two unsigned 32-bit lengths in a str allow up to 4294967295 UTF-8 bytes in a result (R012). Storage exhaustion raises R014.
- Ordinary parameters and locals share the frame and code budgets. main and machine kernels keep a four-register ABI. Recursive call graphs and paths over 256 frames use the checked stack floor. R004 stops a call before it crosses the limit.
- The combined source limit is 2147483646 bytes including one separator per file boundary. Source, token and line storage grow on demand. Null limits still depend on representations, memory and OS argument size. Native .gy symbol tables have 174763 function slots including the entry slot, and 4194305 file slots. Final code and unwind storage may fill first.
- By-value arrays hold up to 2048 elements. Aggregate storage, spilled locals and wide call arguments share 4480 words per activation. String literals and constant tables share a paged read-only image within signed x86-64 displacement reach. Identical decoded literals share their record.
- Declare struct Point{x,y:i64}, equivalent to struct Point{x:i64,y:i64}. Point(2,3) constructs a value in declaration order. Access p.x. Use var for direct field writes. Parameters and let stay immutable. A checked collection element or a mutable fixed array element supports field writes. Nominal types never convert implicitly.
- Each struct owns a length word followed by 1..16 payload words. Scalar fields occupy eight bytes. @offset(N) chooses a distinct payload-relative byte offset divisible by eight from 0 to 120. A group shares its type and occupies successive words from its first offset. Default offset is declaration index times eight. Padding is zeroed.
- Result holds either Ok(i64) or Err(str). Check is_ok(r) and read value_or(r,defaultNumber) or error_or(r,defaultText). Fallbacks evaluate eagerly. There is no unchecked payload access.
- An optional @id("unique.name") before fn remains stable across renames and moves. Follow it with optional @intent("description"). IDs are 1..128 ASCII identifier, dot or hyphen bytes. Intents are one-line UTF-8, 1..2048 bytes without control characters, quotes or backslashes. Neither enters the executable string pool.
- str_slice keeps 256 small cursor slots separate from eight random-access index pages. Short moves up to 16 scalars in either direction use the resident cursor. Larger jumps use checkpoints every eight scalars. Eviction can cause rescanning. A direct byte_len(str_slice(...)) or codepoint_count(str_slice(...)) checks the same range without materializing a temporary. Other slices are immutable values.
- Local types and function result types may be omitted. A final outermost expression without a semicolon returns its value. All returns must agree. Fallthrough without a value infers unit. Inferred dependencies may be forward references. Annotate a result on every cycle and every machine kernel (S333). Parameter types remain explicit.
- A newline or closing brace can end a statement. Continuing operators bind across newlines. Use a semicolon before a negative final expression (S338), or write return. A new line beginning with [ subscripts an indexable value and can begin an array after a non-indexable value. Parentheses following a callable name bind as arguments. Use semicolons between statements on one line.
- xs[i] = v is supported on var arrays. Evaluate the index then the value exactly once, check unsigned bounds, and update the private snapshot. The ordering and R007 trap match array_replace. Parameters and let bindings remain immutable.
- Adjacent parameters can share their type, e.g. fn add(a,b:i64) = a+b. A single expression can follow = instead of a function block. End with a semicolon or on a new declaration line. All parameter types stay explicit.
- A compound update like a[f()] += g() evaluates and checks f() once, then reads the old element, evaluates g() once, applies i64 arithmetic and stores. An invalid index traps before evaluating g().
- Declare vec v:T or map m:K,T inside a block. Omitted types default to i64. K is i64 or str. T can be i64, f64, bool, str, fixed array, struct or Result. Byte views cannot be elements. Use vec v:str and map counts:str for UTF-8 word counts. Keys compare exact bytes including embedded NUL. Owners cannot be copied, stored in fields or returned. Parameters vec[T], map[K,T] and builder borrow a direct name until the call returns. Prefix a parameter type with mut to write. Multiple readers may share one owner. A writer must be its only borrower in the call. Arguments finish evaluating before callee borrows begin. Retrieved values are independent snapshots.
- v += x appends. Use v[i] or m[k] to read and v[i]=x or m[k]=x to write. Indexed compound updates accept i64 or f64 elements. Remainder requires i64. They read and check the old value before evaluating the right side. Missing keys start at zero only for compound updates. Arguments including the map_get_or fallback evaluate once left to right. Ordinary stores check after all operands. Out-of-range vector indices and empty pops trap R007. Missing map reads trap R024.
- Byte buffers and collections grow in separate, stable OS mappings. A call or proven temporary scope can rewind either cursor independently. Vectors and maps double from 8 slots. Clear keeps capacity. String keys are copied on insertion. Text values retain their own lifetime. Capacity arithmetic overflow traps R022. Invalid allocation sizes or unavailable storage trap R023. A timed second call starts with fresh cursors.
- An unbound _ on the left of _ = expr evaluates the value once and discards it. All effects and traps remain. A declared _ still names its binding.
- Use 0x or 0X for hexadecimal integers. The same signed i64 limits apply as for decimal integers. Exponents, floating literals and command line arguments stay decimal.
- File-scope const accepts a signed i64, f64, character or a table of integer and character literals. const T = [42,-1]; stores i64 values. const LUT: []u8 = [0,0xff]; packs one byte per element and requires 0..255. Each table has a length word and rounds its payload to eight bytes. Large i64 tables beyond the by-value limit support read-only bindings, indexing, length, sum and search. Forward references and local shadowing are allowed.
- Use [Row;N] for a fixed nominal array. N times the record width including header and padding must fit 2048 words. [Row(2);n] needs a literal n. The initializer runs once even for zero. Array copies include inline records. array_sum takes i64 or f64 arrays. A field store first checks its target. Recheck the target after the right side runs because a helper can move or remove the element.
- The compiler tracks escapes at loop boundaries, while tests and function returns. Eligible temporary text and local owner storage are released at iteration exit, break and continue. A possible escape can retain the entire region and still cause R014. Returning text preserves its backing storage. Discarded UTF-8 addresses invalidate the index. There is no manual release operation.
- Single quotes denote one Unicode scalar as i64. Character escapes include \', \", \\, \n, \r, \t and \0. Strings compare in unsigned UTF-8 byte order, including embedded NULs. No implicit case folding or normalization.
- Use @tailrec before fn for checked direct self calls. Write an explicit i64 or bool result and use only i64/bool parameters. Include a base return. Every self call must return directly (S340). Arguments evaluate once from left to right before simultaneous rebinding. This does not guarantee termination. Other recursion retains the stack guard.
- f64 uses nearest-even binary64 with gradual underflow and IEEE operations + - * / and sqrt_f64. Use 2.0 or 2e0. No implicit integer conversion. Infinity or NaN can result from arithmetic, including division by zero. NaN compares unequal even to itself. All ordered comparisons involving NaN are false. Literal overflow gives S110.
- to_f64 rounds a signed i64. trunc_i64 truncates towards zero, clamps overflows and returns 0 on NaN. f64_bits and f64_from_bits preserve all 64 bits. Arithmetic NaN payloads are unspecified. Use import real and print(real.text(x)) with stdlib/real.gy for output. main retains its i64 or unit result.
- For fixed arrays, T is one scalar or nominal struct and S is a scalar. [] is [i64;0]. Use [value;0] for other empty arrays. array_find and array_contains use scalar equality. Floating-point array_sum adds left to right starting with +0.0. Array arithmetic updates require i64 or f64. Only i64 supports remainder.
- Use @spec alone for a reference computation on a supported scalar or buffer function. Add @machine_contract for explicit resource limits. The verifier still decodes the complete exported symbol. A failed or undecidable requirement rejects every artifact.
- bytes(n) creates zero-filled storage. Use array_len(v) and v[i]. byte_slice(v,start,end) borrows [start,end) without copying and preserves mutability. Overlap is allowed. Empty views are valid. R007 rejects invalid bounds, indices and byte values outside 0..255. Views cannot escape their owner. Each descriptor uses 24 bytes. Payloads round up to 8 bytes in stable storage. Allocation failure stops with R023.
- GIR1 sizes its block, instruction, value and argument tables from the input. Extra arguments use checked stack space. Compiled image offsets, host command lines, register allocation and stack space still constrain programs. See docs/target-v1.md. The frontend uses check_u8 for byte stores. A value outside 0..255 traps with R007 when reached. Explicit GIR1 to_u8 keeps the low byte.
- Ordinary callers may invoke signed scalar contracts and byte kernels directly. A mutable byte view and a checked byte count supply the kernel arguments. R008 guards a scalar input against its declared range. The external C ABI relies on its caller and offers a debug header.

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
check --export FILE [--json]
check-many FILE ... [--json [--fix-suggestions]]
build FILE -o NEW [--timed] [--target OS]
build-many [--timed] -o NEW FILE ... [--target OS]
object|header|proof FILE.gy -o NEW
ir-pack|ir-dump FILE -o NEW
rebuild -o NEW [--target OS]
rebuild-seed -o NEW [--target OS]
rebuild-history -o NEW.exe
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

Windows output uses .exe. Never overwrite a build destination. Run rebuild from the compiler source directory. Both hosts assemble their own platform sources.
--timed executes a silent warmup then a measured invocation. The final output line is ticks and ticks per second.
context budgets are conservative UTF-8 byte ceilings from 32 to 1000000. They are not observed GPT token counts.
inspect reports machine byte intervals after a successful check. The offsetBasis identifies the executable or relocatable object. A module without main reports object offsets for exported symbols and no body interval for unexported helpers. reservedWords and finalReserved count the emitted frame extension in words. validationPeak includes call staging before optimization. argumentStaging counts peak staged arguments. remainingBeforeOptimization equals frameLimit minus validationPeak.
query returns direct dependencies, direct callers and transitive impact including the selected function. extract emits its exact declaration bytes without an extra line ending. Use module.name for a named module or @id for a stable target. Unknown selectors fail with S509.
Mixed .gy modules share one symbol table. build needs main. object, header and proof select contracted functions. check --export requires an export. build-many accepts an entry .gir followed by .gy modules for named calls to contracted byte regions and scalar functions, including checked signed arguments. A text GIR1 entry can also embed checked declarations after its records using a link byte count. Use check, build, object, header or proof. GIB1 has numeric calls only.

## Spans

- `offset` zero-based physical UTF-8 byte offset
- `line` one-based
- `column` one-based UTF-8 byte column, initial BOM excluded
- `span` [start,end) physical UTF-8 bytes
- `origin` Mapped file IDs are positive. Original [start,end) byte offsets use independent nonnegative i64 values. Runtime locations print file+1000:start:end.
- `fileIndex` one-based for multiple files
- `argIndex` one-based, null outside arguments
- `types` S305 expected and actual are type strings
- `arity` S307 expected and actual are counts
- `suggestions` S303/S306 and unknown named fields on a known struct (S329) return distinct {name,distance,compatible} suggestions. Single edits include adjacent swaps. Order by expected result type then ASCII. Independent inferred results are resolved before reporting. Compatibility is null for unresolved or unknown types. Multiple candidates are ambiguous. auto_fix is always false.
- `recovery` check and check-many with --json --fix-suggestions report up to 16 errors. Recover after an independent semicolon-delimited outer statement or move to another body. Lexing and header errors stop recovery. complete:false on failure. No writes.
- `inspect` Function, body and call spans use physical UTF-8 byte offsets. Functions have zero-based indices with main at 0. Names, module, optional id and intent, inferred types, fields, resolved call sites and ordinary host image offsets come from a complete check.
- `lifetimes` machine.lifetimes reports static loop counts for text release, potentially retaining text writes and local owner release. It has no runtime memory readings.
- `ir` machine.ir reports per-function analysis and actual scheduling decisions. See docs/backend.md for counters, scope and flags. Unscheduled operations keep ordinary checks.

## Limits

~~~json
{
  "sourceBytes": 2147483646,
  "sourceFiles": 4194305,
  "tokensIncludingEOF": null,
  "functions": 174763,
  "arguments": null,
  "activeSlots": null,
  "identifierBytes": 128,
  "arrayElements": 2048,
  "constantArrayPoolBytes": null,
  "stringLiteralPoolBytes": null,
  "computedArrayWordsPerFrame": 4480,
  "expressionDepth": 64,
  "blockDepth": 48,
  "bodyBytes": 65536,
  "codeBytes": 4194304,
  "textBytes": 4294967295,
  "textArenaBytes": null,
  "commandLineArgs": 64,
  "mainArguments": 4,
  "kernelArguments": 4,
  "structs": 128,
  "fields": 16,
  "vectorElements": null,
  "mapEntries": null,
  "collectionArenaBytes": null,
  "constants": null,
  "recordArrayPayloadWords": 2048
}
~~~

## Grammar

~~~ebnf
program = sourceUnit, {sourceUnit} ;
function = [identity], [intent], ["@tailrec"], [contracts], "fn", name, "(", [param,{",",param}], ")", ["->",result], functionBody ;
param = name,{",",name},":",(type | borrow) ;
type = scalar | "[", (scalar | structName), ";", uint, "]" | structName | "Result" | byteView ;
result = type | "unit" ;
block = "{", {stmt}, "}" ;
stmt = "builder",name,terminator | "vec",name,[":",type], terminator | "map",name,[":",("i64" | "str"),[",",type]],terminator | binding | update | invocation, terminator | "return", [expr], terminator | ("continue" | "break"), terminator | conditional | "while",expr,block | "for", name, "in", expr, "..", expr, block ;
binding = ("let" | "var"),name,[":",type],"=",expr,terminator ;
update = name, ["[",expr,"]"], [".",name], ("=" | "+=" | "-=" | "*=" | "/=" | "%="), expr, terminator ;
expr = operand, { binop, operand } ;
operand = { "!" | "-" | "~" }, primary, [ ("[",expr,"]",[".",name]) | (".",name) ] ;
primary = name | uint | decimal | character | string | "true" | "false" | invocation | array | "(",expr,")" ;
invocation = [moduleName,"."], name, "(", [expr,{",",expr}], ")" ;
array = "[", [expr, ({",",expr} | ";",uint)], "]" ;
binop = "||" | "&&" | "==" | "!=" | "<" | ">" | "<=" | ">=" | "|" | "^" | "&" | "<<" | ">>" | ">>>" | "+" | "-" | "*" | "/" | "%" ;
contract = "@machine_contract","{",field,{ [","],field },[","],"}" ;
field = name,":",(uint | name | "true" | "false") | inputRange ;
inputRange = ("range0" | "range1" | "range2" | "range3"),":",bound,bound ;
kernel = ("kernel" | "simd"), ("u16x8","{",{"let",name,[":","u16x8"],"=",expr,";"},"return",expr,";","}" | "u32","{","return",expr,";","}") | "asm",lane,"{",{instruction},"ret",[";"],"}" | "machine","x86_64","{",{hexbyte},"C3","}" ;
lane = "u16x8" | "u32" ;
instruction = name,name,",",(name | uint),(";" | newline) ;
name = asciiLetterOrUnderscore, {asciiLetterOrUnderscore | digit} ;
digits = digit,{digit} ;
uint = digits | ("0x" | "0X"),hexDigit,{hexDigit} ;
hexbyte = hexDigit,hexDigit ;
string = doubleQuote,{utf8ScalarOrEscape},doubleQuote ;
scalar = "i64" | "f64" | "bool" | "str" ;
struct = "struct", structName, "{", member, {",",member}, [","], "}" ;
structName = name ;
member = name,{",",name},":",scalar, ["@offset","(",uint,")"] ;
sourceUnit = ["module",moduleName,";"], {"import",moduleName,";"}, {constant | struct | function} ;
moduleName = name ;
identity = "@id(", doubleQuote, stableName, doubleQuote, ")" ;
intent = "@intent(", doubleQuote, intentText, doubleQuote, ")" ;
stableName = idCharacter, {idCharacter} ;
idCharacter = asciiLetterOrUnderscore | digit | "-" | "." ;
intentText = oneOrMorePrintableUtf8BytesExceptDoubleQuoteAndBackslash ;
functionBody = ("{", ( {stmt}, [expr] | kernel ), "}") | ("=",expr,equationEnd) ;
terminator = ";" | physicalNewlineAfterCompleteStatement | beforeClosingBrace ;
equationEnd = ";" | endOfFile | newlineBeforeNextDeclaration ;
constant = "const",name,("=", (["-"],(uint | decimal) | character | integerTable) | ":", "[", "]", "u8", "=", integerTable),";" ;
integerTable = "[",[integerEntry,{",",integerEntry}],"]" ;
integerEntry = ["-"],uint | character ;
conditional = "if",expr,block,["else",(block | conditional)] ;
character = singleQuote, utf8ScalarOrCharacterEscape, singleQuote ;
decimal = digits, (".",digits,[exponent] | exponent) ;
exponent = ("e" | "E"), ["+" | "-"], digits ;
byteView = "[","]",["mut"],"u8" ;
bound = ["-"],uint ;
borrow = ["mut"], ("builder" | "vec","[",type,"]" | "map","[",("i64" | "str"),",",type,"]") ;
~~~

Precedence from lowest to highest, `||`, `&&`, `== !=`, `< <= > >=`, `|`, `^`, `&`, `<< >> >>>`, `+ -`, `* / %`, `unary ! - ~`, `index`.

## Export grammar

~~~ebnf
contracts = spec,[contract] | contract,[spec] ;
export = contracts,"fn",name,"(",[exportParam,{",",exportParam}],")","->",exportType,"{",(mapKernel | kernel | bytesKernel | scalarBody),"}" ;
exportParam = name,{",",name},":",exportType ;
exportType = "i64" | "u32" | "u16x8" | "[","i64",";","8","]" | "*","mut","u8" | "usize" | "i32" ;
scalarBody = {"let",name,[":","i64"],"=",expr,terminator},"return",expr,terminator ;
mapKernel = "kernel",layout,"{",{"let",name,[":",layout],"=",expr,";"},"return",expr,";","}" ;
layout = "u8" | "u8x2" | "u8x4" | "u16" | "u16x2" | "u16x4" | "i16" | "i16x2" | "i16x4" ;
bytesKernel = "asm","bytes","{",["init","{",{instruction},"}"],"loop",uint,"{",{byteOp},"}",{"loop",uint,"{",{byteOp},"}"},"ret",";","}" ;
byteOp = instruction | "ld",width,name,",",name,",",uint,";" | "st",width,name,",",uint,",",name,";" ;
width = "u8" | "u16" | "u32" | "v128" ;
spec = "@spec","{",({inputRange,[","]},"result",":",formula | "layout",":",laneSpec),"}" ;
laneSpec = layout,["budget",":",("8" | "16" | "24")],("each",":",formula | "lanes",":","[",formula,{",",formula},"]") | "rgba8","rgb",":",formula,"alpha",":",formula | "pcm16","sample",":",formula ;
formula = "x" | "x0" | "x1" | "x2" | "x3" | "c" | "a" | "s" | bound | ("add" | "sub" | "mul" | "div" | "min" | "max" | "mod" | "band" | "bor" | "bxor"),"(",formula,",",formula,")" ;
~~~

## Intrinsics

~~~text
assert(bool)->unit
print(i64|bool|str)->unit
min(i64,i64)->i64
max(i64,i64)->i64
byte_len(str)->i64
codepoint_count(str)->i64
codepoint_at(str,i64)->i64
array_len([T;N])->i64
array_replace([T;N],i64,T)->[T;N]
array_sum([i64;N])->i64
array_contains([S;N],S)->bool
array_find([S;N],S)->i64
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
vec_len(vec)->i64
vec_get(vec,i64)->T
vec_pop(vec)->T
vec_push(vec,T)->unit
vec_set(vec,i64,T)->unit
vec_clear(vec)->unit
map_len(map)->i64
map_get(map,K)->T
map_get_or(map,K,T)->T
map_has(map,K)->bool
map_put(map,K,T)->unit
map_clear(map)->unit
to_f64(i64)->f64
trunc_i64(f64)->i64
f64_bits(f64)->i64
f64_from_bits(i64)->f64
sqrt_f64(f64)->f64
array_sum([f64;N])->f64
bytes(i64)->[]mut u8
array_len([]u8)->i64
array_len([]mut u8)->i64
read_bytes(str)->[]mut u8
write_bytes_new(str,[]u8)->bool
stdin_bytes()->[]mut u8
write_bytes([]u8)->unit
byte_slice([]u8,i64,i64)->[]u8
byte_slice([]mut u8,i64,i64)->[]mut u8
bytes_text([]u8)->str
eprint(i64|bool|str)->unit
exit(i64)->unit (terminal statement)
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

### stdlib/hangul.gy

~~~text
is_syllable(c:i64) = HANGUL_S_BASE<=c && c<HANGUL_S_BASE+HANGUL_S_COUNT
leading(c:i64) = HANGUL_L_BASE<=c && c<HANGUL_L_BASE+HANGUL_L_COUNT
vowel(c:i64) = HANGUL_V_BASE<=c && c<HANGUL_V_BASE+HANGUL_V_COUNT
trailing(c:i64) = HANGUL_T_FIRST<=c && c<HANGUL_T_FIRST+HANGUL_T_COUNT-1
compose(s:str)->str
decompose(s:str)->str
equivalent(a,b:str) = compose(a)==compose(b)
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

### stdlib/real.gy

~~~text
coefficient(m,e:i64)->[i64;90]
digits(a:[i64;90])
trailing(a:[i64;90])
digit(a:[i64;90], place:i64)
render(negative:bool, v, power:i64)->str
text(value:f64)->str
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
  "ordinaryFunctions": "Use one to three explicit i64 inputs and an i64 result. Bind immutable values with let, then return an expression using + - * & | ^, unary - or ~, min and max. Other calls, control flow, division and effects fail in this profile. Both application and external entry points use the same checked bytes.",
  "scalarSpec": "@spec { result: add(mul(x0,x1),x2) } uses input positions. Declare each inclusive signed i64 rangeN once, before result in @spec or in @machine_contract. For example, @spec { range0: -8 8 result: max(x0,0) } needs no machine annotation. The domain product must fit 65536 cases. Scalar literals, intermediates and results must fit signed i64. Overflow and division by zero reject the proof. The decoder evaluates actual register operations, including paired signed comparisons and conditional moves.",
  "expressionKernels": "One module can include scalar functions, ordinary callers, register leaves and in-place kernels. Choose kernel u8, u16 or i16, optionally with x2 or x4. Widen bytes using widen(data), compute in u16 lanes and use pack_sat to clamp signed words to 0..255. Read words with load(data). The compiler generates a 16-byte loop and an element-group tail.",
  "mapOperations": "Use splat(n), lane(i,n), shuffle(value,selectors) and the word operations. A shuffle selects within a group. The u16x8 leaf and mapped kernels share the expression graph, live-value scheduler and SIMD encoder. Maps may use XMM0..7 under the System V ABI. Register pressure that cannot be resolved without spilling reports S325.",
  "arithmeticSpec": "Use @spec { layout: u8 each: bxor(x,255) } or @spec { layout: u8x2 lanes: [x1,x0] }. A formula may use its own lane x and other lanes x0..x3 in its group. Per-output verification includes all dependencies of the decoded code and the formula. By default at most 16 bits per output are allowed. An explicit budget of 8, 16 or 24 bits sets the limit. The compiler also limits total module work. Legacy rgba8 and pcm16 layouts remain supported.",
  "freestanding": "object, header and proof export the same contracted System V AMD64 functions. Other functions in the module are checked and stay private. A byte kernel has type (*mut u8,usize)->i32. An external caller owns the storage. See docs/memory.md and docs/kernel-abi.md.",
  "scope": "proof covers the entire exported symbol through RET, including in-place guards, body and tails. Implicit return-address access, call adapters and work outside the symbol are excluded. Ordinary inspect leaf metrics do not cover caller loops.",
  "sse2": "1..4 matching [i64;8] low-16-bit lanes or [i64;2] packed little endian. XMM0..3 in order, XMM0 output, XMM4..5 scratch. Only initialized registers may be read.",
  "u32": "Application leaves truncate two i64 parameters. Exports use two explicit u32 inputs. Both take EDI and ESI and return EAX. sub_sat(a,b) saturates to zero.",
  "registers": "Register leaves use asm u16x8, asm u32 or machine x86_64 without memory or branches. Exported asm bytes kernels support a borrowed slice, fixed-stride loops, eax and xmm0..7. Machine tokens are checked and re-encoded.",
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
    "movdqa",
    "psrlw",
    "psraw",
    "psllw"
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
    "eq_words",
    "shr_words",
    "sar_words",
    "shl_words"
  ],
  "constraints": [
    "target",
    "max_bytes",
    "max_stack",
    "max_branches",
    "allow_heap",
    "allow_calls",
    "allow_spill",
    "require_simd",
    "max_instructions"
  ],
  "lowering": "In applications, acyclic calls to validated SIMD leaves of at most 32 operations can be inlined. Simple single-update range loops keep the accumulator and read-only inputs in XMM registers. Zero iterations preserve all i64 bits. Other shapes retain per-call conversion or the regular ABI.",
  "immediate": "Shift counts are literal unsigned bytes (0..255). Counts >=16 zero each u16 for logical shifts and replicate its sign for arithmetic right shift. No masking to 4 bits.",
  "verification": "The decoder checks bytes through final RET and rejects unsupported or incomplete instructions with S324. max_instructions, max_stack and max_branches are upper bounds. True allow_* permits an effect without requiring it. Current leaves use zero stack bytes, branches, heap allocations, calls and spills. Count each physical instruction including RET. A compare and conditional move count as two. The instruction limit is optional. require_simd needs a vector instruction for leaves. In asm bytes it needs a computed vector store for every store of each loop with stride >=16 and at least one such loop. inspect reports machine.proof for each application leaf. checkedFields is a bit mask in constraints order, least significant first.",
  "wordMap": "kernel i16 loads a signed little-endian word with load(data). Use i16 locals, splat(0..65535) for raw bit patterns, signed add_sat/sub_sat/mul_hi and word operations. Each iteration processes 16 or 2 bytes. In a pcm16 spec, s is signed. Formulas use literals 0..65535 and 32-bit signed intermediates (nonnegative for rgba8). Division truncates toward zero."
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

~~~text
fn main(){vec v;vec_push(v,21);vec_set(v,0,42);vec_pop(v)}
~~~
{"output":"42"}

~~~text
fn main(){map m;map_put(m,-1,42);map_get_or(m,-1,0)}
~~~
{"output":"42"}

~~~text
fn main() = (5 << 3) | 2
~~~
{"output":"42"}

~~~text
const MASK=255; fn main()=298&MASK
~~~
{"output":"42"}

~~~text
fn main(){vec v:str;v+="결";map m:str;m[v[0]]+=42;m["결"]}
~~~
{"output":"42"}

~~~text
struct Row{x:i64}
fn main(){var v=[Row(1);2];v[1].x+=41;v[1].x}
~~~
{"output":"42"}

~~~text
fn main() = trunc_i64(sqrt_f64(1764.0))
~~~
{"output":"42"}

~~~text
fn main(){var x=[0.5,1.5]; x[0]*=5.0; trunc_i64(array_sum(x))}
~~~
{"output":"4"}

~~~text
@spec { result: add(mul(x0, x1), x2) }
@machine_contract {
    target: x86_64 max_bytes: 32 max_stack: 0 max_branches: 0
    range0: 0 31 range1: 0 31 range2: 0 63
}
fn affine(value:i64, factor:i64, bias:i64)->i64 {
    let product = value * factor;
    return product + bias;
}

fn main()->i64 {
    return affine(12, 3, 5);
}
~~~
{"output":"41"}

## Unsupported by the core

unrestricted assembly, network, OS sandbox, ARM64, WASM, escaping owners and overlapping mutable owner arguments, map deletion
