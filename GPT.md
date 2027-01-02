> Run these commands from the native directory.

# 결 / Gyeol 0.2.0 · GPT

Generated from [language.json](native/docs/language.json). Run `python -I -B -S bootstrap/catalog.py --write` after an intentional spec update.

## Start

Use `build/gyeol.exe` on Windows x64 and `build/gyeol-linux-x64` on Linux x64. Run `context --budget 2000` before generating source.
Use check FILE --json and verify FILE -o IMAGE with an independently approved policy. Read docs/closed-project.md. For standalone exports use dev check --export FILE --json. Keep `@spec` and `@machine_contract`. Use `proof FILE -o NEW.json` for closed projects. Inspect the first diagnostic. Apply byte offsets to the original UTF-8 bytes. Check the source again before building.

## First contract

This standalone example uses dev check and dev build. See examples/certified-bill for a closed project.

~~~gy
@spec { range0: 0 31 range1: 0 31 range2: 0 63 result: add(mul(x0, x1), x2) }
@machine_contract {
    target: x86_64 max_bytes: 32 max_stack: 0 max_branches: 0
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
- On a hosted target, exactly one main takes 0..4 i64 arguments or 1..4 str arguments. A nullary main that uses arg_count or arg_text accepts up to 64 UTF-8 arguments. Return i64 for automatic decimal output, or unit for explicit print. A value path must return or exit. eprint writes a line to standard error. The exit(status) statement ends the process with 0..255 and no automatic output. Other status values raise R026. Timed builds reject exit (S326).
- Parameters and let bindings are immutable. Use var for assignment. An initializer determines the local type. A type annotation checks a required type or restricts a mutable view to read-only access. Conditions require bool. && and || short-circuit. Arguments evaluate once from left to right.
- i64 wraps modulo 2^64. Division truncates toward zero. INT64_MIN/-1 wraps, remainder 0. Zero divisor raises R001. No implicit bool/int conversion.
- Bitwise &, |, ^ and ~ operate on all 64 bits of i64. << wraps, >> sign-extends and >>> zero-fills. All shift counts use count & 63, including negative counts. Addition binds tighter than shifts. Bitwise operations bind tighter than comparisons.
- Ranges ascend and exclude the upper bound. Both bounds evaluate once. The induction variable is immutable. In an ordinary function without a contract, adding else if arms to a flat chain does not increase block depth. A final else is optional. In a standalone scalar @spec, each decision counts toward the depth limit. Test conditions once in order until the first true one. Each arm has its own braced scope.
- UTF-8 byte counts differ from Unicode scalar counts. Indexing and slicing use zero-based scalar indices. Slice end is exclusive. stdin_text caches a complete redirected stream. bytes_text(view) copies the exact view into a UTF-8 str, preserving embedded zeroes and rejecting malformed input with R013.
- Fixed arrays have value semantics. Use one scalar or scalar-only record type, or a supported named lane vector. array_replace returns a new value. Negative or out-of-range indices stop with R007. A mutable local supports xs[i]=v with the same checks and private value semantics.
- A statement assert(false) raises R008 even if a program declares a function called assert. The intrinsic is not a value. Other intrinsics can be shadowed.
- check-many and build-many only read explicitly listed files. A file can start with module M; then import N; declarations. Qualify imported calls as N.f(). Unnamed files share the entry namespace. Exactly one main there is the entry. Structs remain global. A qualified assert stays protected.
- File APIs accept ordinary relative paths below the working directory, with / or backslash separators. Existing directories and leading dots are allowed. Reject absolute paths, empty components, parent traversal, device names, and links during lookup. read_file checks UTF-8. read_bytes returns raw mutable bytes. read_bytes_at(path,offset,count) reads exactly count bytes from a nonnegative i64 byte offset into a fresh mutable view. Out-of-file ranges raise R019. A zero count at EOF is valid. write_file_new and write_bytes_new never overwrite and return false on a name collision. Invalid paths raise R018 and failed operations R019. This is not an OS sandbox.
- read_line includes LF when present and returns an empty str at EOF. stdin_bytes reads remaining redirected input into mutable bytes and returns an empty view after EOF. Mixing read_line, stdin_text and stdin_bytes raises R021. write_bytes sends the exact view to stdout without adding a newline. Timed builds reject these byte stream calls, read_line, write_file_new and write_bytes_new.
- has_sse2, has_sse41 and has_avx2 return runtime hardware flags. Branch explicitly to select an implementation. AVX2 also requires OSXSAVE and enabled XMM/YMM state.
- Declare builder b; inside a function. append(b,text) and append_join(b,separator,text) copy bytes into a geometric buffer. finish(b) returns an independent immutable str. A helper may borrow the builder for the duration of a call. Copying, indexing or returning it is invalid. str_join(sep,...) uses one temporary builder. write(text) emits UTF-8 without a line ending.
- The optimizer tracks resolved string assignments in for loops. It can append to one private builder when every read of that outer variable is the prefix of str_concat for a matching write and no other use observes it. Other uses, including aliases taken inside the loop, keep immutable snapshots. Text storage grows in stable OS mappings. The two unsigned 32-bit lengths in a str allow up to 4294967295 UTF-8 bytes in a result (R012). Storage exhaustion raises R014.
- Ordinary parameters and locals share the frame and code budgets. main keeps its four-argument limit. Scalar integer leaves use six argument registers followed by incoming stack slots. Recursive call graphs and paths over 256 frames use the checked stack floor. R004 stops a call before it crosses the limit.
- A signed 64-bit one-based EOF allows up to 9223372036854775806 input bytes, including physical BOMs and one separator per file boundary. Offsets, lines and byte columns are independent signed 64-bit values. A source needs contiguous address space. Token and line storage grow on demand. Null limits still depend on representations, memory and OS argument size. Native .gy function records, call chains, source files and module rows grow on demand in sparse pages. Final code and unwind storage may fill first.
- For ordinary .gy functions, limits.bodyBytes includes entry and return code and excludes alignment between functions. The Preview 37 layout covers up to 4 MiB of code with every function at most 64 KiB. Larger functions and code storage grow on demand. Hosted x86-64 uses extended PC-relative transfers as needed. Common image sizes and offsets use checked nonnegative i64 values. ELF64 consumes this placement directly. PE32+ and EFI require representable DWORD fields after alignment. Every declared machine budget still applies.
- By-value arrays hold up to 2048 elements. Frame storage for aggregate copies, spilled locals and wide calls follows actual demand within signed displacement reach and available stack. String literals and constant tables share a paged read-only image within signed x86-64 displacement reach. Identical decoded literals share their record.
- Declare struct Point{x:i64,y:i64}. Point(2,3) constructs a value in declaration order. Read p.x and use var for field writes. A checked collection element or mutable fixed array element supports field writes. Nominal types never convert implicitly.
- Each scalar-only struct owns a length word followed by 1..16 payload words. Scalar fields occupy eight bytes. @offset(N) chooses a distinct payload-relative byte offset divisible by eight from 0 to 120. Default offset is declaration index times eight. Padding is zeroed.
- Use struct Header @layout { tag:u8, length:u32, next:i64 } to describe external memory. Its fields share the raw pointer widths (u8, u16, u32, i32, i64). Each starts at the next multiple of its width. @offset(N) may leave a larger aligned gap. Round the size up to the widest field. The optional @layout(16,8) checks the resulting size and alignment in bytes. The size must fit positive i64. Fixed arrays of these fields use a literal count of 1..4095 and require a checked index. Add @packed after @layout or its dimensions to select byte alignment and permit unaligned fields.
- Layout declarations have no length word, constructors or value instances. They share the struct and field limits. sizeof(Header), alignof(Header) and offsetof(Header,length) give compile-time i64 byte counts (16, 8 and 4 here), also as const initializers. inspect reports payloadBytes, alignmentBytes and field offsetBytes. Raw pointer use still requires @unsafe.
- Result holds either Ok(i64) or Err(str). Check is_ok(r) and read value_or(r,defaultNumber) or error_or(r,defaultText). Fallbacks evaluate eagerly. There is no unchecked payload access.
- An optional @id("unique.name") before fn remains stable across renames and moves. Follow it with optional @intent("description"). Write each attribute as one token. Leave no space between either parenthesis and its quote. Spaces inside the intent text are allowed. IDs are 1..128 ASCII identifier, dot or hyphen bytes. Intents are one-line UTF-8, 1..2048 bytes without control characters, quotes or backslashes. Neither enters the executable string pool.
- str_slice keeps 256 small cursor slots separate from eight random-access index pages. Short moves up to 16 scalars in either direction use the resident cursor. Larger jumps use checkpoints every eight scalars. Eviction can cause rescanning. A direct byte_len(str_slice(...)) or codepoint_count(str_slice(...)) checks the same range without materializing a temporary. Other slices are immutable values.
- Give each parameter its own type. Every function declares its result, including ->unit (S333). Use a braced body and an explicit return for each value path. A unit function may fall through. Forward references and cycles use declared signatures.
- Terminate each simple statement with a semicolon. Newlines are whitespace. A block ends at its closing brace. List separators occur only between items.
- xs[i] = v is supported on var arrays. Evaluate the index then the value exactly once, check unsigned bounds, and update the private snapshot. The ordering and R007 trap match array_replace. Parameters and let bindings remain immutable.
- Write fn add(a:i64,b:i64)->i64{return a+b;}. Contracted functions have the same signature and block rules. Use kernel for an expression kernel, asm for instructions and machine for a checked byte sequence.
- Use = for updates. For an index with effects, bind it first. In let k=f(); a[k]=a[k]+g(); the old value is read before calling g(). A failed read prevents the call. The final store checks the index again.
- Declare vec v:T or map m:K,T inside a block. K is i64 or str. T can be i64, f64, f32, bool, str, fixed array, scalar-only struct or Result. Byte views cannot be elements. Use vec v:str and map counts:str,i64 for UTF-8 word counts. Keys compare exact bytes including embedded NUL. Parameters vec[T], map[K,T] and builder borrow a direct name or collection member until the call returns. Prefix a parameter type with mut to write. Multiple readers may share one owner. A writer must be its only borrower in the call. Arguments finish evaluating before callee borrows begin. Retrieved values are independent snapshots. In collectionRead, the name or member must denote a vec or map. Index a fixed-array result directly, as in m["key"][1]. Slicing a fixed-array result as in v[0][1..][0] requires scalar elements. For a writable vec of [i64;2], use v[0]=array_replace(v[0],1,42). Direct assignment to v[0][1] is invalid.
- Ordinary hosted functions can return a private vec[T], map[K,T], owning record or direct collection member. A fresh collection result initializes a writable owner. Match the key and element types exactly. Owners cannot be copied or rebound. Borrowed parameters cannot escape.
- Construct a record containing vec[T] or map[K,T] fields directly in a binding or return. Fields store five-word descriptors inline. Move each local once in its declaring block or in a returning constructor. Use var to mutate or lend a member for writing. Distinct members have independent loans. An owning record cannot use @offset or be a parameter, array element or collection element.
- Use vec_push(v,x) to append. Read v[i] or m[k] and write v[i]=x or m[k]=x. For a missing-key default, write m[k]=map_get_or(m,k,0)+delta. The fallback is evaluated eagerly. Ordinary stores check after evaluating their operands. Out-of-range vector indices and empty pops trap R007. Missing map reads trap R024.
- Byte buffers and collections grow in separate, stable OS mappings. A call or proven temporary scope can rewind either cursor independently. Vectors and maps double from 8 slots. Clear keeps capacity. String keys are copied on insertion. Text values retain their own lifetime. Capacity arithmetic overflow traps R022. Invalid allocation sizes or unavailable storage trap R023. A timed second call starts with fresh cursors.
- An unbound _ on the left of _ = expr evaluates the value once and discards it. All effects and traps remain. A declared _ still names its binding.
- Use the 0x prefix for hexadecimal integers. The same signed i64 limits apply as for decimal integers. Exponents, floating literals and command line arguments stay decimal.
- File-scope const accepts an i64 static expression, an f64 literal, a character or a table of integer and character literals. Refer to i64 constants and layout queries by name. Cycles and invalid constant evaluation are errors. This syntax is for application sources. const T = [42,-1]; stores i64 values. const LUT: []u8 = [0,0xff]; packs one byte per element and requires 0..255. Each table has a length word and rounds its payload to eight bytes. Large i64 tables beyond the by-value limit support read-only bindings, indexing, length, sum and search. Forward references and local shadowing are allowed.
- Use [Row;N] for a fixed nominal array. N times the record width including header and padding must fit 2048 words. [Row(2);n] needs a literal n. The initializer runs once even for zero. Array copies include inline records. array_sum takes i64, f32 or f64 arrays. A field store first checks its target. Recheck the target if the right side may move or remove it. A stable index or key can reuse one check or probe within a statement.
- The compiler tracks escapes at loop boundaries, while tests and function returns. Eligible temporary text and local owner storage are released at iteration exit, break and continue. A possible escape can retain the entire region and still cause R014. Returning text preserves its backing storage. Discarded UTF-8 addresses invalidate the index. There is no manual release operation.
- Single quotes denote one Unicode scalar as i64. Character escapes include \', \", \\, \n, \r, \t and \0. Strings compare in unsigned UTF-8 byte order, including embedded NULs. No implicit case folding or normalization.
- Use @tailrec before fn for checked direct self calls. Return i64 or bool. Parameters can be i64, bool, str, []u8, vec[T], map[K,T] or builder. On a self call, forward each shared borrow in its original position by name. Include a base return. Every self call must return directly (S340). Arguments evaluate once from left to right before simultaneous rebinding. This does not guarantee termination. Other recursion retains the stack guard.
- f64 uses nearest-even binary64 with gradual underflow and IEEE operations + - * / and sqrt_f64. Use 2.0 or 2e0. No implicit integer conversion. Infinity or NaN can result from arithmetic, including division by zero. NaN compares unequal even to itself. All ordered comparisons involving NaN are false. Literal overflow gives S110.
- to_f64 rounds a signed i64. trunc_i64 truncates towards zero, clamps overflows and returns 0 on NaN. f64_bits and f64_from_bits preserve all 64 bits. Arithmetic NaN payloads are unspecified. Use import real and print(real.text(x)) with stdlib/real.gy for output. main retains its i64 or unit result.
- Hosted f32 uses IEEE binary32 with gradual underflow and nearest-even rounding after each + - * / or sqrt_f32. Preserve source order and signed zero. Negation flips the sign bit. NaN compares unequal to every value and all ordered comparisons with NaN are false. Arithmetic and numeric conversions can quiet NaNs and leave their payloads unspecified.
- Use to_f32 on i64 or f64 and to_f64 on f32. Integer conversion rounds directly to the selected precision. Decimal literals remain f64, so to_f32(0.1) narrows a binary64 value. Mixed arithmetic and comparisons require explicit conversions. trunc_i64 has the same saturation and NaN rules at either width. f32_bits returns 0..4294967295 and f32_from_bits copies the low 32 bits. Use real.text(to_f64(x)) to display the widened value.
- Ordinary hosted f32 parameters, returns, map values and record fields use a word with zero high bits. Fixed f32 arrays, their views and vec[f32] have a four-byte payload stride. Global constants, entry signatures, foreign interfaces, scalar proofs, GIR1 and device targets retain their existing type restrictions. A proof of a separate integer export covers only that export.
- In general array signatures, T is a scalar or scalar-only nominal struct and S is a scalar. Named lane vectors have separate shape rules. [] is [i64;0]. Use [value;0] for other empty arrays. array_find and array_contains use scalar equality. Floating-point array_sum adds left to right starting with +0.0. Array arithmetic updates require i64, f64 or f32. Only i64 supports remainder.
- Place @spec before an optional @machine_contract. Separate fields with whitespace. Put each scalar range in @spec before result. Use @machine_contract alone for resource checks without a formula. The verifier decodes the entire exported symbol. Any failed or unavailable proof rejects all artifacts.
- bytes(n) creates zero-filled storage. Use array_len(v) and v[i]. byte_slice(v,start,end) borrows [start,end) without copying and preserves mutability. Overlap is allowed. Empty views are valid. R007 rejects invalid bounds, indices and byte values outside 0..255. Views cannot escape their owner. Each descriptor uses 24 bytes. Payloads round up to 8 bytes in stable storage. Allocation failure stops with R023.
- GIR1 sizes its block, instruction, value and argument tables from the input. Extra arguments use checked stack space. Compiled image offsets, host command lines, register allocation and stack space still constrain programs. See docs/target-v1.md. The frontend uses check_u8 for byte stores. A value outside 0..255 traps with R007 when reached. Explicit GIR1 to_u8 keeps the low byte.
- Ordinary callers may invoke signed scalar contracts and byte kernels directly. A mutable byte view and a checked byte count supply the kernel arguments. R008 guards each scalar input whose containment in its declared range has not been established. Proof and byte limits cover the exported symbol only. The external C ABI relies on its caller and offers a debug header.
- Raw pointers, inline assembly and calls to @unsafe functions require an @unsafe function. A checked signature cannot also opt in. An unsafe path owns alignment, validity, provenance, aliasing, lifetime and device requirements. Raw operations are outside @spec and @machine_contract.
- ptr(*mut u16,address) reinterprets address bits. addr(local) reads the address held by a pointer or the first byte of a named byte view. No copy or lifetime extension is implied. Raw indexing scales the signed i64 index by element width. Reads zero-extend narrow values. Writes keep the low bits. Ordinary byte views retain bounds, permission and range checks.
- asm(isa,left,right){...} evaluates two i64 inputs in order and returns i64. x86_64 uses rax,rcx and scratch r10,r11. aarch64 uses x0,x1 and scratch x9,x10. riscv64 uses a0,a1 and scratch t0,t1. The first input register holds the result. Raw byte on x86 or word on the other targets bypasses instruction validation. See docs/systems.md.
- A bare image is position-independent code with main at offset zero unless @boot(stackTop) supplies the initial aligned stack and calls main. Without @boot the caller supplies a valid stack and return address. Use i64, bool, unit results and raw pointers. Recursion needs available stack. Division by zero faults on the CPU. UEFI main takes two i64 values and returns a status word.
- An @extern("library","symbol") declaration on hosted x86-64 adds a load-time import. Only unsafe code can call it. Use a fixed prototype, a trusted library basename and its exact exported name. Narrow i32, u32, u16 and u8 parameters pass the corresponding low bits of an i64. Signed results sign-extend, unsigned results zero-extend.
- Use addr(name) inside @unsafe to pass an @callback function to a native API. Callbacks use integer and pointer operations, other callbacks and compatible imports. They cannot use hosted services. Keep all referenced storage live through the final return and synchronize concurrent access. These declarations exclude timed and device builds. See docs/foreign.md. Both imports and callbacks preserve the declared narrow integer widths. Bool is not an ABI type.
- In ordinary hosted functions, layout(Header,view).length evaluates a []u8 or []mut u8 view once. R007 stops a read if the view is shorter than sizeof(Header) or its start is misaligned for alignof(Header). Read little-endian data, zero-extending unsigned fields. FieldValue is the declared distinct type for a named integer and i64 for a plain field. The field is read-only. The view cannot be an integer or raw pointer.
- In a hosted statement, store_field(Header,length,view,value) writes one little-endian field of a mutable byte view. The view must cover sizeof(Header) bytes from its start and its data address must satisfy alignof(Header). Check both before evaluating the value. A named field requires its exact distinct type. A plain field takes i64. Unsigned fields require 0 through 2^width - 1. Invalid extents, alignment and values trap R007. The store preserves all other bytes, including padding.
- On hosted and freestanding targets, distinct Sector = i64; introduces a new integer type. Construct Sector(n) from any i64 expression and recover the integer with i64(s). A u8, u16 or u32 base accepts one in-range unsigned decimal or hexadecimal literal, as in distinct Port = u16; and Port(0x1f0).
- Only identical distinct types match on assignment, calls, returns, == and !=. Convert explicitly before arithmetic or a change of type. A distinct value occupies one word in locals, ordinary signatures and value record fields. A named @layout field uses its underlying byte width. Bare and UEFI functions accept named words and static layout queries. Existing entry, foreign, pointer and scalar contract rules still apply.
- In kernel signatures use one matching name for u32 inputs and result (base u32 or i64). For u16x8 use matching [Lane;8] with a u16, u32 or i64 base, or [Packed;2] with an i64 base. Eight-lane arguments supply the low 16 bits. The packed form preserves two complete words and requires a declared vector context for literals. Byte kernels can name the length and status separately. The byte view remains mutable. These names are checked in Gyeol before ABI lowering.
- Structs, layouts and distinct declarations share 128 names across input files. inspect includes distinctTypes only for modules with such declarations. Function type strings and S305 diagnostics preserve declared names.
- At file scope, static_assert(offsetof(Header,length) == 4); requires a compile-time bool. It emits no instructions. Use integer, character and bool literals, i64 const names and layout queries, including declarations in later source files. Here sizeof, alignof and offsetof refer directly to layouts. Use ordinary i64 and bool operators, precedence and short-circuit rules. Both sides must type-check and exclude function calls and runtime values. False conditions stop compilation with S380, unsupported operands with S381, evaluated zero divisors with S382 and type errors with S383.
- i64.add(a,b), i64.sub(a,b), i64.and(a,b) and i64.or(a,b) mean a+b, a-b, a&b and a|b. Each takes two i64 expressions and returns i64. Operands run once from left to right. The compiler chooses registers and instructions. An unqualified call such as add(a,b) still resolves a user function.
- Hosted scalar arrays and byte views support v[start..end]. Both bounds are i64. Defaults are 0 and array_len(v). R007 rejects bounds outside 0 <= start <= end <= array_len(v). A subview borrows the half-open range without copying, including empty ranges. Nested ranges are relative to the parent. A direct var array lends []mut S. Other scalar arrays lend []S. Existing views retain permission, which may be narrowed to read-only. Index a named mutable view to write. No rebinding, return or aggregate storage of views is allowed.
- Use import endian with stdlib/endian.gy on hosted targets. endian.byteswap(value,width) reverses the low 1, 2, 4 or 8 bytes. endian.read_unaligned(view,offset,width,big_endian) reads that many bytes at any byte offset in a []u8 view, big-endian for true and little-endian for false. Both return Ok(i64) with narrow results zero-extended and all 64 bits preserved at width 8. Other widths give Err("width"). A negative offset or incomplete field gives Err("bounds") before any byte is read.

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
check FILE [--json] [--target linux-x64|windows-x64]
build FILE -o NEW [--json] [--target linux-x64|windows-x64] [--incremental FILE]
object|header|proof FILE -o NEW [--json] [--target linux-x64|windows-x64]
verify FILE -o IMAGE [--artifact executable|object|header|proof] [--json] [--target linux-x64|windows-x64]
check|build|object|header|proof|verify --help [--json]
dev check FILE [--json [--fix-suggestions]] [--target TARGET]
dev check --export FILE [--json] [--target linux-x64|windows-x64]
dev check --export FILE [--json] --target bare-x64
dev check-many FILE ... [--json [--fix-suggestions]] [--target TARGET]
dev build [--jobs N] FILE -o NEW [--timed] [--target TARGET] [--incremental FILE]
dev build-many [--jobs N] [--timed] -o NEW FILE ... [--target TARGET] [--incremental FILE]
dev object|header|proof FILE -o NEW [--target linux-x64|windows-x64]
dev proof FILE -o NEW --target bare-x64
dev evidence FILE -o NEW --target linux-x64|windows-x64
ir-pack|ir-dump FILE -o NEW
rebuild -o NEW [--target OS] [--incremental FILE]
rebuild-seed -o NEW [--target OS]
rebuild-history -o NEW.exe
inspect FILE ... [--symbols] [--json] [--target linux-x64|windows-x64]
query FILE ... --function NAME|@ID
extract FILE ... --function NAME|@ID
~~~

### windowsOnly

~~~text
dev run FILE [i64 ...]
dev run-text FILE [TEXT ...]
dev test FILE ...
~~~

Default check, build, object, header, proof and verify require a trusted project installation. Each enforces @spec, @machine_contract, nmh:data, grammar variants and independent gyeol-verify replay. Missing, unknown or unapproved inputs fail closed.
Use a separately reviewed gyeol.policy.json in the current directory. Both profiles accept one relative UTF-8 path, one closed pure i64 call tree, an annotated main, 1..4 live inputs and at most 65536 tuples. Version 2 binds names and positions. Review ambiguous v1 formulas and approve a new policy digest before migration. See docs/closed-project.md.
Use verify with the artifact, --artifact executable|object|header|proof and its .gyeol.json receipt. Executable is the default. Use fresh output names. The six policy commands support --help and one JSON record with --json.
Use dev explicitly for uncertified development, FFI, bare targets, general programs, the catalog examples and legacy standalone exports. Never downgrade a failed certification automatically. Rebuild commands are bootstrap operations.
Windows compiler rebuilds require .exe. Run rebuild from the compiler source directory with a new output path. Both hosts assemble their own platform sources.
Development mode. By default, -o requires a new path (S503). On build, build-many, object, header, proof, ir-pack and ir-dump, use --force or --overwrite once to replace an existing regular output after success. A failed build keeps the previous file. Keep inputs, output and cache separate. A plain name collision keeps the compact S503 response. With --force or --overwrite, S503 includes outputReason and message. OS failures can include outputStage and the native errno or win32 error. See docs/parallel.md.
Development mode. Place compiler options anywhere after the command. Keep each value immediately after its option. Give each option once. Input files retain their order. Write ./-data.gy for a path starting with a dash. Build and build-many use the exact output path. On Windows without --target, use .exe or omit the suffix. An explicit application target accepts other suffixes. An invalid option produces S500 with a message and usage.
Development mode. For build, build-many and rebuild, pass --incremental FILE to use a private snapshot. Store it in a trusted directory, separate from every input and output. See docs/incremental.md.
Development mode. On Linux and Windows x64, build and build-many accept --jobs N. N limits independent workers and defaults to 1. The documented range is 1 to 9223372036854775807 (positive decimal, signed 64-bit). See docs/parallel.md for serial phases and output filesystem requirements.
The nominal structs mentioned by explain array must have only scalar fields. A struct that owns a vec or map cannot be an array element.
Development mode. Windows help for test FILE ... specifies 1 to 64 no-argument programs.
Development mode. --timed executes a silent warmup then a measured invocation. The final output line is ticks and ticks per second.
context budgets are conservative UTF-8 byte ceilings from 32 to 1000000. They are not observed GPT token counts.
For inspect, --target selects the output format. With main, offsets refer to the selected executable and default to the host. Without main, exports use ELF64 (linux-x64, default) or COFF (windows-x64). The top-level format and abi identify the object. For each export, machine.offsetBasis is object and machine.leaf covers the verified body. COFF adds machine.entryOffset and machine.adapterBytes for the public adapter. Private functions have null body, leaf and proof in an object. reservedWords and finalReserved count the emitted frame extension in words. validationPeak includes call staging before optimization. argumentStaging counts peak staged arguments. remainingBeforeOptimization equals frameLimit minus validationPeak.
query returns direct dependencies, direct callers and transitive impact including the selected function. extract emits its exact declaration bytes without an extra line ending. Use module.name for a named module or @id for a stable target. Unknown selectors fail with S509.
Development mode. Mixed .gy modules share one symbol table. build needs main. object, header and proof select contracted functions. check --export requires an export. build-many accepts an entry .gir followed by .gy modules for named calls to contracted byte regions and scalar functions, including checked signed arguments. A text GIR1 entry can embed checked declarations after its records. The link length counts bytes with LF line endings. Use check, build, object, header or proof. ir-pack preserves names and declarations in GIB1LINK. Plain GIB1 uses numeric calls.
Development mode. OS is windows-x64 or linux-x64. TARGET also accepts bare-x64, bare-arm64, bare-rv64 or uefi-x64 for .gy sources. Select the same target for check and build. Bare and UEFI images do not support --timed, GIR input, or contracted symbols.
Development mode. Use --target bare-x64 with check, check --export or proof for standalone scalar @spec functions. A successful arithmetic report covers the checked symbols only. This source profile has no build, object or header output.
Run capabilities --json on gyeol-verify for hosted scalar proofs or on gyeol-recheck for scalar-io v1 rows. Both programs are built from public Gyeol sources. Neither accepts a bare report.
dev evidence combines the checked object, proof and header in a GEV1 packet and prints the application symbol map. Its output is uncertified. A trusted broker still obtains independent clean references.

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
- `message` Source errors include a contextual message or the one from explain. Hints are optional. Sources stay unchanged.
- `missingReturn` S309 includes the function name in symbol and span. expected is the result type. insertAt is the UTF-8 byte offset of the closing brace in the same file.
- `suggestions` S303/S306 and unknown named fields on a known struct (S329) return distinct {name,distance,compatible} suggestions. Single edits include adjacent swaps. Order by expected result type then ASCII. Function suggestions use the declared result type even when a body has an error. Compatibility is null for unresolved or unknown types. Multiple candidates are ambiguous. auto_fix is always false. For == or !=, a distinct local, constructor or resolved call on the right can rank suggestions on the left. Ordering cannot use that distinct type.
- `recovery` check and check-many with --json --fix-suggestions report up to 16 errors. Recover after an independent semicolon-delimited outer statement or move to another body. Lexing and header errors stop recovery. complete:false on failure. No writes.
- `inspect` Function, body and call spans use physical UTF-8 byte offsets. The unsafe flag is true for each @unsafe declaration and absent otherwise. Functions have zero-based indices with main at 0. Names, module, optional id and intent, declared signatures, fields, resolved call sites and selected image or object offsets come from a complete check.
- `lifetimes` machine.lifetimes reports static loop counts for text release, potentially retaining text writes and local owner release. It has no runtime memory readings.
- `ir` machine.ir reports per-function analysis and actual scheduling decisions. See docs/backend.md for counters, scope and flags. Unscheduled operations keep ordinary checks.
- `scope` S303 and S327 may identify a local whose block has ended. Unsafe blocks are unsupported. S360 rejects unsafe calls inside safe functions.

## Limits

~~~json
{
  "sourceBytes": 9223372036854775806,
  "sourceFiles": null,
  "tokensIncludingEOF": null,
  "functions": null,
  "arguments": null,
  "activeSlots": null,
  "identifierBytes": 128,
  "arrayElements": 2048,
  "constantArrayPoolBytes": null,
  "stringLiteralPoolBytes": null,
  "computedArrayWordsPerFrame": null,
  "expressionDepth": 64,
  "blockDepth": 48,
  "bodyBytes": null,
  "codeBytes": null,
  "linkedImageBytes": null,
  "linkedImageOffsetBits": 64,
  "peImageBytes": 4294967295,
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
function = [identity], [intent], (ordinaryFunction | foreignDeclaration | callbackFunction) ;
ordinaryFunction = [boot], ("@unsafe",plainFunction | ["@tailrec"],(plainFunction | export)) ;
plainFunction = "fn",name,"(",[param,{",",param}],")","->",result,functionBody ;
foreignDeclaration = "@extern","(",string,",",string,")","fn",name,"(",[abiParam,{",",abiParam}],")","->",(abiType | "unit"),";" ;
abiParam = name,":",abiType ;
abiType = "i64" | "i32" | "u32" | "u16" | "u8" | "f64" | pointer ;
callbackFunction = "@callback","fn",name,"(",[callbackParam,{",",callbackParam}],")","->",("i64" | "i32" | "u32" | "u16" | "u8" | pointer | "unit"),block ;
callbackParam = name,":",("i64" | "i32" | "u32" | "u16" | "u8" | pointer) ;
param = name,":",(type | distinctName | borrow) ;
type = scalar | laneVector | "[", (scalar | structName), ";", uint, "]" | structName | "Result" | byteView | wordView | pointer ;
ownerType = "vec","[",type,"]" | "map","[",("i64" | "str"),",",type,"]" ;
result = type | distinctName | ownerType | "unit" ;
block = "{", {stmt}, "}" ;
stmt = "builder",name,terminator | "vec",name,":",type,terminator | "map",name,":",("i64" | "str"),",",type,terminator | binding | update | invocation,terminator | "return",[expr],terminator | ("continue" | "break"),terminator | conditional | "while",expr,block | "for",name,"in",expr,"..",expr,block ;
binding = ("let" | "var"),name,[":",(type | distinctName | ownerType)],"=",expr,terminator ;
update = (name,["[",expr,"]"] | memberIndex),[".",name],"=",expr,terminator ;
memberIndex = name,".",name,"[",expr,"]" ;
expr = operand, { binop, operand } ;
operand = { "!" | "-" | "~" }, primary, {subview}, [ ("[",expr,"]",[".",name]) | (".",name) ] ;
primary = collectionRead | name | uint | decimal | character | string | "true" | "false" | distinctCast | pointerCast | inlineAssembly | integerInstruction | layoutQuery | layoutRead | invocation | array | "(",expr,")" ;
collectionRead = name,"[",expr,"]" | memberIndex ;
invocation = [moduleName,"."], name, "(", [expr,{",",expr}], ")" ;
array = "[", [expr, ({",",expr} | ";",uint)], "]" ;
binop = "||" | "&&" | "==" | "!=" | "<" | ">" | "<=" | ">=" | "|" | "^" | "&" | "<<" | ">>" | ">>>" | "+" | "-" | "*" | "/" | "%" ;
contract = "@machine_contract","{",field,{field},"}" ;
field = limitField | inputRange ;
limitField = name,":",(uint | name | "true" | "false") ;
inputRange = "range",digits,":",bound,bound ;
kernel = "kernel", ("u16x8","{",{"let",name,[":","u16x8"],"=",expr,";"},"return",expr,";","}" | "u32","{","return",expr,";","}") | "asm",lane,"{",{instruction},"ret",";","}" | "machine","x86_64","{",{hexbyte},"C3","}" ;
lane = "u16x8" | "u32" ;
instruction = name,name,",",(name | uint),";" ;
name = asciiLetterOrUnderscore, {asciiLetterOrUnderscore | digit} ;
digits = digit,{digit} ;
uint = digits | "0x",hexDigit,{hexDigit} ;
hexbyte = hexDigit,hexDigit ;
string = doubleQuote,{utf8ScalarOrEscape},doubleQuote ;
scalar = "i64" | "f64" | "f32" | "bool" | "str" ;
struct = "struct",structName,("{",member,{",",member},"}" | "@layout",["(",uint,",",uint,")"],["@packed"],"{",storageField,{",",storageField},"}") ;
structName = name ;
member = name,":",((scalar | distinctName),["@offset","(",uint,")"] | ownerType) ;
storageField = name,":",(storageType | distinctName | "[",storageType,";",uint,"]"),["@offset","(",uint,")"] ;
storageType = "u8" | "u16" | "u32" | "i32" | "i64" ;
layoutQuery = ("sizeof" | "alignof"),"(",structName,")" | "offsetof","(",structName,",",name,")" ;
layoutRead = "layout","(",structName,",",expr,")",".",name,["[",expr,"]"] ;
sourceUnit = ["module",moduleName,";"], {"import",moduleName,";"}, {constant | struct | distinctDecl | staticAssertion | function} ;
moduleName = name ;
identity = '@id("',stableName,'")' ;
intent = '@intent("',intentText,'")' ;
stableName = idCharacter, {idCharacter} ;
idCharacter = asciiLetterOrUnderscore | digit | "-" | "." ;
intentText = oneOrMorePrintableUtf8BytesExceptDoubleQuoteAndBackslash ;
functionBody = block | "{",kernel,"}" ;
terminator = ";" ;
constant = "const",name,("=", (["-"],decimal | staticExpr | integerTable) | ":", "[", "]", "u8", "=", integerTable),";" ;
integerTable = "[",[integerEntry,{",",integerEntry}],"]" ;
integerEntry = ["-"],uint | character ;
conditional = "if",expr,block,{"else","if",expr,block},["else",block] ;
character = singleQuote, utf8ScalarOrCharacterEscape, singleQuote ;
decimal = digits, (".",digits,[exponent] | exponent) ;
exponent = ("e" | "E"), ["+" | "-"], digits ;
byteView = "[","]",["mut"],"u8" ;
bound = ["-"],uint ;
borrow = ["mut"], ("builder" | ownerType) ;
boot = "@boot","(",uint,")" ;
pointer = "*",["mut"],storageType ;
pointerCast = "ptr","(",pointer,",",expr,")" ;
inlineAssembly = "asm","(",isa,",",expr,",",expr,")","{",operation,{operation},"}" ;
isa = "x86_64" | "aarch64" | "riscv64" ;
operation = ("nop" | "pause" | "dmb" | "fence" | ("byte" | "word"),uint | "bswap",name | "mov",name,name | ("add" | "sub" | "mul" | "and" | "or" | "xor"),name,name,[name]),";" ;
distinctDecl = "distinct",distinctName,"=",storageType,";" ;
distinctName = name ;
laneVector = "[",distinctName,";",uint,"]" ;
distinctCast = (distinctName | "i64"),"(",expr,")" ;
staticAssertion = "static_assert","(",staticExpr,")",terminator ;
staticExpr = staticOperand,{binop,staticOperand} ;
staticOperand = {"!" | "-" | "~"},(uint | character | "true" | "false" | name | layoutQuery | "(",staticExpr,")") ;
integerMnemonic = "i64",".",("add" | "sub" | "and" | "or") ;
integerInstruction = integerMnemonic,"(",expr,",",expr,")" ;
subview = "[",[expr],"..",[expr],"]" ;
wordView = "[","]",["mut"],scalar ;
~~~

Precedence from lowest to highest, `||`, `&&`, `== !=`, `< <= > >=`, `|`, `^`, `&`, `<< >> >>>`, `+ -`, `* / %`, `unary ! - ~`, `index`.

## Export grammar

~~~ebnf
scalarContracts = scalarSpec,["@machine_contract","{",limitField,{limitField},"}"] | "@machine_contract","{",scalarField,{scalarField},"}" ;
scalarField = limitField | inputRange ;
kernelContracts = "@spec","{","layout",":",laneSpec,"}",[contract] | contract ;
export = scalarExport | kernelExport ;
scalarExport = scalarContracts,"fn",name,"(",scalarParam,{",",scalarParam},")","->",scalarType,"{",scalarBody,"}" ;
scalarParam = name,":",scalarType ;
scalarType = "i64" | "f32" | "f64" ;
kernelExport = kernelContracts,"fn",name,"(",[exportParam,{",",exportParam}],")","->",exportType,"{",(mapKernel | kernel | bytesKernel),"}" ;
exportParam = name,":",exportType ;
exportType = distinctName | laneVector | "i64" | "u32" | "u16x8" | "[","i64",";","8","]" | "*","mut","u8" | "usize" | "i32" ;
scalarBody = {scalarStmt},("return",(scalarExpr | scalarReal),terminator | scalarIf,[scalarBody]) ;
scalarStmt = scalarLet | name,"=",(scalarExpr | scalarReal),terminator | ("for",name,"in",scalarExpr,"..",scalarExpr | "while",scalarTest),"{",{scalarStmt},"}" ;
scalarLet = ("let" | "var"),name,[":","i64"],"=",scalarExpr,terminator | ("let" | "var"),name,[":",("f32" | "f64")],"=",scalarReal,terminator ;
scalarIf = "if",scalarTest,"{",scalarBody,"}",["else",(scalarIf | "{",scalarBody,"}")] ;
scalarTest = (scalarExpr | scalarReal),("==" | "!=" | "<" | "<=" | ">" | ">="),(scalarExpr | scalarReal) | "(",scalarTest,")" ;
scalarExpr = scalarOperand,{("+" | "-" | "*" | "&" | "|" | "^"),scalarOperand | ("<<" | ">>" | ">>>"),uint} ;
scalarOperand = {"-" | "~"},(("f32_bits" | "f64_bits"),"(",scalarReal,")" | name | name,"(",[(scalarReal | scalarExpr),{",",(scalarReal | scalarExpr)}],")" | uint | layoutQuery | "(",scalarExpr,")" | ("min" | "max" | integerMnemonic),"(",scalarExpr,",",scalarExpr,")") ;
scalarReal = scalarRealAtom,{("+" | "-" | "*" | "/"),scalarRealAtom} ;
scalarRealAtom = {"-"},(name | name,"(",[(scalarReal | scalarExpr),{",",(scalarReal | scalarExpr)}],")" | decimal | "(",scalarReal,")" | ("f32_from_bits" | "f64_from_bits"),"(",scalarExpr,")") | ("sin" | "cos" | "exp" | "log"),"(",scalarReal,")" | "fma","(",scalarReal,",",scalarReal,",",scalarReal,")" ;
mapKernel = "kernel",layout,"{",{"let",name,[":",layout],"=",expr,";"},"return",expr,";","}" ;
layout = "u8" | "u8x2" | "u8x4" | "u16" | "u16x2" | "u16x4" | "i16" | "i16x2" | "i16x4" ;
bytesKernel = "asm","bytes","{",["init","{",{instruction},"}"],"loop",uint,"{",{byteOp},"}",{"loop",uint,"{",{byteOp},"}"},"ret",";","}" ;
byteOp = instruction | "ld",width,name,",",name,",",uint,";" | "st",width,name,",",uint,",",name,";" ;
width = "u8" | "u16" | "u32" | "v128" ;
scalarRange = "range",digits,":",bound,bound ;
scalarSpec = "@spec","{",scalarRange,{scalarRange},["work",":",uint],["proof",":",("poly" | "auto" | "exhaustive" | "portable" | "symbolic" | "pieces")],["nmh",":","data"],"result",":",scalarFormula,"}" ;
scalarFormula = "x",digits | ("shl" | "sar" | "shr"),"(",scalarFormula,",",uint,")" | bound | (formulaOp | fpOp),"(",scalarFormula,",",scalarFormula,")" | ("f32fma" | "f64fma"),"(",scalarFormula,",",scalarFormula,",",scalarFormula,")" | fpUnary,"(",scalarFormula,")" ;
fpOp = "f32add" | "f32sub" | "f32mul" | "f32div" | "f64add" | "f64sub" | "f64mul" | "f64div" ;
fpUnary = "f32sin" | "f64sin" | "f32cos" | "f64cos" | "f32exp" | "f64exp" | "f32log" | "f64log" ;
laneSpec = layout,["budget",":",uint],["work",":",uint],("each",":",formula | "lanes",":","[",formula,{",",formula},"]") | "rgba8",["work",":",uint],"rgb",":",formula,"alpha",":",formula | "pcm16",["work",":",uint],"sample",":",formula ;
formula = "x" | "x0" | "x1" | "x2" | "x3" | "c" | "a" | "s" | bound | formulaOp,"(",formula,",",formula,")" ;
formulaOp = "add" | "sub" | "mul" | "div" | "min" | "max" | "mod" | "band" | "bor" | "bxor" ;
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
vec_pop(vec)->T
vec_push(vec,T)->unit
vec_clear(vec)->unit
map_len(map)->i64
map_get_or(map,K,T)->T
map_has(map,K)->bool
map_clear(map)->unit
to_f64(i64)->f64
trunc_i64(f64)->i64
f64_bits(f64)->i64
f64_from_bits(i64)->f64
sqrt_f64(f64)->f64
array_sum([f64;N])->f64
to_f32(i64)->f32
to_f32(f64)->f32
to_f64(f32)->f64
trunc_i64(f32)->i64
f32_bits(f32)->i64
f32_from_bits(i64)->f32
sqrt_f32(f32)->f32
array_sum([f32;N])->f32
bytes(i64)->[]mut u8
array_len([]u8)->i64
array_len([]mut u8)->i64
read_bytes(str)->[]mut u8
read_bytes_at(str,i64,i64)->[]mut u8
write_bytes_new(str,[]u8)->bool
stdin_bytes()->[]mut u8
write_bytes([]u8)->unit
byte_slice([]u8,i64,i64)->[]u8
byte_slice([]mut u8,i64,i64)->[]mut u8
bytes_text([]u8)->str
eprint(i64|bool|str)->unit
exit(i64)->unit (terminal statement)
sizeof(layoutName)->i64
alignof(layoutName)->i64
offsetof(layoutName,fieldName)->i64
ptr(pointer,i64)->pointer
addr(pointer|byteView|callback)->i64
asm(isa,i64,i64){operations}->i64
layout(layoutName,byteView).fieldName->FieldValue
store_field(layoutName,fieldName,[]mut u8,FieldValue)->unit
array_len([]S)->i64
array_len([]mut S)->i64
~~~

## Source libraries for build-many

### stdlib/decimal.gy

~~~text
decimal_digit(c: i64) -> bool
decimal_parse(s: str) -> [i64; 2]
~~~

### stdlib/endian.gy

~~~text
valid_width(width:i64)->bool
byteswap(value:i64, width:i64)->Result
read_unaligned(data:[]u8, offset:i64, width:i64, big_endian:bool)->Result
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
is_syllable(c:i64)->bool
leading(c:i64)->bool
vowel(c:i64)->bool
trailing(c:i64)->bool
compose(s:str)->str
decompose(s:str)->str
equivalent(a:str,b:str)->bool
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
coefficient(m:i64,e:i64)->[i64;90]
digits(a:[i64;90])->i64
trailing(a:[i64;90])->i64
digit(a:[i64;90], place:i64)->i64
render(negative:bool, v:i64, power:i64)->str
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
  "ordinaryFunctions": "Native scalar @spec and @machine_contract accept one or more explicit scalar inputs and a scalar result. The signature determines the input count. The native leaf uses separate integer and floating register banks plus read-only incoming stack slots. Under register pressure a standalone scalar spec may spill to checked private stack slots. A machine contract must permit spills and supply enough max_stack. Use let, var, updates and returns with + - * & | ^, immediate << >> >>> (counts 0..63), unary - or ~, min and max. The body also accepts i64.add, i64.sub, i64.and and i64.or with two scalar expressions. In the reference formula use add, sub, band and bor, respectively. A standalone scalar @spec without proof: poly also permits if, else if, else and early returns. Use one i64, f32 or f64 comparison per condition with operands of the same type. Each braced arm must contain a return. Branch continuations, loop frames and scalar reference operators have paged storage. Every path through the function must return. Check all arms, including those outside the input ranges. Input-dependent for ranges and while loops expand under interval bounds. Loops may bind, update and nest loops. Ranges evaluate both bounds once. A standalone scalar spec may use guarded direct and mutual recursion. Every call to an annotated peer must stay inside its declared ranges. The compiler must establish all exits within its expansion resources. Pure local scalar helpers expand in their own scope. Runtime calls, early returns inside loops, integer division, remainder and effects are unavailable. Native application and external entry points use the same checked bytes. Calls in return expressions use queued expansion. Work bounds still apply.",
  "scalarSpec": "Use xN in declaration order with one inclusive i64 rangeN per input. Indices are canonical zero-based decimals. Native and Portable input counts follow the function signature. Layout lanes have separate indices. Ranges alone in @machine_contract give no arithmetic proof. The default sweeps domains up to scalarChecks.caseLimit tuples, then selects a proof automatically. Use proof: auto to try a polynomial grid, exact bitvector equivalence or a complete sweep even on small domains. Bitvector proofs report zero enumerated cases. Use proof: poly for add, sub and mul with safe reference intervals. Use proof: exhaustive to require every tuple. After the ranges, work: N assigns this export its own allowance in units of scalarChecks.workUnitSize operations. Automatic work units per export are the larger of scalarChecks.workUnits and the live schedule cost plus arity. Expansion adds the declaration size to its automatic reserve. Explicit allowances remain strict. Word congruence and interval subdivision can finish a proof before bit expansion. When affordable, reserve a complete sweep to recover from an exhausted decision diagram. Reject any unfinished proof. Reference arithmetic is checked signed i64. shl, sar and shr are 64-bit word shifts with literal counts 0..63. The decoder evaluates final register operations and conditional moves. Scalar expansion and replay grow in pages. An explicit work allowance also controls expansion. Use proof: portable on every export in a hosted module for a checked software plan. Use gyeol-verify --portable PLAN.json for plan replay. Use bootstrap/portable_scalar.py with the original source and --verify-bundle DIR to compare the final image. See docs/scalar-portable.md. This mode cannot assert a machine contract. Optional nmh: data before result requires a live input and two in-range outputs that differ along one active data path. This bounded word-level source check can reject valid tables and inconclusive searches. Arithmetic proof remains mandatory. Use proof: symbolic for a complete bitvector decision or proof: pieces for disjoint signed polynomial boxes selected by min and max. These hosted modes use the declared signature and work allowance. Unfinished proofs are rejected.",
  "expressionKernels": "One module can include scalar functions, ordinary callers, register leaves and in-place kernels. Choose kernel u8, u16 or i16, optionally with x2 or x4. Widen bytes using widen(data), compute in u16 lanes and use pack_sat to clamp signed words to 0..255. Read words with load(data). The compiler generates a 16-byte loop and an element-group tail.",
  "mapOperations": "Use splat(n), lane(i,n), shuffle(value,selectors) and the word operations. A shuffle selects within a group. The u16x8 leaf and mapped kernels share the expression graph, live-value scheduler and SIMD encoder. Maps may use XMM0..7 under the System V ABI. Register pressure that cannot be resolved without spilling reports S325.",
  "arithmeticSpec": "Use @spec { layout: u8 each: bxor(x,255) } or @spec { layout: u8x2 lanes: [x1,x0] }. A formula may use its own lane x and other lanes x0..x3 in its group. Per-output verification includes all dependencies of the decoded code and the formula. The default per-output bit allowance is scalarChecks.packedDefaultBits. Use budget: N for a positive bit allowance. Optional work: N allocates local execution units after the budget. A complete representable product must fit the available work. Legacy rgba8 and pcm16 layouts remain supported.",
  "freestanding": "object, header and proof default to ELF64 System V AMD64. Use --target windows-x64 for COFF and Microsoft x64 entry points. C uses symbol. The linkSymbol binds the ABI, signature, contract and leaf bytes. Regenerate headers and objects together and recompile every caller. Generated headers bind C and C++ function names without macros. Native MSVC and range-checked debug calls use inline wrappers per translation unit. Use portable C identifiers outside the names of the included standard headers. Windows exports also reject min and max because SDK macros can replace calls. The proof covers the shared leaf at offset. The adapter at entryOffset has its own structural checks. Other functions in the module are checked and stay private. The physical byte kernel signature is (*mut u8,usize)->i32, including for named length or status types. An external caller owns the storage. See docs/memory.md and docs/kernel-abi.md.",
  "scope": "proof covers the entire exported symbol through RET, including in-place guards, body and tails. Implicit return-address access, call adapters and work outside the symbol are excluded. Ordinary inspect leaf metrics do not cover caller loops.",
  "sse2": "1..4 matching vectors of eight low-16-bit lanes or two packed little-endian words. The kernel accepts compatible named lane vectors with the same physical representation. XMM0..3 in order, XMM0 output, XMM4..5 scratch. Only initialized registers may be read.",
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
  "immediate": "Word kernels use literal shift counts (0..255). Counts >=16 zero each u16 for logical shifts and replicate its sign for arithmetic right shift. No masking to 4 bits. Layout formulas reject shifts (S357). Scalar result formulas use shl, sar and shr for <<, >> and >>> with literal counts from 0 to 63. For checked doubling, use mul(x0,2) when it fits i64 across the full range. Division truncates toward zero and cannot generally replace a right shift.",
  "verification": "The decoder checks bytes through final RET and rejects unsupported or incomplete instructions with S324. max_instructions, max_stack and max_branches are upper bounds. True allow_* permits an effect without requiring it. Current leaves use zero stack bytes, branches, heap allocations, calls and spills. Count each physical instruction including RET. A compare and conditional move count as two. The instruction limit is optional. require_simd needs a vector instruction for leaves. In asm bytes it needs a computed vector store for every store of each loop with stride >=16 and at least one such loop. inspect reports machine.proof for each application leaf. checkedFields is a bit mask in constraints order, least significant first.",
  "wordMap": "kernel i16 loads a signed little-endian word with load(data). Use i16 locals, splat(0..65535) for raw bit patterns, signed add_sat/sub_sat/mul_hi and word operations. Each iteration processes 16 or 2 bytes. In a pcm16 spec, s is signed. Formulas use literals 0..65535 and 32-bit signed intermediates (nonnegative for rgba8). Division truncates toward zero.",
  "systems": {
    "bare-x64": "x86-64 System V, register and stack word arguments",
    "bare-arm64": "AArch64 AAPCS64, eight word arguments",
    "bare-rv64": "RV64IM integer calling convention, eight word arguments",
    "uefi-x64": "PE32+ EFI application, Microsoft x64, four word arguments",
    "bareScalar": "gyeol-bare-arithmetic-v1 reports checked-symbol evidence for a module of independent functions. Each function begins with a single scalar @spec. The existing ordinaryFunctions and scalarSpec rules apply, including signed conditional results in exhaustive and automatic modes and straight-line bodies for proof:poly. Ranges are mathematical preconditions. This report supplies no image or object.",
    "scope": "Only hosted x86-64 supports the full language, ordinary runtime services and object-linked proofs. No OS, language runtime or foreign dependencies are added to device targets."
  },
  "nativeCalls": {
    "targets": [
      "linux-x64",
      "windows-x64"
    ],
    "from": "@unsafe, @callback",
    "arguments": "Fixed signatures, one word per argument. System V AMD64 on Linux, Microsoft x64 on Windows. No aggregate, vector or variadic calls.",
    "callbacks": "addr(name) takes a non-capturing native callback address. Integer and pointer ABI only. Native code owns lifetime, stack space and synchronization.",
    "scope": "Only @extern declarations create a loader dependency. The compiler and applications without imports keep the independent OS runtime. These functions have no decoded proof."
  },
  "scalarChecks": {
    "caseLimit": 65536,
    "exhaustiveInputs": "signature",
    "polynomialInputs": "signature",
    "bitvectorInputs": "signature",
    "workUnits": 256,
    "workUnitSize": 65536,
    "packedDefaultBits": 16,
    "readLimits": {
      "reportBytes": 4194304,
      "objectBytes": 33554432,
      "manifestBytes": 16777216
    },
    "proofModes": [
      "poly",
      "auto",
      "exhaustive",
      "portable",
      "symbolic",
      "pieces"
    ],
    "bareReport": "gyeol-bare-arithmetic-v1",
    "proofTool": "gyeol-verify",
    "observationTool": "gyeol-recheck",
    "caseLimitRole": "autoThreshold",
    "leafBytes": "object",
    "formulaTerms": "paged",
    "formulaDepth": "paged",
    "graphSlots": "paged",
    "dynamicLoops": [
      "for",
      "while"
    ],
    "recursion": "guarded-direct-and-mutual",
    "floatingOperators": [
      "f32add",
      "f32sub",
      "f32mul",
      "f32div",
      "f64add",
      "f64sub",
      "f64mul",
      "f64div",
      "f32fma",
      "f32sin",
      "f32cos",
      "f32exp",
      "f32log",
      "f64fma",
      "f64sin",
      "f64cos",
      "f64exp",
      "f64log"
    ],
    "floatingABI": [
      "i64-bits",
      "f32",
      "f64",
      "mixed"
    ],
    "diagramRecovery": "complete-sweep",
    "elementaryDomains": {
      "sin": [
        -2,
        2
      ],
      "cos": [
        -2,
        2
      ],
      "exp": [
        -2,
        2
      ],
      "log": [
        0.5,
        2
      ]
    },
    "fmaExecution": "AVX with FMA3",
    "portable": {
      "scope": "portable-plan",
      "domains": "all f32 and f64 encodings",
      "fma": "software",
      "objectCompared": false,
      "imageScope": "portable-image",
      "imageCompared": true,
      "imageBasis": "linked-tables-and-trusted-rebuild"
    },
    "expansionUnits": 2,
    "portableInputs": "signature",
    "sourcePolicies": [
      "nmh: data"
    ],
    "observationReadLimits": {
      "statementBytes": 4194304,
      "rowsBytes": 8388608
    },
    "bitvectorManifest": false,
    "piecewiseInputs": "signature",
    "piecewiseManifest": false,
    "image": {
      "scope": "scalar-image",
      "version": 1,
      "requires": [
        "object",
        "image",
        "reference",
        "symbols"
      ]
    }
  },
  "scalarFloating": "Hosted scalar contracts mix i64, f32 and f64 independently in arguments and results. Input ranges denote signed i64 bit patterns for binary64 and 0..4294967295 for binary32. The i64 bit-cast ABI remains available. Use typed + - * / or fma(a,b,c) with one final rounding. The native leaf requires FMA3 and OS support for AVX to execute fma. Its sin, cos and exp operate on [-2,2], natural log on [0.5,2], using the rounded recurrences in scalar-proof-v6.md. With proof: portable, sin, cos, exp and log use adaptive interval evaluation and FMA uses integer arithmetic. References use f32 or f64 followed by add, sub, mul, div, fma, sin, cos, exp or log. Use nearest-even rounding, gradual underflow and masked exceptions.",
  "leafResources": {
    "bits": {
      "max_literals": 10,
      "max_rodata_bytes": 11,
      "branchless": 12
    },
    "requires": [
      "target",
      "max_bytes"
    ],
    "scope": "Count decoded immediate loads including repeats and the union of referenced read-only bytes. The supported ordinary i64 grammar is register-only. Table reads are unsupported. branchless:true forbids actual branch instructions but allows CMOV and the final RET. Only the branchless field also applies to checked byte loops.",
    "inspection": "For a resource-extended scalar, inspect --symbols reports immediateLoads and rodataBytes together. A legacy inspection may omit the pair. Replay checks any supplied physical measurements against the decoded range.",
    "replay": "Supply the object with the raw scalar proof. A verified arithmetic leaf may declare these fields with target, max_bytes, optional max_instructions and optional max_branches. Existing v1 and v2 manifests cannot represent these bounds. The arithmetic verifier does not replay byte loops or machine-only contracts."
  }
}
~~~

## Examples

~~~text
fn main()->i64{return 42;}
~~~
{"output":"42"}

~~~text
fn main(n:i64)->i64{var s:i64=0;for i in 0..n{s=s+i;}return s;}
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
struct Header @layout(16,8){tag:u8,length:u32,next:i64} const L=offsetof(Header,length); fn main()->i64{return L;}
~~~
{"output":"4"}

~~~text
fn main()->i64{let r=Ok(42);return value_or(r,0);}
~~~
{"output":"42"}

~~~text
fn main()->i64{var a=[1,2];let copy=a;a[0]=40;return a[0]+copy[1];}
~~~
{"output":"42"}

~~~text
fn main()->i64{return inc(41);}fn inc(n:i64)->i64{return n+1;}
~~~
{"output":"42"}

~~~text
fn add(a:i64,b:i64)->i64{return a+b;}
fn main()->i64{return add(17,25);}
~~~
{"output":"42"}

~~~text
fn main()->i64{var a=[21];a[0]=a[0]*2;return a[0];}
~~~
{"output":"42"}

~~~text
fn main()->i64{vec v:i64;vec_push(v,21);v[0]=42;return vec_pop(v);}
~~~
{"output":"42"}

~~~text
fn main()->i64{map m:i64,i64;m[-1]=42;return map_get_or(m,-1,0);}
~~~
{"output":"42"}

~~~text
fn main()->i64{return (5 << 3) | 2;}
~~~
{"output":"42"}

~~~text
const MASK=255; fn main()->i64{return 298&MASK;}
~~~
{"output":"42"}

~~~text
fn main()->i64{vec v:str;vec_push(v,"결");map m:str,i64;let k=v[0];m[k]=map_get_or(m,k,0)+42;return m["결"];}
~~~
{"output":"42"}

~~~text
struct Row{x:i64}
fn main()->i64{var v=[Row(1);2];v[1].x=v[1].x+41;return v[1].x;}
~~~
{"output":"42"}

~~~text
fn main()->i64{let x=[to_f32(1.5),to_f32(2)];return trunc_i64(array_sum(x)*to_f32(12));}
~~~
{"output":"42"}

~~~text
fn main()->i64{return trunc_i64(sqrt_f64(1764.0));}
~~~
{"output":"42"}

~~~text
fn main()->i64{var x=[0.5,1.5];x[0]=x[0]*5.0;return trunc_i64(array_sum(x));}
~~~
{"output":"4"}

~~~text
@spec { range0: 0 31 range1: 0 31 range2: 0 63 result: add(mul(x0, x1), x2) }
@machine_contract {
    target: x86_64 max_bytes: 32 max_stack: 0 max_branches: 0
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

~~~text
@unsafe fn main()->i64{let b=bytes(8);let p=ptr(*mut u16,addr(b));p[1]=42;return p[1];}
~~~
{"output":"42"}

~~~text
struct Pair @layout(4,2){tag:u8,count:u16} const data:[]u8=[1,0,42,0]; fn main()->i64{return layout(Pair,data).count;}
~~~
{"output":"42"}

~~~text
struct Header @layout {tag:u8,length:u32} fn main()->i64{let b=bytes(sizeof(Header));store_field(Header,length,b,42);return b[offsetof(Header,length)];}
~~~
{"output":"42"}

~~~text
struct SavedFrame @layout {rip:i64 @offset(120),cs:i64,flags:i64,rsp:i64,ss:i64} static_assert(sizeof(SavedFrame)==160 && alignof(SavedFrame)==8); static_assert(offsetof(SavedFrame,rip)==120); fn main()->i64{return sizeof(SavedFrame)-offsetof(SavedFrame,rip);}
~~~
{"output":"40"}

## Unsupported by the core

OS sandbox, WASM, escaping loans, owner copies, nested owners and overlapping mutable owner arguments, map deletion, hosted ARM64 and RISC-V, automatic raw pointer safety, device runtime services, variadic and aggregate foreign calls, hosted services inside native callbacks
