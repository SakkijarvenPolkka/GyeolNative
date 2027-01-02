"""Exercise the public scalar manifest CLI together with a freshly built compiler."""
import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "bootstrap/scalar_proof.py"
SAMPLE = ROOT / "examples/scalar_proof.gy"
HOST = "windows-x64" if sys.platform == "win32" else "linux-x64"
DEFAULT = ROOT / "build" / ("gyeol.exe" if HOST == "windows-x64" else "gyeol-linux-x64")
TARGETS = {"linux-x64": ("ELF64", "sysv-amd64"), "windows-x64": ("COFF", "ms-x64")}


def digest(data):
    return sha256(data).hexdigest()


def run(compiler, work, checker, branch):
    totals = dict(compiler=0, emitted=0, checked=0, created=0, refused=0, hostRuns=0)

    def command(argv, fail=False):
        reply = subprocess.run(argv, cwd=work, capture_output=True, input=b"", timeout=90)
        assert reply.returncode == int(fail) and not reply.stderr, (argv, reply)
        doc = json.loads(reply.stdout)
        assert doc["ok"] is (not fail), (argv, doc)
        return doc

    def tool(mode, *args, error=None, version=1):
        if mode != "emit":
            args = (*args, "--checker", checker)
        doc = command([sys.executable, "-I", "-B", "-S", TOOL, mode, *args], error is not None)
        if error is not None:
            assert doc["reason"] == error, doc
            totals["refused"] += 1
        else:
            assert doc["schema"] == "gyeol.scalar-proof" and doc["version"] == version, doc
            assert doc["independentReplay"] is (mode != "emit")
            totals[{"emit": "emitted", "check": "checked", "create": "created"}[mode]] += 1
        return doc

    def emit(source, target, folder, error=None, version=1):
        return tool("emit", "--dev", source, "--compiler", compiler, "--target", target, "-o", folder,
                    error=error, version=version)

    def pair(folder):
        return ["--proof", folder/"proof.json", "--object", folder/"object.bin"]

    def verify(folder, version=1):
        original = {p.name: p.read_bytes() for p in folder.iterdir()}
        assert set(original) == {"manifest.json", "proof.json", "object.bin"}
        doc = json.loads(original["manifest.json"])
        check = tool("check", folder/"manifest.json", *pair(folder), version=version)
        output = folder.with_suffix(".json")
        create = tool("create", *pair(folder), "-o", output, version=version)
        for reply in [check, create]:
            assert reply["proofSha256"] == digest(original["proof.json"]) == doc["proofSha256"]
            assert reply["objectSha256"] == digest(original["object.bin"]) == doc["objectSha256"]
            assert reply["exports"] == len(doc["exports"])
        assert output.read_bytes() == original["manifest.json"]
        absent = work / "absent-checker"
        for mode, args in [("check", [folder/"manifest.json"]), ("create", ["-o", absent])]:
            failure = command([sys.executable, "-I", "-B", "-S", TOOL, mode, *args,
                               *pair(folder), "--checker", work/"missing"], True)
            assert failure["reason"] == "checker_unavailable" and not absent.exists()
        assert original == {p.name: p.read_bytes() for p in folder.iterdir()}
        return doc

    for target, expected in TARGETS.items():
        folder = work / target
        emit(SAMPLE, target, folder)
        doc = verify(folder)
        assert (doc["format"], doc["abi"]) == expected
        assert doc["objectBytes"] == (folder/"object.bin").stat().st_size
        gap, squares = doc["exports"]
        assert gap["symbol"] == "gap" and gap["arithmetic"] == "exhaustive"
        assert gap["spec"] == dict(result="sub(max(x0,x1),min(x0,x1))", cases=289,
                                   evidence="decoded-x86-64", domain="inputRanges")
        assert squares["symbol"] == "squares" and squares["arithmetic"] == "polynomial"
        assert squares["spec"] == dict(result="mul(add(x0,x1),sub(x0,x1))", cases=9,
                                       grid=[3, 3], evidence="decoded-x86-64", domain="inputRanges")
        assert doc["schema"] == "gyeol.scalar-proof" and type(doc["version"]) is int and doc["version"] == 1
        for args in ([], ["--export"]):
            command([compiler, "dev", "check", *args, SAMPLE, "--json", "--target", target])
            totals["compiler"] += 1
        outputs = {}
        for verb in ("proof", "object", "header", "build"):
            dest = folder.with_name(target+"-"+verb+(".exe" if verb == "build" and target == "windows-x64" else ""))
            command([compiler, 'dev', verb, SAMPLE, "-o", dest, "--target", target])
            totals["compiler"] += 1
            outputs[verb] = dest.read_bytes()
        assert outputs["proof"] == (folder/"proof.json").read_bytes()
        assert outputs["object"] == (folder/"object.bin").read_bytes()
        proof = json.loads(outputs["proof"])
        assert "schema" not in proof and "version" not in proof
        assert len(proof["exports"]) == len(doc["exports"]) == 2
        def method(record, item):
            reported = record["machine"]["proof"]
            assert reported["arithmetic"] == item["arithmetic"]
            assert reported["casesPerPath"] == item["spec"]["cases"]

        for flags in ([], ["--symbols"]):
            info = command([compiler, "inspect", SAMPLE, *flags, "--json", "--target", target])
            rows = {f["name"]: f for f in info["functions"]}
            for item in doc["exports"]:
                method(rows[item["symbol"]], item)
        for actual, row in zip(doc["exports"], proof["exports"]):
            assert actual == {k: row[k] for k in ("symbol", "linkSymbol", "arithmetic", "inputRanges", "spec")}
            code = bytes.fromhex(row["hex"])
            start = row["offset"]
            assert code and outputs["object"][start:start+len(code)] == code
            assert outputs["build"].count(code) == 1 and row["linkSymbol"].encode() in outputs["header"]
        if target == HOST:
            for item in doc["exports"]:
                query = command([compiler, "query", SAMPLE, "--function", item["symbol"]])
                method(query["symbol"], item)
            assert subprocess.check_output([dest], cwd=work, timeout=30).split() == [b"42"]
            totals["hostRuns"] += 1

    # The same field rules cover singleton axes, integers beyond 2**53, the
    # full i64 cube, unused inputs, spelling and legacy exhaustive coverage.
    wide = work / "wide.gy"
    all_axes = " ".join(f"range{i}:{-(1<<63)} {(1<<63)-1}" for i in range(3))
    wide.write_text(f"@spec {{{all_axes} proof:poly result:x0}}\n"
                    "fn same(x:i64,y:i64,z:i64)->i64{return x;}\n"
                    "@spec {range0:0 0xff range1:-128 127 range2:3 3 "
                    "result:add(add(x0,x1),mul(x2,0x2A))}\n"
                    "fn adjust(a:i64,b:i64,c:i64)->i64{return a+b+c*42;}\n"
                    "@spec {range0:-3 3 proof:poly result:x0}\n"
                    "fn higher(x:i64)->i64{let q=x*x;return q+x-q;}\n"
                    "@spec {range0:0 1 proof:poly result:mul(x0,x0)}\n"
                    "fn shorter(x:i64)->i64{return x;}\n"
                    "@spec {range0:-9223372036854775808 9223372036854775807 proof:poly result:22}\n"
                    "fn constant(x:i64)->i64{return 22;}\n", encoding="ascii")
    for target in TARGETS:
        folder = work / ("wide-"+target)
        emit(wide, target, folder)
        same, adjust, higher, shorter, constant = verify(folder)["exports"]
        assert (same["spec"]["cases"], same["spec"]["grid"]) == (2, [2, 1, 1])
        assert same["inputRanges"] == [dict(argument=i, min=-(1<<63), max=(1<<63)-1,
                                            check="GYEOL_DEBUG header") for i in range(3)]
        assert adjust["spec"]["cases"] == 65536 and "0x2A" in adjust["spec"]["result"]
        # A higher implementation degree can enlarge the grid. A short
        # interval can cap it. A constant needs exactly one point.
        for row, width in [(higher, 3), (shorter, 2), (constant, 1)]:
            assert row["spec"]["grid"] == [width] and row["spec"]["cases"] == width

    # A different valid arithmetic implementation can have the same object size.
    sums = work / "sums.gy"
    sums.write_text(SAMPLE.read_text(encoding="ascii")
                    .replace("mul(add(x0,x1), sub(x0,x1))", "add(mul(x0,x0),mul(x1,x1))")
                    .replace("a*a - b*b", "a*a + b*b"), encoding="ascii")
    for target in TARGETS:
        folder = work / ("sums-"+target)
        emit(sums, target, folder)
        assert (folder/"object.bin").stat().st_size == (work/target/"object.bin").stat().st_size
        mixed = work / "mixed.json"
        diag = tool("create", "--proof", work/target/"proof.json", "--object", folder/"object.bin",
                    "-o", mixed, error="object_mismatch")
        assert diag["exportIndex"] == 1 and not mixed.exists()

    if branch:
        for target in TARGETS:
            folder = work / ("branch-"+target)
            emit(branch, target, folder)
            distance, clipped = verify(folder)["exports"]
            for row, formula, cases in [(distance, "sub(max(x0,x1),min(x0,x1))", 65536),
                                        (clipped, "min(max(x0,-8),8)", 256)]:
                assert row["arithmetic"] == "exhaustive"
                assert row["spec"] == dict(result=formula, cases=cases, domain="inputRanges",
                                           evidence="decoded-x86-64")

    # Compiler diagnostics must survive, including byte spans after UTF-8.
    bad_source = work / "invalid.gy"
    for hi, body, reason in [(7, "x+max(0,x-6)", "spec_mismatch"), (65536, "x", "spec_budget")]:
        source = (f"// 결\n@spec {{range0:0 {hi} work:2 proof:exhaustive result:x0}}\n"
                  f"fn last(x:i64)->i64{{return {body};}}\nfn main()->i64{{return last(7);}}\n").encode()
        bad_source.write_bytes(source)
        for target in TARGETS:
            fresh = work / "absent"
            failure = emit(bad_source, target, fresh, "compiler_refused")
            diag = failure["diagnostic"]
            assert diag["code"] == "S324" and diag["contractFailure"]["reason"] == reason
            why, span = diag["contractFailure"], diag["span"]
            if hi == 7:
                assert (why["inputs"], why["expected"], why["actual"]) == ([7], 7, 8)
                assert source[span["start"]:span["end"]] == b"+"
            else:
                assert (why["actual"], why["limit"]) == (65537, 65536)
            assert not fresh.exists() and bad_source.read_bytes() == source

    folder = work / HOST
    original = {p.name: p.read_bytes() for p in folder.iterdir()}
    emit(SAMPLE, HOST, folder, "output_exists")
    if checker:
        tool("create", *pair(folder), "-o", folder/"manifest.json", error="output_exists")
    manifest = original["manifest.json"]
    doc = json.loads(manifest)
    edited = work / "edited.json"

    def rejected(data, reason):
        edited.write_bytes(data)
        tool("check", edited, *pair(folder), error=reason)

    for value in (True, "1", 0, 2, 3, None):
        rejected(json.dumps(dict(doc, version=value)).encode(), "unsupported_version")
    rejected(json.dumps(dict(doc, schema="other")).encode(), "unsupported_version")
    rejected(original["proof.json"], "unsupported_version")
    for data in [b"\xef\xbb\xbf"+manifest, manifest+b" {}", b"\xff", b"["*1200+b"]"*1200,
                 manifest.replace(b'"version": 1', b'"version":1,"ver\\u0073ion":1'),
                 manifest.replace(b'"argument": 0', b'"argument":0,"argument":0', 1),
                 *[manifest.replace(b'"version": 1', b'"version":'+x) for x in
                   (b"1.0", b"1e0", b"NaN", b"Infinity", b"9223372036854775808")]]:
        rejected(data, "invalid_json")
    for path, value in [
        (["more"], 0), (["objectBytes"], True), (["abi"], "unknown"), (["objectSha256"], "0"*64),
        (["proofSha256"], "0"*64), (["exports"], doc["exports"][::-1]), (["exports"], doc["exports"][:1]),
        (["exports", 1], doc["exports"][0]), (["exports", 0, "linkSymbol"], "gap"),
        (["exports", 0, "arithmetic"], "sampled"), (["exports", 0, "spec", "grid"], [17, 17]),
        (["exports", 0, "spec", "result"], "x0"), (["exports", 0, "spec", "cases"], 288),
        (["exports", 1, "spec", "grid"], [1, 9]), (["exports", 0, "inputRanges", 0, "argument"], False),
        (["exports", 1, "inputRanges", 1, "max"], 9999), (["exports", 1, "spec", "extra"], None),
    ]:
        copy = row = deepcopy(doc)
        for key in path[:-1]:
            row = row[key]
        row[path[-1]] = value
        rejected(json.dumps(copy).encode(), "field_mismatch")

    # Prove that manifest order is flexible but every byte of a companion counts.
    edited.write_text(json.dumps(doc, sort_keys=True), encoding="ascii")
    tool("check", edited, *pair(folder))
    raw = work / "other.json"
    raw.write_bytes(original["proof.json"] + b"\n")
    alt = ["--proof", raw, "--object", folder/"object.bin"]
    tool("check", edited, *alt, error="field_mismatch")
    new = work / "never-created.json"
    for key, value, reason in [
        ("arithmetic", "sampled", "unsupported_profile"), ("spec", {}, "unsupported_profile"),
        ("inputRanges", [], "invalid_range"), ("symbol", "bad__name", "invalid_symbol")
    ]:
        bad = json.loads(original["proof.json"])
        bad["exports"][0][key] = value
        raw.write_text(json.dumps(bad), encoding="ascii")
        tool("create", *alt, "-o", new, error=reason)
        assert not new.exists()
    for key, value, reason in [("result", "min(x0,x1)", "unsupported_formula"),
                               ("result", "mul(x2,x1)", "invalid_formula"),
                               ("grid", [1, 9], "invalid_grid"), ("cases", 8, "invalid_coverage")]:
        bad = json.loads(original["proof.json"])
        bad["exports"][1]["spec"][key] = value
        raw.write_text(json.dumps(bad), encoding="ascii")
        failure = tool("create", *alt, "-o", new, error=reason)
        assert failure["exportIndex"] == 1 and not new.exists()
    raw.write_bytes(b" " * ((4 << 20) + 1))
    tool("create", *alt, "-o", new, error="spec_budget")
    assert not new.exists()

    padded = original["proof.json"].ljust((4 << 20) + 1)
    raw.write_bytes(padded)
    tool("create", *alt, "-o", new, "--max-bytes", str(len(padded)-1), error="spec_budget")
    assert not new.exists()
    tool("create", *alt, "-o", new, "--max-bytes", str(len(padded)))
    tool("check", new, *alt, "--max-bytes", str(len(padded)))
    new.unlink()
    for n in ("0","-1","3x",str(1<<63)):
        tool("create", *alt, "-o", new, "--max-bytes", n, error="usage")
        assert not new.exists()

    # A new digest can bind a false formula. Only the independent calculation
    # can expose the first differing arithmetic result in a consistent trio.
    if checker:
        # The reference minimum alone admits this grid. The independent
        # checker must still derive the exact grid from both polynomials.
        bad = json.loads(original["proof.json"])
        bad["exports"][1]["spec"].update(grid=[4, 3], cases=12)
        raw.write_text(json.dumps(bad), encoding="ascii")
        failure = tool("create", *alt, "-o", new, error="evidence_mismatch")
        assert failure["exportIndex"] == 1 and failure["expected"] == 9 and not new.exists()
        bad = json.loads(original["proof.json"])
        bad["exports"][0]["spec"]["result"] = "x0"
        raw.write_text(json.dumps(bad), encoding="ascii")
        doc["exports"][0]["spec"]["result"] = "x0"
        doc["proofSha256"] = digest(raw.read_bytes())
        edited.write_text(json.dumps(doc), encoding="ascii")
        for mode, args in [("create", ["-o", new]), ("check", [edited])]:
            failure = tool(mode, *args, *alt, error="spec_mismatch")
            assert (failure["inputs"], failure["expected"], failure["actual"]) == ([-8, -8], -8, 0)
            assert not new.exists()
    assert original == {p.name: p.read_bytes() for p in folder.iterdir()}

    # Force v3 with a single export. A small concrete run can stay in v1
    # even if the source requested the automatic method. The wire version
    # depends on the resulting evidence, never on a source annotation.
    auto = work / "automatic.gy"
    for lo, hi, ref, body, method, count, version in [
        (-37, 98, "div(x0,1)", "v", "exhaustive", 136, 1),
        (-37, 79000, "div(x0,1)", "v", "exhaustive", 79038, 3),
        (-(1 << 63), (1 << 63)-1, "max(x0,27)", "max(v,27)", "bitvector", 0, 3)
    ]:
        auto.write_text(f"@spec {{range0:{lo} {hi} proof:auto result:{ref}}}\n"
                        f"fn convert(v:i64)->i64{{return {body};}}\n", encoding="ascii")
        bundle = work / f"automatic-{count}"
        emit(auto, HOST, bundle, version=version)
        companion = verify(bundle, version=version)
        item, = companion["exports"]
        assert (item["arithmetic"], item["spec"]["cases"]) == (method, count)
        for wrong in {1, 2, 3, 4, 5, 6, 7} - {version}:
            edited.write_text(json.dumps(dict(companion, version=wrong)), encoding="ascii")
            tool("check", edited, *pair(bundle), error="unsupported_version")
        altered = json.loads((bundle/"proof.json").read_bytes())
        claim = altered["exports"][0]["spec"]
        for value in [False, count+1, -1 if count == 0 else 0]:
            claim["cases"] = value
            raw.write_text(json.dumps(altered), encoding="ascii")
            tool("create", "--proof", raw, "--object", bundle/"object.bin", "-o", new,
                 error="invalid_coverage")
            assert not new.exists()
        if method == "bitvector":
            claim.update(cases=count, result="div(x0,1)")
            raw.write_text(json.dumps(altered), encoding="ascii")
            tool("create", "--proof", raw, "--object", bundle/"object.bin", "-o", new,
                 error="unsupported_formula")
            assert not new.exists()
    # A replay budget belongs to the consumer and covers the whole document.
    large = work / "automatic-79038"
    tool("check", large/"manifest.json", *pair(large), "--work", "1", error="spec_budget")
    tool("check", large/"manifest.json", *pair(large), "--work", "4", version=3)
    tool("create", *pair(large), "-o", new, "--work", "1", error="spec_budget")
    assert not new.exists()

    # Producer opt-in does not raise the consumer's default. The same
    # snapshots replay completely with an independently chosen allowance.
    limits = subprocess.check_output([compiler, "capabilities", "--json"], cwd=work, timeout=90)
    budget = json.loads(limits)["machine"]["scalarChecks"]
    units = budget["workUnits"]
    maximum = units * budget["workUnitSize"] // 2
    auto.write_text(f"@spec {{range0:0 {maximum} work:{units+1} proof:exhaustive result:x0}}\n"
                    "fn same(v:i64)->i64{return v;}\n", encoding="ascii")
    extra = work / "above-default"
    emit(auto, HOST, extra, version=3)
    refusal = tool("check", extra/"manifest.json", *pair(extra), error="spec_budget")
    assert (refusal["actual"], refusal["limit"]) == (maximum + 1, maximum)
    tool("check", extra/"manifest.json", *pair(extra), "--work", str(units + 1), version=3)

    # Each extension selects v4 independently. Including earlier profiles in
    # the same module tests that the entire export list determines its version.
    axes = " ".join(f"range{i}:0 1" for i in range(6))
    deep = "add(0,"*13 + "x0" + ")"*13
    tree = "x0"
    for _ in range(5):
        tree = f"add({tree},{tree})"
    bits = (f"@spec {{range0:{-(1 << 63)} {(1 << 63)-1} proof:auto result:max(x0,27)}}\n"
            "fn high(v:i64)->i64{return max(v,27);}\n")
    for number, source in enumerate([
        f"@spec {{{axes} result:x5}}\nfn tail(a:i64,b:i64,c:i64,d:i64,e:i64,f:i64)->i64{{return f;}}\n",
        "@spec {range0:-7 7 result:shl(x0,0x3)}\nfn shifted(v:i64)->i64{return v << 3;}\n",
        f"@spec {{range0:0 7 result:{deep}}}\nfn nested(v:i64)->i64{{return v;}}\n",
        f"@spec {{range0:0 7 result:{tree}}}\nfn repeated(v:i64)->i64{{return v*32;}}\n",
    ]):
        auto.write_text(bits + source + "@spec {range0:1 2 result:x0}\nfn echo(v:i64)->i64{return v;}\n",
                        encoding="ascii")
        for target in TARGETS:
            bundle = work / f"v4-{target}-{number}"
            emit(auto, target, bundle, version=4)
            companion = verify(bundle, version=4)
            edited.write_text(json.dumps(dict(companion, version=3)), encoding="ascii")
            tool("check", edited, *pair(bundle), error="unsupported_version")
    passed = sum(totals[key] for key in ("emitted", "checked", "created", "refused"))
    return dict(ok=True, host=HOST, independentChecker=bool(checker), branches=bool(branch), passed=passed, **totals)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, default=DEFAULT)
    parser.add_argument("--require-checker", action="store_true")
    parser.add_argument("--checker", type=Path)
    parser.add_argument("--branches", type=Path, default=ROOT / "examples/scalar_branches.gy")
    options = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    compiler = options.compiler.resolve(strict=True)
    with TemporaryDirectory() as tmp:
        if options.checker:
            checker = options.checker.resolve(strict=True)
        else:
            checker = Path(tmp) / ("gyeol-verify.exe" if sys.platform == "win32" else "gyeol-verify")
            built = subprocess.run([compiler, "dev", "build", ROOT / "verify_scalar.gy", "-o", checker],
                                   cwd=tmp, capture_output=True, timeout=90, check=True)
            assert not built.stderr and json.loads(built.stdout) == {"ok": True, "certified": False, "mode": "development"}
        print(json.dumps(run(compiler, Path(tmp), checker,
                             options.branches.resolve(strict=True))))
