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
SCHEMA, VERSION, FOUR_INPUT_VERSION = "gyeol.scalar-proof", 1, 2
TARGETS = {"linux-x64": ("ELF64", "sysv-amd64", "s"),
           "windows-x64": ("COFF", "ms-x64", "w")}
JSON_LIMIT, OBJECT_LIMIT = 4 << 20, 32 << 20
CASES, EXPORTS, CODE_BYTES = 65536, 256, 65536
MIN, MAX = -(1 << 63), (1 << 63) - 1
SPEC = {"result", "cases", "domain", "evidence"}
POLY = {"add", "sub", "mul"}
EXHAUSTIVE = POLY | {"div", "mod", "min", "max", "band", "bor", "bxor"}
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
        data = stream.read(limit + 1)
    require(len(data) <= limit, "spec_budget", file=path.name, limit=limit)
    return data


def decode(raw):
    require(len(raw) <= JSON_LIMIT, "spec_budget", limit=JSON_LIMIT)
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


def expression(text, arity, poly):
    """Check the scalar token set and reference grid minimum. Never evaluate a term."""
    require(type(text) is str, "invalid_formula")
    cursor = count = 0

    def take(ch):
        nonlocal cursor
        require(text.startswith(ch, cursor), "invalid_formula", formulaOffset=cursor)
        cursor += 1

    def term(depth):
        nonlocal cursor, count
        count += 1
        require(depth <= 12 and count <= 32, "spec_budget", formulaOffset=cursor)
        found = TOKEN.match(text, cursor)
        require(found, "invalid_formula", formulaOffset=cursor)
        token, cursor = found[0], found.end()
        if token in ("x0", "x1", "x2") or (arity == 4 and token == "x3"):
            index = int(token[1])
            require(index < arity, "invalid_formula")
            return tuple(int(i == index) for i in range(arity))
        if token[0] == "-" or token[0].isdigit():
            unsigned = token.lstrip("-")
            base = 16 if unsigned.startswith("0x") else 10
            digits = (unsigned[2:] if base == 16 else unsigned).lstrip("0") or "0"
            require(len(digits) <= 19, "invalid_formula")
            n = int(digits, base) * (-1 if token[0] == "-" else 1)
            require(MIN <= n <= MAX, "invalid_formula")
            return (0,) * arity
        require(token in (POLY if poly else EXHAUSTIVE), "unsupported_formula")
        take("(")
        left = term(depth + 1)
        take(",")
        right = term(depth + 1)
        take(")")
        return tuple(a+b if token == "mul" else max(a, b) for a, b in zip(left, right))

    degrees = term(0)
    require(cursor == len(text), "invalid_formula", formulaOffset=cursor)
    return degrees


def project_export(row, marker, *, raw=False):
    # Legacy companions always require a nonempty concrete sweep or grid.
    # Only the source adapter can project an explicitly tagged raw proof.
    methods = ("exhaustive", "polynomial", "bitvector") if raw else ("exhaustive", "polynomial")
    require(type(row) is dict and row.get("arithmetic") in methods, "unsupported_profile")
    proof = row.get("proof")
    require(type(proof) is dict and proof.get("scope") == "function" and
            not {"maxBytes", "maxInstructions", "maxBranches", "requireSimd"}.intersection(proof),
            "unsupported_profile")
    name, axes = row.get("symbol"), row.get("inputRanges")
    require(type(name) is str and re.fullmatch(r"(?!gyeol_)(?!.*__)[A-Za-z][A-Za-z0-9_]*", name),
            "invalid_symbol")
    require(type(axes) is list and 1 <= len(axes) <= 4, "invalid_range")
    require(len(axes) <= 3 or row["arithmetic"] != "polynomial", "unsupported_profile")
    link = row.get("linkSymbol")
    prefix = "gyeol_v1_" + marker + "i" * (len(axes) + 1)
    require(type(link) is str and link.startswith(prefix + "_"), "binding_mismatch")
    parts = link[len(prefix)+1:].split("_", 2)
    require(len(parts) == 3 and parts[2] == name and
            all(re.fullmatch("[0-9a-f]{16}", item) for item in parts[:2]), "binding_mismatch")
    ranges, widths = [], []
    for i, axis in enumerate(axes):
        require(type(axis) is dict and axis.keys() == {"argument", "min", "max", "check"} and
                type(axis["argument"]) is int and axis["argument"] == i and
                axis["check"] == "GYEOL_DEBUG header" and
                type(axis["min"]) is int and type(axis["max"]) is int and
                MIN <= axis["min"] <= axis["max"] <= MAX, "invalid_range", argument=i)
        ranges.append(dict(argument=i, min=axis["min"], max=axis["max"], check=axis["check"]))
        widths.append(axis["max"] - axis["min"] + 1)

    poly = row["arithmetic"] == "polynomial"
    spec = row.get("spec")
    require(type(spec) is dict and spec.keys() == (SPEC | {"grid"} if poly else SPEC) and
            spec["domain"] == "inputRanges" and spec["evidence"] == "decoded-x86-64",
            "unsupported_profile")
    degrees = expression(spec["result"], len(axes), poly)
    claim = dict(result=spec["result"], cases=spec["cases"])
    if poly:
        grid = spec["grid"]
        require(type(grid) is list and len(grid) == len(axes), "invalid_grid")
        for i, (n, width, degree) in enumerate(zip(grid, widths, degrees)):
            require(type(n) is int and min(width, degree + 1) <= n <= width,
                    "invalid_grid", argument=i)
        widths = claim["grid"] = grid
    if row["arithmetic"] == "bitvector":
        require(type(claim["cases"]) is int and claim["cases"] == 0, "invalid_coverage")
    else:
        require(type(claim["cases"]) is int and 1 <= claim["cases"] <= CASES and
                prod(widths) == claim["cases"], "invalid_coverage")
    claim.update(evidence=spec["evidence"], domain=spec["domain"])
    return dict(symbol=name, linkSymbol=link, arithmetic=row["arithmetic"], inputRanges=ranges, spec=claim)


def declared_target(doc):
    pair = doc.get("format"), doc.get("abi")
    for name, profile in TARGETS.items():
        if pair == profile[:2]:
            return name
    raise Refusal("unsupported_target")


def project(raw, obj, target=None):
    """One ordered projection for compiler products and independently replayed pairs."""
    require(len(obj) <= OBJECT_LIMIT, "spec_budget", limit=OBJECT_LIMIT)
    doc = decode(raw)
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
    require(type(rows) is list and 1 <= len(rows) <= EXPORTS, "invalid_exports")
    exports, seen = [], set()
    for i, row in enumerate(rows):
        try:
            item = project_export(row, marker)
            require(item["symbol"] not in seen, "duplicate_symbol")
            # Bind the exported arithmetic bytes before publishing a bundle.
            # Decoding and independent arithmetic stay in verify_scalar.
            start, code = row.get("offset"), row.get("hex")
            require(type(start) is int and start >= 0 and type(code) is str and
                    0 < len(code) <= 2 * CODE_BYTES and len(code) % 2 == 0 and
                    re.fullmatch("[0-9a-f]+", code), "invalid_proof")
            require(obj[start:start+len(code)//2].hex() == code, "object_mismatch")
            seen.add(item["symbol"])
            exports.append(item)
        except Refusal as error:
            error.details["exportIndex"] = i
            raise
    version = FOUR_INPUT_VERSION if any(len(e["inputRanges"]) == 4 for e in exports) else VERSION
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


def replay(raw, obj, manifest, companion, checker):
    # Replay the very same snapshots, including the caller's original
    # manifest. The Gyeol file API accepts only local relative paths.
    require(checker.is_file(), "checker_unavailable")
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "proof.json").write_bytes(raw)
        (work / "object.bin").write_bytes(obj)
        (work / "manifest.json").write_bytes(companion)
        proc = subprocess.run([checker.resolve(), "proof.json", "--object", "object.bin",
                               "--manifest", "manifest.json"], cwd=work, input=b"", capture_output=True)
    require(proc.returncode in (0, 1, 2) and not proc.stderr, "checker_failed")
    verdict = decode(proc.stdout)
    require(type(verdict) is dict and verdict.get("scope") == "scalar-arithmetic" and
            verdict.get("ok") is (proc.returncode == 0), "checker_failed")
    if proc.returncode:
        require(type(verdict.get("reason")) is str, "checker_failed")
        raise Refusal(**{k: v for k, v in verdict.items() if k not in ("ok", "scope")})
    results = []
    for row in manifest["exports"]:
        spec = row["spec"]
        result = dict(symbol=row["symbol"], arithmetic=row["arithmetic"], cases=spec["cases"])
        if "grid" in spec:
            result["grid"] = spec["grid"]
        results.append(result)
    compare(verdict, dict(ok=True, scope="scalar-arithmetic", proofSha256=manifest["proofSha256"],
                          objectCompared=True, manifestCompared=True, objectSha256=manifest["objectSha256"],
                          exports=results), "checker")


def encode(doc):
    data = (json.dumps(doc, indent=2) + "\n").encode("ascii")
    require(len(data) <= JSON_LIMIT, "spec_budget", limit=JSON_LIMIT)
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
        for verb, name in (("proof", "proof.json"), ("object", "object.bin")):
            proc = subprocess.run([compiler, verb, unit, "-o", Path(tmp) / name, "--target", args.target],
                                  cwd=tmp, input=b"", capture_output=True)
            reply = decode(proc.stdout)
            if proc.returncode or reply != {"ok": True} or reply["ok"] is not True or proc.stderr:
                raise Refusal("compiler_refused", command=verb, diagnostic=reply)
        raw = read(Path(tmp) / "proof.json", JSON_LIMIT)
        obj = read(Path(tmp) / "object.bin", OBJECT_LIMIT)
    manifest = project(raw, obj, args.target)
    files = {"proof.json": raw, "object.bin": obj, "manifest.json": encode(manifest)}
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


def execute(args):
    if args.mode == "emit":
        doc = emit(args)
    else:
        if args.mode == "check":
            companion = read(args.manifest, JSON_LIMIT)
            given = decode(companion)
            require(type(given) is dict and given.get("schema") == SCHEMA and
                    type(given.get("version")) is int and given["version"] in (VERSION, FOUR_INPUT_VERSION),
                    "unsupported_version")
        raw, obj = read(args.proof, JSON_LIMIT), read(args.object, OBJECT_LIMIT)
        doc = project(raw, obj)
        if args.mode == "check":
            require(given["version"] == doc["version"], "unsupported_version")
            compare(given, doc, "manifest")
        else:
            companion = encode(doc)
        if args.target is not None:
            declared = declared_target(doc)
            require(args.target == declared, "target_mismatch",
                    requestedTarget=args.target, declaredTarget=declared)
        replay(raw, obj, doc, companion, args.checker)
        if args.mode == "create":
            publish(args.output, companion)
    return dict(ok=True, scope="scalar-proof-manifest", schema=SCHEMA, version=doc["version"],
                independentReplay=args.mode != "emit", exports=len(doc["exports"]),
                proofSha256=doc["proofSha256"], objectSha256=doc["objectSha256"])


class SingleTarget(argparse.Action):
    def __call__(self, parser, namespace, value, option_string=None):
        if getattr(namespace, self.dest) is not None:
            parser.error("--target may be given only once")
        setattr(namespace, self.dest, value)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="mode", required=True)
    emit_cmd = commands.add_parser("emit", help="compile a new three-file bundle", allow_abbrev=False)
    emit_cmd.add_argument("source", type=Path)
    emit_cmd.add_argument("--compiler", type=Path, required=True)
    emit_cmd.add_argument("--target", choices=TARGETS, required=True)
    emit_cmd.add_argument("-o", dest="output", type=Path, required=True, metavar="NEW_DIRECTORY")
    create = commands.add_parser("create", help="replay a legacy pair and add a manifest", allow_abbrev=False)
    create.add_argument("-o", dest="output", type=Path, required=True, metavar="NEW_FILE")
    check = commands.add_parser("check", help="match a manifest and replay the pair", allow_abbrev=False)
    check.add_argument("manifest", type=Path)
    for sub in (create, check):
        checker = "gyeol-verify.exe" if sys.platform == "win32" else "gyeol-verify"
        sub.add_argument("--checker", type=Path, default=ROOT / "build" / checker)
        sub.add_argument("--target", action=SingleTarget, choices=TARGETS,
                         help="require the proof format and ABI to match this target")
        sub.add_argument("--proof", type=Path, required=True)
        sub.add_argument("--object", type=Path, required=True)
    try:
        reply = execute(parser.parse_args())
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
