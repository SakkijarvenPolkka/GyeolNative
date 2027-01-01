"""Choose a native scalar check. Results and errors are one JSON object on stdout."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scalar_proof import (ROOT, TARGETS, JSON_LIMIT, Refusal, decode, artifact_limit,
                          declared_target, project_claim, project_export, read, require)


SCOPES = {"source": "scalar-source", "verify": "scalar-arithmetic", "recheck": "scalar-io"}
WINDOWS = sys.platform == "win32"
SUFFIX = ".exe" if WINDOWS else ""
BIN = ROOT / "build"
EXAMPLES = """Examples from native/ after building the compiler and both checkers
  scalar.py source examples/pop_delay.gy
  scalar.py source examples/pixel_offset.gy --target bare-x64
  scalar.py verify build/delay.json --object build/delay.o
  scalar.py recheck examples/scalar_io.json build/observed.jsonl

Use trusted local executables. Checker inputs are relative to the working directory.
Exit 0 means a match in the reported scope, 1 invalid data or mismatch,
and 2 usage, unavailable input/tool, unsupported profile or budget refusal.
"""


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal("usage", message=message)


class Once(argparse.Action):
    def __call__(self, parser, namespace, value, option_string=None):
        if getattr(namespace, self.dest) is not None:
            parser.error(option_string + " may be given only once")
        setattr(namespace, self.dest, value)


def arguments(argv):
    p = Parser(description=__doc__, epilog=EXAMPLES, allow_abbrev=False,
               formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = p.add_subparsers(dest="mode", required=True)
    def command(mode, summary):
        return commands.add_parser(mode, help=summary, description=summary, allow_abbrev=False)
    source = command("source", "Compile standalone arithmetic claims without executing a program.")
    source.add_argument("unit", metavar="FILE.gy")
    source.add_argument("--target", choices=(*TARGETS, "bare-x64"), action=Once,
                        help="export target, default linux-x64")
    source.add_argument("--dev", action="store_true", help="use the explicit uncertified development compiler")
    source.add_argument("--compiler", type=Path, action=Once, help="path to gyeol")
    source.add_argument("--max-bytes", metavar="N", action=Once, help="local byte limit for the report")
    verify = command("verify", "Independently replay a hosted ELF64 or COFF arithmetic proof.")
    verify.add_argument("proof", metavar="PROOF.json")
    verify.add_argument("--work", metavar="N", action=Once, help="local replay quota in checker work units")
    verify.add_argument("--max-bytes", metavar="N", action=Once, help="local byte limit per artifact")
    verify.add_argument("--object", metavar="FILE", action=Once)
    verify.add_argument("--manifest", metavar="FILE", action=Once, help="requires --object")
    recheck = command("recheck", "Compare observed integers with a trusted scalar-io v1 statement.")
    recheck.add_argument("statement", metavar="STATEMENT.json")
    recheck.add_argument("rows", metavar="OBSERVATIONS.jsonl")
    recheck.add_argument("--work", metavar="N", action=Once, help="local observation work units")
    recheck.add_argument("--max-bytes", metavar="N", action=Once, help="local byte limit per file")
    for sub, tool in [(verify, "gyeol-verify"), (recheck, "gyeol-recheck")]:
        sub.add_argument("--checker", type=Path, action=Once, help="path to " + tool)
    if any(item in ("--help", "-h") for item in argv):
        if len(argv) != 1 and not (len(argv) == 2 and argv[0] in SCOPES):
            p.error("use --help alone or directly after a mode")
    opts = p.parse_args(argv)
    if opts.mode == "verify" and opts.manifest is not None and opts.object is None:
        p.error("--manifest requires --object")
    for value in vars(opts).values():
        if isinstance(value, str) and (not value or value.startswith("--")):
            p.error("expected a nonempty value without a leading double dash")
    return opts


def invalid_number(value):
    raise ValueError("Expected exact integer JSON")


def invoke(tool, args, role):
    # A supplied path is authoritative. Never search PATH, drop a file
    # option or substitute a different program after a failure.
    try:
        path = tool.resolve(strict=True)
        require(path.is_file(), role + "_unavailable")
        p = subprocess.run([path, *args], input=b"", capture_output=True, timeout=180)
    except (OSError, RuntimeError) as exc:
        raise Refusal(role + "_unavailable") from exc
    except subprocess.TimeoutExpired as exc:
        raise Refusal(role + "_timeout") from exc
    if p.returncode == 2 and not p.stdout and p.stderr.startswith((b"R018 ", b"R019 ")):
        raise Refusal("io_error", code=p.stderr[:4].decode("ascii"))
    require(p.returncode in (0, 1, 2) and not p.stderr, role + "_failed")
    try:
        # Native budget diagnostics can contain counts larger than i64.
        # Keep exact decimal integers for both counts and counterexamples.
        reply = json.loads(p.stdout, parse_float=invalid_number, parse_constant=invalid_number)
    except (ValueError, RecursionError) as exc:
        raise Refusal(role + "_failed") from exc
    require(type(reply) is dict and reply.get("ok") is (p.returncode == 0), role + "_failed")
    return reply, p.returncode


def source(opts):
    maximum = artifact_limit(opts.max_bytes) or JSON_LIMIT
    target = opts.target or "linux-x64"
    compiler = opts.compiler or BIN / ("gyeol.exe" if WINDOWS else "gyeol-linux-x64")
    require(Path(opts.unit).is_file(), "io_error")
    with TemporaryDirectory() as work:
        report = Path(work) / "report.json"
        reply, status = invoke(compiler, [*(["dev"] if opts.dev else []), "proof", opts.unit, "-o", report, "--target", target], "compiler")
        if status:
            detail = reply.get("contractFailure", {})
            require(type(detail) is dict, "compiler_failed")
            why = detail.get("reason", "compiler_refused")
            if reply.get("code") == "S362":
                why = "unsupported_profile"
            return dict(ok=False, reason=why, diagnostic=reply), 2 if why in ("unsupported_profile", "spec_budget") else status
        if opts.dev:
            require(reply.get("certified") is False and reply.get("mode") == "development", "compiler_failed")
        doc = decode(read(report, maximum), maximum)
    require(type(doc) is dict and type(doc.get("exports")) is list and doc["exports"], "invalid_proof")
    if target == "bare-x64":
        require(doc.get("format") == "gyeol-bare-arithmetic-v1" and doc.get("target") == target and
                doc.get("scope") == "standalone-i64" and doc.get("basis") == "checked-symbol" and
                doc.get("image") is False, "unsupported_profile")
    else:
        require(declared_target(doc) == target, "unsupported_target")
    claims = []
    for row in doc["exports"]:
        if target == "bare-x64":
            _, spec = project_claim(row, hosted=False)
        else:
            spec = project_export(row, TARGETS[target][2], raw=True)["spec"]
        claims.append(dict(symbol=row["symbol"], arithmetic=row["arithmetic"], cases=spec["cases"]))
    return dict(ok=True, target=target, independentReplay=False, exports=claims), 0


def replay(opts):
    if opts.mode == "verify":
        args = [opts.proof]
        for name, value in [("--object", opts.object), ("--manifest", opts.manifest)]:
            if value is not None:
                args.extend((name, value))
    else:
        args = [opts.statement, opts.rows]
    for name, value in [("--work", opts.work), ("--max-bytes", opts.max_bytes)]:
        if value is not None:
            args.extend((name, value))
    checker = opts.checker or BIN / ("gyeol-" + opts.mode + SUFFIX)
    reply, status = invoke(checker, args, "checker")
    require(reply.get("scope") == SCOPES[opts.mode], "wrong_checker")
    if status:
        require(type(reply.get("reason")) is str, "checker_failed")
    elif opts.mode == "verify":
        require(reply.get("objectCompared") is (opts.object is not None) and
                reply.get("manifestCompared") is (opts.manifest is not None), "checker_failed")
    return reply, status


def main(argv):
    scope = SCOPES.get(argv[0] if argv else "", "scalar-cli")
    try:
        opts = arguments(argv)
        reply, status = source(opts) if opts.mode == "source" else replay(opts)
        if opts.mode == "source" and opts.dev:
            reply.update(certified=False, mode="development")
    except Refusal as err:
        reply, status = dict(ok=False, **err.details), 2
    except OSError:
        reply, status = dict(ok=False, reason="io_error"), 2
    print(json.dumps(dict(reply, scope=scope), separators=(",", ":")))
    return status


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
