"""Compiler explanations. Each user input is compared with constant identifiers."""
from x64 import *
import json
DIAGNOSTICS={
    "S101": "Invalid character. Use ASCII identifiers, operators and punctuation outside comments and strings.",
    "S102": "Identifier longer than 128 bytes. Use a shorter name.",
    "S103": "A decimal number touches a letter or underscore. Separate the tokens.",
    "S104": "Decimal literal outside the signed i64 range, -9223372036854775808 through 9223372036854775807.",
    "S105": "Invalid UTF-8. Save the file as UTF-8 and check the indicated byte.",
    "S106": "Unterminated string. Add the closing double quote.",
    "S107": "Unknown escape. Supported escapes are backslash, double quote, n, r, t and 0.",
    "S108": "Raw control character in a string. Use an escape where available.",
    "S201": "A required token is missing. Check punctuation, separators, braces and the range operator.",
    "S202": "Expected a type. Use i64, bool, str or [i64; N].",
    "S203": "Expected a statement. Check the start of this line.",
    "S204": "Expected an expression. Check operands and array elements.",
    "S301": "A function with this name already exists. Rename one definition.",
    "S302": "A binding with this name is active. Choose a different parameter, local or loop variable.",
    "S303": "Unknown local. Declare it first and check its scope.",
    "S304": "Cannot reassign this binding. Only var permits reassignment. Loop indices and parameters are immutable.",
    "S305": "Type mismatch. Check argument, operand and return types, array lengths, and bool conditions.",
    "S306": "Unknown function. Check spelling and add a declaration if needed.",
    "S307": "Wrong argument count. Check the function signature.",
    "S308": "Define one main function with zero to four i64 parameters or one str parameter. Return i64 or unit.",
    "S309": "A function can reach its end without returning. Add a return on every path.",
    "S310": "Unreachable statement after return, break, continue or a terminal conditional.",
    "S312": "Indexed assignment is unsupported. Use xs = array_replace(xs, index, value) on a var binding.",
    "S314": "break must appear inside a for or while loop.",
    "S315": "continue must appear inside a for or while loop.",
    "S316": "A function cannot span source files. Keep the full declaration and body in one file.",
    "S317": "A unit procedure yields no value. Call it as a statement. Only unit procedures allow a bare return.",
    "S401": "Source or token limit exceeded. Use at most 1048576 bytes and 262144 tokens including end of file.",
    "S402": "Nesting is too deep. Split the expression or nested blocks into smaller pieces.",
    "S403": "Too many live locals. The 32 slots include parameters and two slots per active for loop.",
    "S404": "Too many function parameters. Use at most four.",
    "S405": "Function code exceeds 65536 bytes or the 4 MiB code section is full. Split or reduce generated code.",
    "S406": "Too many functions. Use at most 256 functions including main.",
    "S407": "The 16 KiB UTF-8 string pool is full. Shorten the literals.",
    "S408": "The 8 KiB constant array pool is full. Reuse a binding or use a computed initializer.",
    "S409": "Use a literal integer from 0 through 1023 for array lengths or repetition counts.",
    "S410": "A function needs more than 4480 words of array storage. Reduce array lengths or temporary copies.",
    "S500": "Invalid command or arguments. Use --help for the command list.",
    "S501": "Input, allocation or native compiler error. Check file access and size.",
    "S503": "Cannot create the output. Use an unused .exe path in a writable directory.",
    "S504": "Unknown diagnostic code. Use a code such as S305 or R008.",
    "S505": "The local runner could not verify or start its newly built program. Check the working directory.",
    "S506": "The local runner could not remove its temporary executable. Check the path in the diagnostic.",
    "R001": "Division or remainder by zero. Validate the divisor before using it.",
    "R002": "Wrong number of command line arguments. Match the main signature.",
    "R003": "Expected a signed i64 decimal integer. Check the digits and range.",
    "R004": "Call stack limit reached. Reduce recursion or use an iterative algorithm.",
    "R005": "The Windows performance counter is unavailable. Try an untimed build.",
    "R006": "Code point index out of range. Use 0 <= i < codepoint_count(s), in Unicode scalars.",
    "R007": "Array index out of range. Use 0 <= i < array_len(xs) for reads and replacements.",
    "R008": "Assertion failed. Inspect the bool expression at the indicated line and UTF-8 byte column.",
    "R009": "Invalid Windows UTF-16 text argument or insufficient input storage.",
    "R010": "Could not write program output. Check standard output and available memory.",
    "R011": "Redirect standard input from a file or pipe when calling stdin_text.",
    "R012": "Text exceeds the 1048576-byte UTF-8 limit. Reduce the input or concatenation size.",
    "R013": "Standard input contains invalid UTF-8. Supply complete Unicode scalar sequences.",
    "R014": "Text storage exhausted. Each call to main has a 32 MiB temporary text budget.",
    "R015": "Invalid scalar range. Use 0 <= start <= end <= codepoint_count(text) for str_slice.",
    "R016": "Reading standard input failed. Verify the input stream and its availability.",
    "R017": "Invalid Unicode scalar. Use 0 through 1114111 excluding surrogate values 55296 through 57343.",
    "S507": "Invalid compiler sources or platform ABI. Check platform/abi.gy and the compiler source list.",
    "S508": "Cannot link this Windows platform library. Check platform/windows-x64.gyl and its version."
}
def explain(a):
    for code,message in DIAGNOSTICS.items():
        next_code=a.unique()
        a.load(C,B,16); a.ripAddress(D,a.wide(code)); a.imported('_wcsicmp')
        a.nonzero(A,next_code)
        text=json.dumps(dict(ok=True,code=code,message=message),separators=(',',':'))
        a.ripAddress(C,a.literal(text.replace('%','%%')+'\n')); a.imported('printf')
        a.imm(A,0); a.jump('finish')
        a.mark(next_code)
