"""Emit, create or independently check a Gyeol scalar proof manifest."""
import argparse
from hashlib import sha256
import json
from math import prod
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "gyeol.scalar-proof"
VERSION, FOUR_INPUT_VERSION, EXTENDED_VERSION, WIDE_VERSION, FLOAT_VERSION, MATH_VERSION = 1, 2, 3, 4, 5, 6
MIXED_VERSION = 7
STACK_VERSION = 8
TARGETS = {"linux-x64": ("ELF64", "sysv-amd64", "s"),
           "windows-x64": ("COFF", "ms-x64", "w")}
# Catalog-synchronized defaults. These remain available in a standalone tools tree.
JSON_LIMIT = 4194304
OBJECT_LIMIT = 33554432
MANIFEST_LIMIT = 16777216
LEGACY_CASES = 65536
SYSV_GPRS = 6
MIN, MAX = -(1 << 63), (1 << 63) - 1
SPEC = {"result", "cases", "domain", "evidence"}
POLY = {"add", "sub", "mul"}
SHIFTS = {"shl", "sar", "shr"}
FLOATS = {f"f{bits}{op}" for bits in (32, 64) for op in ("add", "sub", "mul", "div")}
UNARY = {f"f{bits}{op}" for bits in (32, 64) for op in ("sin", "cos", "exp", "log")}
FUSED = {f"f{bits}fma" for bits in (32, 64)}
BITVECTOR = POLY | SHIFTS | FLOATS | UNARY | FUSED | {"min", "max", "band", "bor", "bxor"}
OPERATORS = {"polynomial": POLY, "bitvector": BITVECTOR, "exhaustive": BITVECTOR | {"div", "mod"}}
TOKEN = re.compile(r"-?(?:0x[0-9a-fA-F]+|[0-9]+)|[A-Za-z][A-Za-z0-9]*")


class Refusal(Exception):
    def __init__(self, reason, **details):
        self.details = dict(reason=reason, **details)
        super().__init__(reason)


def require(ok, reason, **details):
    if not ok:
        raise Refusal(reason, **details)


def read(path, limit):
    require(path.is_file(), "io_error", file=path.name)
    with path.open("rb") as stream:
        data = stream.read(min(path.stat().st_size,limit))
        require(not stream.read(1), "spec_budget", file=path.name, limit=limit)
    require(len(data) <= limit, "spec_budget", file=path.name, limit=limit)
    return data


def decode(raw, limit=JSON_LIMIT):
    require(len(raw) <= limit, "spec_budget", limit=limit)
    # Limit nesting before allocation. Braces and escaped quotes inside a
    # JSON string have no effect on depth. The decoder handles syntax errors.
    depth = 0
    quoted = escaped = False
    for c in raw:
        if quoted:
            if escaped:
                escaped = False
            elif c == 92:
                escaped = True
            elif c == 34:
                quoted = False
        elif c == 34:
            quoted = True
        elif c in (91, 123):
            depth += 1
            require(depth <= 8, "invalid_json", message="Excessive nesting.")
        elif c in (93, 125):
            depth -= 1
            require(depth >= 0, "invalid_json")

    def unique(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), "invalid_json", message="Duplicate JSON key.")
        return obj

    def integer(token):
        require(len(token) <= 20, "invalid_json")
        n = int(token)
        require(MIN <= n <= MAX, "invalid_json")
        return n

    def invalid(_):
        raise Refusal("invalid_json", message="Expected integer numbers.")

    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_int=integer,
                          parse_float=invalid, parse_constant=invalid)
    except (ValueError, RecursionError) as error:
        raise Refusal("invalid_json") from error


def expression(text, arity, operators):
    """Check the scalar token set and reference grid minimum. Never evaluate a term."""
    require(type(text) is str, "invalid_formula")
    cursor = 0

    def take(ch):
        nonlocal cursor
        require(text.startswith(ch, cursor), "invalid_formula", formulaOffset=cursor)
        cursor += 1

    # One pending frame per opening operator. Formula length and the
    # surrounding input budget bound the stack, independently of Python's
    # recursion limit. Each frame collects its own operand degrees.
    pending = []
    while True:
        found = TOKEN.match(text, cursor)
        require(found, "invalid_formula", formulaOffset=cursor)
        token, cursor = found[0], found.end()
        immediate = False
        if re.fullmatch(r"x(?:0|[1-9][0-9]*)", token):
            require(len(token) - 1 <= len(str(arity)), "invalid_formula")
            index = int(token[1:])
            require(index < arity, "invalid_formula")
            degrees = {index: 1}
        elif token[0] == "-" or token[0].isdigit():
            unsigned = token.lstrip("-")
            base = 16 if unsigned.startswith("0x") else 10
            digits = (unsigned[2:] if base == 16 else unsigned).lstrip("0") or "0"
            require(len(digits) <= 19, "invalid_formula")
            n = int(digits, base) * (-1 if token[0] == "-" else 1)
            require(MIN <= n <= MAX, "invalid_formula")
            immediate = token[0].isdigit() and n < 64
            degrees = {}
        else:
            require(token in operators, "unsupported_formula")
            take("(")
            size = 1 if token in UNARY else 3 if token in FUSED else 2
            pending.append((token, size, []))
            continue
        while pending:
            op, size, operands = pending[-1]
            if op in SHIFTS and operands:
                require(immediate, "invalid_formula",
                        formulaOffset=found.start())
            operands.append(degrees)
            if len(operands) < size:
                take(",")
                break
            take(")")
            pending.pop()
            # Combine disjointly owned maps, merging into the largest.
            # Most subexpressions mention only a few positional inputs.
            degrees = max(operands, key=len)
            for other in operands:
                if other is degrees:
                    continue
                for index, amount in other.items():
                    prior = degrees.get(index, 0)
                    degrees[index] = prior + amount if op == "mul" else max(prior, amount)
            # A completed operator cannot serve as a shift literal.
            immediate = False
        else:
            require(cursor == len(text), "invalid_formula", formulaOffset=cursor)
            return tuple(degrees.get(i, 0) for i in range(arity))


def project_claim(row, *, hosted, raw=False):
    """Validate one complete arithmetic claim. Bare reports omit the C header check."""
    require(type(row) is dict and type(row.get("arithmetic")) is str and
            (row["arithmetic"] in OPERATORS or raw and row["arithmetic"] == "piecewise"), "unsupported_profile")
    name, axes = row.get("symbol"), row.get("inputRanges")
    require(type(name) is str and re.fullmatch(r"(?!gyeol_)(?!.*__)[A-Za-z][A-Za-z0-9_]*", name),
            "invalid_symbol")
    require(type(axes) is list and len(axes) >= 1, "invalid_range")
    fields = {"argument", "min", "max"}
    if hosted:
        fields.add("check")
    ranges, widths = [], []
    for i, axis in enumerate(axes):
        require(type(axis) is dict and axis.keys() == fields and
                type(axis["argument"]) is int and axis["argument"] == i and
                (not hosted or axis["check"] == "GYEOL_DEBUG header") and
                type(axis["min"]) is int and type(axis["max"]) is int and
                MIN <= axis["min"] <= axis["max"] <= MAX, "invalid_range", argument=i)
        ranges.append(dict(argument=i, min=axis["min"], max=axis["max"]))
        if hosted:
            ranges[-1]["check"] = axis["check"]
        widths.append(axis["max"] - axis["min"] + 1)

    poly = row["arithmetic"] == "polynomial"
    spec = row.get("spec")
    # Existing companion versions have no representation of a partition.
    # Expose its raw measures only to the source reporter.
    if row["arithmetic"] == "piecewise":
        require(type(spec) is dict and spec.keys() == SPEC | {"pieces"} and
                spec["domain"] == "inputRanges" and spec["evidence"] == "decoded-x86-64",
                "unsupported_profile")
        expression(spec["result"], len(axes), POLY | {"min", "max"})
        require(type(spec["pieces"]) is int and type(spec["cases"]) is int and
                0 < spec["pieces"] <= spec["cases"] <= prod(widths), "invalid_coverage")
        return ranges, dict(spec)
    require(type(spec) is dict and spec.keys() == (SPEC | {"grid"} if poly else SPEC) and
            spec["domain"] == "inputRanges" and spec["evidence"] == "decoded-x86-64",
            "unsupported_profile")
    degrees = expression(spec["result"], len(axes), OPERATORS[row["arithmetic"]])
    claim = dict(result=spec["result"], cases=spec["cases"])
    if poly:
        grid = spec["grid"]
        require(type(grid) is list and len(grid) == len(axes), "invalid_grid")
        for i, (n, width, degree) in enumerate(zip(grid, widths, degrees)):
            require(type(n) is int and min(width, degree + 1) <= n <= width,
                    "invalid_grid", argument=i)
        widths = claim["grid"] = grid
    # Count concrete evaluations only. A bitvector proof covers every input
    # symbolically. Replay derives its own decision graph and work budget.
    expected = 0 if row["arithmetic"] == "bitvector" else prod(widths)
    require(type(claim["cases"]) is int and claim["cases"] == expected, "invalid_coverage")
    claim.update(evidence=spec["evidence"], domain=spec["domain"])
    return ranges, claim


def signature_types(link):
    # The target marker precedes the result and each positional argument.
    require(type(link) is str, "binding_mismatch")
    letters = link[len("gyeol_v1_") + 1:].split("_", 1)[0]
    require(re.fullmatch("[ifr]+", letters), "binding_mismatch")
    return letters


def project_export(row, marker, *, raw=False):
    ranges, claim = project_claim(row, hosted=True, raw=raw)
    proof = row.get("proof")
    require(type(proof) is dict and proof.get("scope") == "function" and
            not {"maxBytes", "maxInstructions", "maxBranches", "requireSimd", "checkedFields",
                 "maxLiterals", "maxRodataBytes", "requireBranchless"}.intersection(proof),
            "unsupported_profile")
    name, link = row["symbol"], row.get("linkSymbol")
    letters = signature_types(link)
    prefix = "gyeol_v1_" + marker + letters
    require(len(letters) == len(ranges) + 1 and link.startswith(prefix + "_"), "binding_mismatch")
    for i, span in enumerate(ranges):
        if letters[i + 1] == "f":
            require(0 <= span["min"] and span["max"] < 1 << 32, "invalid_range", argument=i)
    parts = link[len(prefix)+1:].split("_", 2)
    require(len(parts) == 3 and parts[2] == name and
            all(re.fullmatch("[0-9a-f]{16}", item) for item in parts[:2]), "binding_mismatch")
    return dict(symbol=name, linkSymbol=link, arithmetic=row["arithmetic"], inputRanges=ranges, spec=claim)


def manifest_version(row):
    """Choose the oldest wire format capable of representing this export."""
    formula = row["spec"]["result"]
    letters = signature_types(row["linkSymbol"])
    if len(row["inputRanges"]) > SYSV_GPRS:
        return STACK_VERSION
    if len(set(letters)) > 1:
        return MIXED_VERSION
    if letters[0] != "i" or any(op + "(" in formula for op in UNARY | FUSED):
        return MATH_VERSION
    if any(op + "(" in formula for op in FLOATS):
        return FLOAT_VERSION
    # Each binary call contributes one comma and adds two terms to the
    # complete prefix expression. Select from the observable claim only.
    if (len(row["inputRanges"]) > 4 or 2 * formula.count(",") + 1 > 32 or
            any(op + "(" in formula for op in SHIFTS)):
        return WIDE_VERSION
    depth = 0
    for char in formula:
        if char == "(":
            depth += 1
            if depth > 12:
                return WIDE_VERSION
        elif char == ")":
            depth -= 1
    four = len(row["inputRanges"]) == 4
    if (row["arithmetic"] == "bitvector" or row["spec"]["cases"] > LEGACY_CASES or
            (four and row["arithmetic"] == "polynomial")):
        return EXTENDED_VERSION
    return FOUR_INPUT_VERSION if four else VERSION


def declared_target(doc):
    pair = doc.get("format"), doc.get("abi")
    for name, profile in TARGETS.items():
        if pair == profile[:2]:
            return name
    raise Refusal("unsupported_target")


def project(raw, obj, target=None, maximum=None):
    """One ordered projection for compiler products and independently replayed pairs."""
    require(len(obj) <= (maximum or OBJECT_LIMIT), "spec_budget", limit=maximum or OBJECT_LIMIT)
    doc = decode(raw, maximum or JSON_LIMIT)
    require(type(doc) is dict, "invalid_proof")
    target_name = declared_target(doc)
    require(target is None or target == target_name, "unsupported_target")
    fmt, abi, marker = TARGETS[target_name]
    keys = {"format", "abi", "objectBytes", "exports"}
    if fmt == "COFF":
        keys.add("scope")
        require(doc.get("scope") == "verified-leaf", "unsupported_profile")
    require(doc.keys() == keys, "unsupported_profile")
    require(type(doc["objectBytes"]) is int and 0 < len(obj) == doc["objectBytes"], "object_mismatch")
    rows = doc["exports"]
    require(type(rows) is list and rows, "invalid_exports")
    exports, seen = [], set()
    for i, row in enumerate(rows):
        try:
            item = project_export(row, marker)
            require(item["symbol"] not in seen, "duplicate_symbol")
            # Bind the exported arithmetic bytes before publishing a bundle.
            # Decoding and independent arithmetic stay in verify_scalar.
            start, code = row.get("offset"), row.get("hex")
            require(type(start) is int and start >= 0 and type(code) is str and
                    0 < len(code) <= 2 * len(obj) and len(code) % 2 == 0 and
                    re.fullmatch("[0-9a-f]+", code), "invalid_proof")
            require(obj[start:start+len(code)//2].hex() == code, "object_mismatch")
            seen.add(item["symbol"])
            exports.append(item)
        except Refusal as error:
            error.details["exportIndex"] = i
            raise
    version = max(map(manifest_version, exports))
    return dict(schema=SCHEMA, version=version, format=fmt, abi=abi, objectBytes=len(obj),
                proofSha256=sha256(raw).hexdigest(), objectSha256=sha256(obj).hexdigest(),
                exports=exports)


def compare(actual, expected, path):
    """Object member order is immaterial. Array order and integer types are exact."""
    require(type(actual) is type(expected), "field_mismatch", field=path)
    if type(expected) is dict:
        require(actual.keys() == expected.keys(), "field_mismatch", field=path)
        for key in expected:
            compare(actual[key], expected[key], path + "." + key)
    elif type(expected) is list:
        require(len(actual) == len(expected), "field_mismatch", field=path)
        for i, item in enumerate(expected):
            compare(actual[i], item, f"{path}[{i}]")
    else:
        require(actual == expected, "field_mismatch", field=path)


def replay(raw, obj, manifest, companion, checker, units=None, maximum=None):
    # Replay the very same snapshots, including the caller's original
    # manifest. The Gyeol file API accepts only local relative paths.
    require(checker.is_file(), "checker_unavailable")
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "proof.json").write_bytes(raw)
        (work / "object.bin").write_bytes(obj)
        (work / "manifest.json").write_bytes(companion)
        command = [checker.resolve(), "proof.json", "--object", "object.bin", "--manifest", "manifest.json"]
        if units is not None:
            command.extend(["--work", units])
        if maximum is not None:
            command.extend(["--max-bytes", str(maximum)])
        proc = subprocess.run(command, cwd=work, input=b"", capture_output=True)
    require(proc.returncode in (0, 1, 2) and not proc.stderr, "checker_failed")
    verdict = decode(proc.stdout, maximum or JSON_LIMIT)
    require(type(verdict) is dict and verdict.get("scope") == "scalar-arithmetic" and
            verdict.get("ok") is (proc.returncode == 0), "checker_failed")
    if proc.returncode:
        require(type(verdict.get("reason")) is str, "checker_failed")
        raise Refusal(**{k: v for k, v in verdict.items() if k not in ("ok", "scope")})
    results = []
    checked = verdict.get("exports")
    require(type(checked) is list and len(checked)==len(manifest["exports"]), "checker_failed")
    for row, actual in zip(manifest["exports"], checked):
        spec = row["spec"]
        result = dict(symbol=row["symbol"], arithmetic=row["arithmetic"], cases=spec["cases"])
        if "grid" in spec:
            result["grid"] = spec["grid"]
        if type(actual) is dict and "replayCases" in actual:
            require(row["arithmetic"] == "bitvector", "checker_failed")
            result["replayCases"] = prod(r["max"]-r["min"]+1 for r in row["inputRanges"])
        results.append(result)
    compare(verdict, dict(ok=True, scope="scalar-arithmetic", proofSha256=manifest["proofSha256"],
                          objectCompared=True, manifestCompared=True, objectSha256=manifest["objectSha256"],
                          exports=results), "checker")


def encode(doc, limit=MANIFEST_LIMIT):
    data = (json.dumps(doc, indent=2) + "\n").encode("ascii")
    require(len(data) <= limit, "spec_budget", limit=limit)
    return data


def publish(path, data):
    # Never replace a caller's input or an existing result.
    stream = path.open("xb")
    try:
        with stream:
            stream.write(data)
    except OSError:
        path.unlink()
        raise


def emit(args):
    # Give both public commands the same immutable single-file source snapshot.
    compiler = args.compiler.resolve(strict=True)
    require(args.source.is_file(), "io_error", file=args.source.name)
    with TemporaryDirectory() as tmp:
        unit = Path(tmp) / "unit.gy"
        shutil.copyfile(args.source, unit)
        expected = {"ok": True}
        if args.dev:
            expected.update(certified=False, mode="development")
        for verb, name in (("proof", "proof.json"), ("object", "object.bin")):
            proc = subprocess.run([compiler, *(["dev"] if args.dev else []), verb, unit, "-o", Path(tmp) / name, "--target", args.target],
                                  cwd=tmp, input=b"", capture_output=True)
            reply = decode(proc.stdout)
            if (proc.returncode or reply != expected or reply["ok"] is not True or
                    (args.dev and reply["certified"] is not False) or proc.stderr):
                raise Refusal("compiler_refused", command=verb, diagnostic=reply)
        raw = read(Path(tmp) / "proof.json", args.max_bytes or JSON_LIMIT)
        obj = read(Path(tmp) / "object.bin", args.max_bytes or OBJECT_LIMIT)
    manifest = project(raw, obj, args.target, args.max_bytes)
    files = {"proof.json": raw, "object.bin": obj, "manifest.json": encode(manifest, args.max_bytes or MANIFEST_LIMIT)}
    args.output.mkdir()
    written = []
    try:
        for name, data in files.items():
            path = args.output / name
            publish(path, data)
            written.append(path)
    except OSError:
        for path in written:
            path.unlink()
        args.output.rmdir()
        raise
    return manifest


def artifact_limit(maximum):
    if maximum is not None:
        require(maximum.isascii() and maximum.isdecimal() and len(maximum.lstrip("0")) <= len(str(MAX)), "usage")
        maximum = int(maximum.lstrip("0") or "0")
        require(0 < maximum <= MAX, "usage")
    return maximum


def execute(args):
    args.max_bytes = maximum = artifact_limit(args.max_bytes)
    if args.mode == "emit":
        doc = emit(args)
    else:
        if args.mode == "check":
            companion = read(args.manifest, maximum or MANIFEST_LIMIT)
            given = decode(companion, maximum or MANIFEST_LIMIT)
            require(type(given) is dict and given.get("schema") == SCHEMA and
                    type(given.get("version")) is int and
                    VERSION <= given["version"] <= STACK_VERSION,
                    "unsupported_version")
        raw, obj = read(args.proof, maximum or JSON_LIMIT), read(args.object, maximum or OBJECT_LIMIT)
        doc = project(raw, obj, maximum=maximum)
        if args.mode == "check":
            require(given["version"] == doc["version"], "unsupported_version")
            compare(given, doc, "manifest")
        else:
            companion = encode(doc, maximum or MANIFEST_LIMIT)
        if args.target is not None:
            declared = declared_target(doc)
            require(args.target == declared, "target_mismatch",
                    requestedTarget=args.target, declaredTarget=declared)
        replay(raw, obj, doc, companion, args.checker, args.work, maximum)
        if args.mode == "create":
            publish(args.output, companion)
    return dict(ok=True, scope="scalar-proof-manifest", schema=SCHEMA, version=doc["version"],
                independentReplay=args.mode != "emit", exports=len(doc["exports"]),
                proofSha256=doc["proofSha256"], objectSha256=doc["objectSha256"])


class Once(argparse.Action):
    def __call__(self, parser, namespace, value, option_string=None):
        if getattr(namespace, self.dest) is not None:
            parser.error(option_string + " may be given only once")
        setattr(namespace, self.dest, value)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="mode", required=True)
    emit_cmd = commands.add_parser("emit", help="compile a new three-file bundle", allow_abbrev=False)
    emit_cmd.add_argument("--dev", action="store_true", help="use the explicit uncertified development compiler")
    emit_cmd.add_argument("source", type=Path)
    emit_cmd.add_argument("--compiler", type=Path, required=True)
    emit_cmd.add_argument("--target", choices=TARGETS, required=True)
    emit_cmd.add_argument("-o", dest="output", type=Path, required=True, metavar="NEW_DIRECTORY")
    create = commands.add_parser("create", help="replay a legacy pair and add a manifest", allow_abbrev=False)
    create.add_argument("-o", dest="output", type=Path, required=True, metavar="NEW_FILE")
    check = commands.add_parser("check", help="match a manifest and replay the pair", allow_abbrev=False)
    check.add_argument("manifest", type=Path)
    for sub in (emit_cmd, create, check):
        sub.add_argument("--max-bytes", action=Once, metavar="N", help="local byte limit per artifact")
    for sub in (create, check):
        checker = "gyeol-verify.exe" if sys.platform == "win32" else "gyeol-verify"
        sub.add_argument("--checker", type=Path, default=ROOT / "build" / checker)
        sub.add_argument("--work", action=Once, metavar="N", help="local replay quota in checker work units")
        sub.add_argument("--target", action=Once, choices=TARGETS,
                         help="require the proof format and ABI to match this target")
        sub.add_argument("--proof", type=Path, required=True)
        sub.add_argument("--object", type=Path, required=True)
    try:
        args = parser.parse_args()
        reply = execute(args)
        if args.mode == "emit" and args.dev:
            reply.update(certified=False, mode="development")
    except Refusal as error:
        reply = dict(ok=False, **error.details)
    except FileExistsError:
        reply = dict(ok=False, reason="output_exists")
    except OSError:
        reply = dict(ok=False, reason="io_error")
    print(json.dumps(reply, separators=(",", ":")))
    return int(not reply["ok"])


if __name__ == "__main__":
    raise SystemExit(main())
