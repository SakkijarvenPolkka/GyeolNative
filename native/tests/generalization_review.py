"""Request reasons for new fixture matches and fixed input/profile logic in Git.

The report records review decisions. It cannot establish generality. The
comparison reads committed objects without invoking the compiler or network.
"""
import argparse
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import sys
import tokenize

ROOT = Path(__file__).resolve().parents[2]
REVIEWS = ".github/generalization-reviews"
FIXTURE_DIRS = ("native/tests/", "native/bench/")
FIXTURE_TYPES = {".py", ".gy", ".gya", ".gir", ".c", ".cpp", ".h", ".s", ".json", ".txt"}


def git(root, *args, data=None):
    p = subprocess.run(["git", "-C", root, *args], input=data, capture_output=True)
    if p.returncode:
        raise ValueError(p.stderr.decode("utf8", "replace").strip() or f"git {args[0]} failed")
    return p.stdout


def commit(root, ref):
    return git(root, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()


def role(path):
    if path.startswith(FIXTURE_DIRS):
        if Path(path).suffix.lower() in FIXTURE_TYPES:
            return "fixture"
    elif path.startswith("native/") and not path.startswith(("native/examples/", "native/docs/")):
        if path.endswith((".gy", ".gya")):
            return "product"
    return None


def tree(root, revision, reasons):
    # Read the actual Git blobs, including deleted or edited fixtures at base.
    result = {}
    listing = git(root, "ls-tree", "-rz", "--full-tree", revision, "--", "native", reasons)
    for entry in listing.rstrip(b"\0").split(b"\0"):
        if not entry:
            continue
        info, raw_path = entry.split(b"\t", 1)
        path = raw_path.decode()
        if role(path) or path == reasons:
            mode, kind, oid = info.split()
            if kind != b"blob" or mode not in (b"100644", b"100755"):
                raise ValueError(f"expected a regular tracked file at {path}")
            result[path] = oid
    if not all(any(role(p) == name for p in result) for name in ("product", "fixture")):
        raise ValueError(f"{revision} lacks native product sources or test fixtures")
    return result


def blobs(root, ids):
    ids = sorted(ids)
    stream = BytesIO(git(root, "cat-file", "--batch", data=b"\n".join(ids) + b"\n"))
    result = {}
    for expected in ids:
        oid, kind, size = stream.readline().split()
        data = stream.read(int(size))
        if oid != expected or kind != b"blob" or len(data) != int(size) or stream.read(1) != b"\n":
            raise ValueError("invalid git cat-file batch")
        result[oid] = data.decode("utf-8-sig")
    return result


# Lex values rather than matching substrings of register names or hex strings.
# Integer magnitudes are compared across radix and separator choices.
NUMBER = (r"(?<!\w)(?:0[xX]_?[\da-fA-F][\da-fA-F_]*|0[bB]_?[01][01_]*|"
          r"\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d[\d_]*)?)(?!\w)")
STRING = r'"(?:\\.|[^"\\])*"' + "|" + r"'(?:\\.|[^'\\])*'"
TOKEN = re.compile(rf"(//.*)|({STRING})|({NUMBER})|[a-zA-Z_]\w*|==|!=|<=|>=|->|&&|\|\||\.\.|\S")
LITERAL = re.compile(rf"{NUMBER}|['\"]([\w./-]{{6,}})['\"]")
SEED = re.compile(r"(?i)\b\w*seed\w*\b|\b(?:random|default_rng)\s*\(")
# Short dimension names are complete identifiers. "K_F64" is not a k dimension.
DIM = (r"(?i:\b(?:m|n|k|d|(?:\w+_)?(?:sizes?|dims?|dimensions?|rows?|cols?|columns?|"
       r"width|height|shapes?|length|len|stride|extent|depth|batch|rounds?|count|elements))\b"
       r"(?:\s*\([^()]*\))?(?:\s*:\s*\w+)?)")
OP = r"(?:==|!=|<=|>=|<|(?<!-)>|=)"
SIZE = re.compile(rf"{DIM}\s*{OP}\s*-?\s*({NUMBER})|({NUMBER})\s*{OP}\s*{DIM}")
# Drop grouping around a single name or literal, retaining call parentheses.
GROUP = re.compile(rf"(^|\b(?:if|while|return)|[!(<>=|&,])\s*\(\s*"
                   rf"((?:[a-zA-Z_]\w*\s*\.\s*)*[a-zA-Z_]\w*|-?\s*{NUMBER})\s*\)")
AXIS = re.compile(r"(?i)(?:^|[_\W])(?:arity|argc|args?|axes|axis|inputs?|bindings?|slots?|"
                  r"ranges?|formals?|parameters?|profiles?|polynomial|exhaustive|"
                  r"(?:one|two|three|four|five)_mask)(?=$|[_\W]|\d)")
FIXED_NAME = re.compile(r'(?i)\b(?:\w+_)?(?:slot|input|range|arg|axis|binding|profile)_?\d+\b|"x\d+"')
COMPARE = re.compile(r"==|!=|<=|>=|<|(?<!-)>|\bcmpi?\b")
SYMBOL = re.compile(r'\b[A-Z][A-Z_\d]+\b|"[^"]+"')


def number(text):
    text = text.replace("_", "")
    if text.lower().startswith(("0x", "0b")):
        return Decimal(int(text, 0))
    return Decimal(text)


def records(path, text):
    """One normalized statement per comparison, retaining the first source line."""
    if path.endswith(".gya"):
        for line, raw in enumerate(text.splitlines(), 1):
            code = raw.partition("#")[0].strip()
            # ">", "text" and "bytes" encode raw data, including generated help.
            # Treat the payload as one literal, not as executable predicates.
            if code.startswith(">"):
                code = '"' + code[1:] + '"'
            elif re.match(r"(?:bytes|text)\s+", code):
                code = '"' + code.split(maxsplit=2)[-1].removesuffix(r"\00") + '"'
            if code:
                yield line, code
        return
    start, depth, parts = 0, 0, []
    for line, raw in enumerate(text.splitlines(), 1):
        for token in TOKEN.finditer(raw):
            if token[1]:
                break
            item = token[0]
            if not parts:
                start = line
            parts.append(item)
            depth += (item == "[") - (item == "]")
            if item in ("{", "}") or (item == ";" and not depth):
                yield start, " ".join(parts)
                parts = []
    if parts:
        yield start, " ".join(parts)


def literals(code):
    if code.startswith('"') and code.endswith('"'):
        if re.fullmatch(r"[\w./-]{6,}", code[1:-1]):
            yield code[1:-1]
        return
    for match in LITERAL.finditer(code):
        yield match[1] if match[1] is not None else number(match[0])


def fixture_lines(path, text):
    if path.endswith(".py"):
        # Keep embedded Gyeol programs, but ignore Python comments.
        lines = text.splitlines()
        for token in tokenize.tokenize(BytesIO(text.encode()).readline):
            if token.type == tokenize.COMMENT:
                line, col = token.start
                lines[line - 1] = lines[line - 1][:col]
        yield from enumerate(lines, 1)
    else:
        c_source = Path(path).suffix.lower() in {".c", ".cpp", ".h"}
        for i, line in enumerate(text.splitlines(), 1):
            code = line.partition("//")[0]
            if c_source:
                code = re.sub(r"(?i)\b(0x[\da-f]+|\d+)(?:u(?:ll?)?|ll?u?)\b", r"\1", code)
            yield i, code


def evidence(old, new, data, wanted):
    # One witness per value avoids a cross-product of common dimensions.
    examples = {}
    for version, snapshot in (("head", new), ("base", old)):
        for path, oid in snapshot.items():
            if role(path) != "fixture" or (version == "base" and new.get(path) == oid):
                continue
            for line, code in fixture_lines(path, data[oid]):
                for value in literals(code):
                    if value in wanted:
                        examples.setdefault(value, f"{version}:{path}:{line}")
    return examples


def changed(old, new, data):
    for path, oid in new.items():
        if role(path) != "product" or oid == old.get(path):
            continue
        before = [code for _, code in records(path, data.get(old.get(path), ""))]
        after = list(records(path, data[oid]))
        diff = SequenceMatcher(None, before, [code for _, code in after])
        for op, _, _, start, stop in diff.get_opcodes():
            if op != "equal":
                for line, code in after[start:stop]:
                    yield path, line, code


def operands(code):
    """Use grouping-insensitive predicates without changing the reported code."""
    while True:
        reduced = GROUP.sub(r"\1 \2", code)
        if reduced == code:
            return code
        code = reduced


def profile(code):
    if FIXED_NAME.search(code):
        return True
    if not AXIS.search(code):
        return False
    if re.search(r"\bconst\s+\w+\s*=", code):
        return True
    name, assign, value = code.partition(" = ")
    if assign and AXIS.search(name) and re.fullmatch(rf"(?:-?\s*{NUMBER}|{SYMBOL.pattern})\s*;?", value):
        return True
    if re.search(r"(?i)\b(?:if|while|return)\b[\s!(]*\w*profile\w*\s*\(", code):
        return True
    for clause in re.split(r"&&|\|\|", code):
        if AXIS.search(clause):
            if COMPARE.search(clause) and (LITERAL.search(clause) or SYMBOL.search(clause)):
                return True
            if re.search(r"(?:\[|;|\()\s*(?:\d+|[A-Z][A-Z_0-9]*)\s*[\])]", clause):
                return True
    return False


def matches(old, new, data):
    additions = list(changed(old, new, data))
    wanted = {value for _, _, code in additions for value in literals(code)}
    fixtures = evidence(old, new, data, wanted) if wanted else {}
    known = set()
    if fixtures:
        for path, oid in old.items():
            if role(path) == "product":
                for _, code in records(path, data[oid]):
                    known.update(v for v in literals(code) if v in fixtures)

    groups = defaultdict(list)
    for path, line, code in additions:
        values = list(dict.fromkeys(literals(code)))
        test = "" if code.startswith('"') else operands(code)
        if profile(test):
            groups[path, "fixed-input-or-profile"].append(dict(line=line, code=code))
        sizes = {number(m[1] or m[2]) for m in SIZE.finditer(test)} if values else set()
        hits = []
        for value in values:
            if value not in fixtures:
                continue
            if SEED.search(test):
                why = "seed"
            elif value != 0 and value in sizes:
                why = "size"
            elif value not in known and value not in (0, 1):
                why = "new-to-product"
            else:
                continue
            hits.append(dict(value=str(value), witness=fixtures[value], why=why))
        if hits:
            groups[path, "fixture-literal"].append(dict(line=line, code=code, matches=hits))
    return groups


def unique_fields(pairs):
    record = {}
    for key, value in pairs:
        if key in record:
            raise ValueError(f"duplicate review key: {key}")
        record[key] = value
    return record


def reasons_for(text, groups):
    reasons = {}
    entries = json.loads(text, object_pairs_hook=unique_fields)
    if not isinstance(entries, list):
        raise ValueError("review records must be a JSON list")
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"path", "id", "reason"}:
            raise ValueError("each review needs exactly path, id and reason")
        if not all(isinstance(v, str) for v in entry.values()):
            raise ValueError("review fields must be strings")
        key = entry["path"], entry["id"]
        if key not in groups or key in reasons:
            raise ValueError(f"stale, duplicate or unmatched review record for {key}")
        reason = entry["reason"].strip()
        letters = [c for c in reason.casefold() if c.isalpha()]
        if len(letters) < 16 or len(set(letters)) < 6 or re.match(r"(?i)^(todo|tbd|placeholder)\b", reason):
            raise ValueError(f"explain why this group is legitimate in a review reason for {key}")
        reasons[key] = reason
    return reasons


def review(root, base, head):
    target, tip = commit(root, base), commit(root, head)
    common = git(root, "merge-base", "--all", target, tip).decode().splitlines()
    if len(common) != 1:
        raise ValueError("a unique merge base and full history are required")
    start = common[0]
    if tip == start:
        raise ValueError("head must contain a commit beyond its merge base")
    path = f"{REVIEWS}/{start}.json"
    old, new = tree(root, start, path), tree(root, tip, path)
    data = blobs(root, set(old.values()) | set(new.values()))
    warnings = []
    for (source, rule), sites in sorted(matches(old, new, data).items()):
        # A changed branch body invalidates review even when the predicate survives.
        blob = new[source].decode("ascii")
        key = json.dumps([start, source, blob, rule, sites], sort_keys=True, separators=(",", ":"))
        digest = sha256(key.encode()).hexdigest()
        warnings.append(dict(path=source, sourceBlob=blob, rule=rule, id=digest, sites=sites))
    compared = sorted(p for p in new if role(p) == "product" and old.get(p) != new[p])
    report = dict(base=start, target=target, head=tip, records=path,
                  changedProductFiles=compared, warnings=warnings)
    try:
        reasons = reasons_for(data.get(new.get(path), "[]"), {(w["path"], w["id"]) for w in warnings})
    except ValueError as exc:
        report["error"] = str(exc)
        reasons = {}
    for warning in warnings:
        warning["reason"] = reasons.get((warning["path"], warning["id"]))
    report["missing"] = sum(w["reason"] is None for w in warnings)
    report["ok"] = "error" not in report and not report["missing"]
    return report


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--base", help="target commit or ref, required for a review")
    cli.add_argument("--head", default="HEAD", help="committed PR tip (default HEAD)")
    cli.add_argument("--self-test", action="store_true", help="exercise isolated local Git fixtures")
    args = cli.parse_args()
    if args.self_test:
        if args.base or args.head != "HEAD":
            cli.error("choose either --self-test or a committed range")
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from generalization_review_cases import run
        return run()
    if not args.base:
        cli.error("pass --base and, optionally, --head")
    try:
        report = review(ROOT, args.base, args.head)
    except (ValueError, OSError, InvalidOperation, tokenize.TokenError, SyntaxError) as exc:
        report = dict(ok=False, error=str(exc))
    print(json.dumps(report, sort_keys=True, indent=2))
    if "error" in report:
        return 2
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
