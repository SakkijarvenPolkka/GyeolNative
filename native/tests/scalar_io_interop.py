"""Check one arithmetic example through the separate proof and IO CLIs."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
from subprocess import run
import sys
from tempfile import TemporaryDirectory

NATIVE = Path(__file__).resolve().parents[1]
WIN = sys.platform == "win32"
TARGET = "windows-x64" if WIN else "linux-x64"
SUFFIX = ".exe" if WIN else ""
TOOL = NATIVE / "bootstrap/scalar_proof.py"
# The expected IO statement is a separate, fixed file. Never generate it
# from the producer's output or the manifest that is being compared.
DECLARATION = b"@spec { range0: -7 7 range1: -5 5 result: sub(max(x0,x1),min(x0,x1)) }\n"


def exercise(compiler, work):
    events = []

    def invoke(label, command, reason=None, status=0, raw=False):
        proc = run(command, cwd=work, input=b"", capture_output=True, timeout=60)
        assert proc.returncode == status and not proc.stderr, (label, proc.returncode, proc.stdout, proc.stderr)
        if raw:
            events.append(dict(label=label, exit=status, sha256=sha256(proc.stdout).hexdigest()))
            return proc.stdout
        assert proc.stdout.count(b"\n") == 1
        reply = json.loads(proc.stdout)
        assert reply["ok"] is (status == 0) and reply.get("reason") == reason, (label, reply)
        events.append(dict(label=label, exit=status, reply=reply))
        return reply

    def build(src, name):
        executable = work / (name + SUFFIX)
        invoke("check " + name, [compiler, "dev", "check", src, "--json"])
        invoke("build " + name, [compiler, "dev", "build", src, "-o", executable])
        return executable

    verify = build(NATIVE / "verify_scalar.gy", "gyeol-verify")
    recheck = build(NATIVE / "recheck_scalar.gy", "gyeol-recheck")
    source = DECLARATION + (NATIVE / "examples/scalar_io.gy").read_bytes()
    statement = (NATIVE / "examples/scalar_io.json").read_bytes()
    (work / "gap.gy").write_bytes(source)
    (work / "io.json").write_bytes(statement)
    invoke("check --export", [compiler, "dev", "check", "--export", "gap.gy", "--json"])
    gap = build("gap.gy", "gap")
    invoke("header", [compiler, "dev", "header", "gap.gy", "-o", "gap.h"])
    rows = invoke("gap", [gap], raw=True)
    expected = [[a, b, abs(a-b)] for b in range(-5, 6) for a in range(-7, 8)]
    assert [json.loads(line) for line in rows.splitlines()] == expected
    (work / "gap.jsonl").write_bytes(rows)
    tool = [sys.executable, "-I", "-B", "-S", TOOL]
    emit = ["--dev", "--compiler", compiler, "--target", TARGET, "-o"]
    generated = invoke("emit", [*tool, "emit", "gap.gy", *emit, "bundle"])
    assert generated["independentReplay"] is False and generated["exports"] == 1
    proof, obj, manifest = ["bundle/" + n for n in ("proof.json", "object.bin", "manifest.json")]
    files = {n: (work/n).read_bytes() for n in (proof, obj, manifest)}
    bundle = json.loads(files[manifest])
    assert bundle["schema"] == "gyeol.scalar-proof" and bundle["version"] == 1
    claim, = bundle["exports"]
    spec = json.loads(statement)
    assert claim["symbol"] == spec["symbol"] == "gap"
    assert claim["arithmetic"] == spec["coverage"] == "exhaustive"
    assert claim["inputRanges"] == [dict(r, check="GYEOL_DEBUG header") for r in spec["inputRanges"]]
    assert claim["spec"]["result"] == spec["result"]
    assert claim["spec"]["cases"] == spec["cases"] == len(expected)
    args = [proof, "--object", obj, "--manifest", manifest]
    verified = invoke("native proof verifier", [verify, *args])
    assert verified == dict(ok=True, scope="scalar-arithmetic", objectCompared=True, manifestCompared=True,
                            proofSha256=sha256(files[proof]).hexdigest(), objectSha256=sha256(files[obj]).hexdigest(),
                            exports=[dict(symbol="gap", arithmetic="exhaustive", cases=len(expected))])
    pair = ["--proof", proof, "--object", obj]
    checked = invoke("check", [*tool, "check", manifest, *pair, "--checker", verify])
    created = invoke("create", [*tool, "create", *pair, "--checker", verify, "-o", "created.json"])
    assert checked == created and checked["independentReplay"] is True
    assert generated["certified"] is False and {"mode", "certified"}.isdisjoint(checked)
    assert generated == dict(checked, independentReplay=False, certified=False, mode="development")
    assert (work / "created.json").read_bytes() == files[manifest]
    replayed = invoke("IO checker", [recheck, "io.json", "gap.jsonl"])
    assert replayed == dict(ok=True, scope="scalar-io", symbol="gap", coverage="exhaustive",
                            arity=2, cases=len(expected))

    # A valid arithmetic proof cannot stand in for observations, or vice versa.
    for name in (proof, manifest):
        error = invoke(name+" as IO", [recheck, name, "gap.jsonl"], "unsupported_version", 2)
        assert error["scope"] == "scalar-io" and "gyeol-verify" in error["message"]
    error = invoke("proof CLI to IO checker", [recheck, *args], "usage", 2)
    assert "gyeol-verify" in error["message"]
    invoke("IO as proof", [verify, "io.json"], "unsupported_version", 2)

    # A recognized object format must still supply its own ABI.
    no_abi = json.loads(files[proof])
    del no_abi["abi"]
    (work / "no-abi.json").write_text(json.dumps(no_abi), encoding="ascii")
    invoke("missing ABI", [verify, "no-abi.json"], "invalid_artifact", 1)

    # A standalone arithmetic report is a third format. It contains checked
    # symbols but supplies neither a hosted object ABI nor observed rows.
    bare = NATIVE / "examples/bare_scalar.gy"
    invoke("bare report", [compiler, "dev", "proof", bare, "-o", "bare.json", "--target", "bare-x64"])
    rejected = invoke("bare as proof", [verify, "bare.json"], "unsupported_profile", 2)
    assert rejected["scope"] == "scalar-arithmetic"
    error = invoke("bare as IO", [recheck, "bare.json", "gap.jsonl"], "unsupported_version", 2)
    assert error["scope"] == "scalar-io" and "gyeol-verify" not in error["message"]
    invoke("bare as manifest input", [*tool, "create", "--proof", "bare.json", "--object", obj,
                                       "--checker", verify, "-o", "bare-v1.json"], "unsupported_target", 1)
    assert not (work / "bare-v1.json").exists()
    invoke("wrong checker", [*tool, "check", manifest, *pair, "--checker", recheck], "checker_failed", 1)
    lines = rows.splitlines(keepends=True)
    (work / "changed.jsonl").write_bytes(b"".join(lines[:-1]) + b"[7,5,3]\n")
    error = invoke("last answer", [recheck, "io.json", "changed.jsonl"], "spec_mismatch", 1)
    assert (error["recordIndex"], error["inputs"], error["expected"], error["actual"]) == (164, [7, 5], 2, 3)
    invalid = [
        ("wrong", source.replace(b"return max(delta,-delta);", b"return max(delta,-delta)+1;"),
         dict(reason="spec_mismatch", inputs=[-7, -5], expected=2, actual=3)),
        ("budget", b"@spec { range0:0 65536 work:2 proof:exhaustive result:x0 }\nfn ident(x:i64)->i64 { return x; }\n",
         dict(reason="spec_budget", actual=65537, limit=65536)),
        ("domain", b"@spec { range0:9223372036854775807 9223372036854775807 result:add(x0,1) }\n"
         b"fn overflow(x:i64)->i64 { return x+1; }\n", dict(reason="spec_domain", inputs=[(1 << 63)-1])),
    ]
    for name, content, wanted in invalid:
        (work / (name+".gy")).write_bytes(content)
        error = invoke(name, [*tool, "emit", name+".gy", *emit, name], "compiler_refused", 1)
        diag = error["diagnostic"]
        assert error["command"] == "proof" and diag["code"] == "S324"
        assert {k:diag["contractFailure"][k] for k in wanted} == wanted
        assert not (work/name).exists()
    assert files == {n:(work/n).read_bytes() for n in files}
    assert (work / "io.json").read_bytes() == statement and (work / "gap.jsonl").read_bytes() == rows
    return dict(passed=len(events), events=events, accepted=sum(e["exit"] == 0 for e in events),
                expectedRefusals=sum(e["exit"] != 0 for e in events), rows=len(expected))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled.")
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, default=NATIVE / "build" /
                        ("gyeol.exe" if WIN else "gyeol-linux-x64"))
    parser.add_argument("--out", type=Path, help="Keep the example and verdicts in a new directory.")
    args = parser.parse_args()
    if args.out:
        folder = args.out.resolve()
        folder.mkdir()
        result = exercise(args.compiler.resolve(), folder)
        (folder / "interop.json").write_text(json.dumps(result, indent=2)+"\n", "ascii")
    else:
        with TemporaryDirectory() as tmp:
            result = exercise(args.compiler.resolve(), Path(tmp))
    print(json.dumps({k:v for k, v in result.items() if k != "events"}, sort_keys=True))
