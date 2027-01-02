"""Exercise four-input scalar contracts through the public compiler and checker."""
import argparse
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
HOST = "windows-x64" if sys.platform == "win32" else "linux-x64"
TARGETS = ("linux-x64", "windows-x64")
DEFAULT = ROOT / "build" / ("gyeol.exe" if HOST == "windows-x64" else "gyeol-linux-x64")
TOOL = [sys.executable, "-I", "-B", "-S", ROOT / "bootstrap/scalar_proof.py"]
DELAY = (ROOT / "examples/pop_delay.gy").read_text("ascii")
BIN = "range0: 0 1 range1: 0 1 range2: 0 1 range3: 0 1"
SUM = "add(add(x0,x1),add(x2,x3))"
BOX = BIN.replace("0 1", "0 15")
ARGS = "a:i64, b:i64, c:i64, d:i64"
STATIC = "@machine_contract { target: x86_64 max_bytes: 64 }\n"
LO, HI = -(1 << 63), (1 << 63)-1


def unit(ranges=BIN, ref=SUM, body="return a + b + c + d;", name="add4"):
    return f"@spec {{ {ranges} result: {ref} }}\nfn {name}({ARGS})->i64 {{\n    {body}\n}}\n"


def run(compiler, checker, work, trace):
    totals = dict(accepted=0, rejected=0, checkerRefusals=0, manifestRefusals=0,
                  gridPoints=0, cliRuns=0)
    serial = 0

    def fresh(suffix):
        nonlocal serial
        serial += 1
        return work / (str(serial) + suffix)

    def launch(argv, status=0):
        p = subprocess.run(argv, cwd=work, input=b"", capture_output=True, timeout=90)
        totals["cliRuns"] += 1
        assert p.returncode == status and not p.stderr, (argv, status, p)
        return p.stdout

    def reply(argv, status=0):
        doc = json.loads(launch(argv, status))
        assert doc["ok"] is (status == 0), (argv, doc)
        return doc

    def invoke(text, target, full=False, code=None, **wanted):
        source = fresh(".gir" if text.startswith("gir1\n") else ".gy")
        raw = text.encode("utf8")
        source.write_bytes(raw)
        modes = ["check", "export", "proof", "object"]
        if full or code:
            modes += ["header", "build"]
        files = {}
        for mode in modes:
            if mode in ("check", "export"):
                args = ["check"] + (["--export"] if mode == "export" else []) + [source, "--json"]
            else:
                out = fresh(".exe" if mode == "build" and target == "windows-x64" else "." + mode)
                args = [mode, source, "-o", out]
            doc = reply([compiler, 'dev', *args, "--target", target], int(code is not None))
            if code:
                assert doc["code"] == code, (mode, text, doc)
                why = doc.get("contractFailure", {})
                for key, value in wanted.items():
                    if key == "token":
                        span = doc["span"]
                        assert raw[span["start"]:span["end"]] == value.encode(), doc
                    elif key == "advice":
                        assert value in doc["message"] + doc.get("hint", ""), doc
                    else:
                        assert why[key] == value, doc
                if mode not in ("check", "export"):
                    assert not out.exists(), (mode, doc)
            else:
                assert doc == {"ok": True, "certified": False, "mode": "development"}, doc
                if mode not in ("check", "export"):
                    files[mode] = out
        assert source.read_bytes() == raw
        if code:
            totals["rejected"] += 1
            return
        files["source"] = source
        return files

    def check(files, manifest=None, failure=None, status=1):
        argv = [checker, files["proof"].name, "--object", files["object"].name]
        if manifest:
            argv.extend(["--manifest", manifest.name])
        report = reply(argv, status if failure else 0)
        if failure:
            assert report["reason"] == failure, report
            totals["checkerRefusals"] += 1
        else:
            assert report["scope"] == "scalar-arithmetic"
            assert report["objectCompared"] and report["manifestCompared"] is bool(manifest)
            for kind in ("proof", "object"):
                assert report[kind+"Sha256"] == sha256(files[kind].read_bytes()).hexdigest()
        return report

    def pair(files):
        return ["--proof", files["proof"], "--object", files["object"], "--checker", checker]

    def leaf_bytes(files, row, target):
        abi = "s" if target == "linux-x64" else "w"
        if len(row["inputRanges"]) == 4:
            assert row["linkSymbol"].startswith("gyeol_v1_" + abi + "iiiii_")
        leaf = bytes.fromhex(row["hex"])
        pos = row["offset"]
        assert 0 < len(leaf) == row["proof"]["bytes"]
        assert files["object"].read_bytes()[pos:pos+len(leaf)] == leaf
        if "build" in files:
            assert leaf in files["build"].read_bytes()
            assert row["linkSymbol"].encode() in files["header"].read_bytes()
        return leaf

    def accept(text, cases, target=HOST, full=False, bundle=False):
        files = invoke(text, target, full=full)
        doc = json.loads(files["proof"].read_bytes())
        assert "version" not in doc and "schema" not in doc
        rows = doc["exports"]
        assert [row["spec"]["cases"] for row in rows] == cases
        version = 1
        for row in rows:
            ranges = row["inputRanges"]
            if len(ranges) == 4:
                assert [r["argument"] for r in ranges] == [0, 1, 2, 3]
                if row["arithmetic"] == "polynomial":
                    version = 3
                    assert row["spec"]["grid"] == [2, 2, 2, 2]
                else:
                    version = max(2, version)
                    assert row["arithmetic"] == "exhaustive" and "grid" not in row["spec"]
                    size = 1
                    for axis in ranges:
                        size *= axis["max"] - axis["min"] + 1
                    assert size == row["spec"]["cases"] and 1 <= size
            leaf_bytes(files, row, target)
        expected = check(files)["exports"]
        assert [e["cases"] for e in expected] == cases
        if bundle:
            folder = fresh(".bundle")
            status = reply([*TOOL, "emit", "--dev", files["source"], "--target", target,
                            "--compiler", compiler, "-o", folder])
            assert status["version"] == version and status["independentReplay"] is False
            assert (folder/"proof.json").read_bytes() == files["proof"].read_bytes()
            assert (folder/"object.bin").read_bytes() == files["object"].read_bytes()
            manifest = fresh(".json")
            created = reply([*TOOL, "create", *pair(files), "-o", manifest])
            verified = reply([*TOOL, "check", manifest, *pair(files)])
            assert created == verified and created["independentReplay"] is True
            assert manifest.read_bytes() == (folder/"manifest.json").read_bytes()
            assert check(files, manifest)["exports"] == expected
            data = json.loads(manifest.read_bytes())
            assert data["version"] == version
            data["version"] = 1 if version == 2 else 2
            bad = fresh(".json")
            bad.write_text(json.dumps(data), encoding="ascii")
            check(files, bad, "unsupported_version", 2)
            err = reply([*TOOL, "check", bad, *pair(files)], 1)
            assert err["reason"] == "unsupported_version", err
            totals["manifestRefusals"] += 1
        totals["accepted"] += 1
        return files, doc

    def reject(text, code, **expected):
        if "fn main(" not in text:
            text += "fn main()->i64 { return 0; }\n"
        for target in TARGETS:
            invoke("// 결 🌱\r\n" + text.replace("\n", "\r\n"), target, code=code, **expected)

    def static(text, target, axes, leaf, cases=None, limit=64, arithmetic="exhaustive"):
        files = invoke(text, target, full=True)
        row, = json.loads(files["proof"].read_bytes())["exports"]
        assert row["proof"]["maxBytes"] == limit and len(leaf) <= limit
        assert leaf_bytes(files, row, target) == leaf
        assert [r["argument"] for r in row["inputRanges"]] == axes
        if cases is None:
            assert row["arithmetic"] == "unverified" and "spec" not in row
        else:
            assert row["arithmetic"] == arithmetic and row["spec"]["cases"] == cases
        # The standalone checker must refuse the module, even though the
        # same scalar bytes passed a separate standalone arithmetic replay.
        check(files, failure="unsupported_profile", status=2)
        folder = fresh(".unsupported")
        status = reply([*TOOL, "emit", "--dev", files["source"], "--target", target,
                        "--compiler", compiler, "-o", folder], 1)
        assert status["reason"] == "unsupported_profile" and not folder.exists()
        totals["manifestRefusals"] += 1
        totals["accepted"] += 1
        return files

    combined = DELAY.replace("fn popDelayMs", STATIC + "fn popDelayMs")
    add4 = unit().split("\n", 1)[1]
    main = "fn main()->i64 { return add4(1,2,3,4); }\n"
    paired = unit().replace("fn add4", STATIC + "fn add4")
    translator = fresh(".exe" if HOST == "windows-x64" else ".bin")
    reply([compiler, "dev", "build", ROOT / "examples/frontend.gy", "-o", translator])
    upper = fresh(".txt")
    upper.write_text("""fn digits(a: 0..6, b: 0..6, c: 0..6, d: 0..6) @spec a+b*10+c*100+d*1000 {
    return a+b*10+c*100+d*1000;
}
fn main(a,b,c,d) { return digits(a,b,c,d); }
""", encoding="ascii")
    gir = fresh(".gir")
    launch([translator, upper.name, gir.name])
    translated = gir.read_text(encoding="ascii")
    assert "range3:" in translated and "x3" in translated
    for target in TARGETS:
        grid, report = accept(DELAY, [2401], target, full=True, bundle=True)
        row, = report["exports"]
        assert [(r["min"], r["max"]) for r in row["inputRanges"]] == [(0, 6)]*4
        assert b"gyeol_a3" in grid["header"].read_bytes()
        grid_code = bytes.fromhex(row["hex"])
        axes = [0, 1, 2, 3]
        both = static(combined, target, axes, grid_code, cases=2401)
        exact = combined.replace("max_bytes: 64", "max_bytes: " + str(len(grid_code)))
        static(exact, target, axes, grid_code, cases=2401, limit=len(grid_code))
        short = combined.replace("max_bytes: 64", "max_bytes: " + str(len(grid_code)-1))
        invoke(short, target, code="S324", reason="max_bytes", actual=len(grid_code),
               limit=len(grid_code)-1, token="max_bytes")
        _, add = accept(unit(), [16], target)
        add_code = bytes.fromhex(add["exports"][0]["hex"])
        poly4 = unit(BOX + " proof:poly")
        accept(poly4, [16], target, bundle=True)
        static(poly4.replace("fn add4", STATIC + "fn add4") + main, target,
               axes, add_code, cases=16, arithmetic="polynomial")
        machine = static(STATIC + add4 + main, target, [], add_code)
        short = STATIC.replace("max_bytes: 64", "max_bytes: " + str(len(add_code)-1))
        invoke(short + add4 + main, target, code="S324", reason="max_bytes",
               actual=len(add_code), limit=len(add_code)-1, token="max_bytes")
        last = STATIC.replace("64 }", "64 range3:0 4 }")
        static(last + add4 + main, target, [3], add_code)
        ranged = STATIC.replace("64 }", "64 range0:0 1 range1:0 2 range2:0 3 range3:0 4 }")
        static(ranged + add4 + main, target, axes, add_code)
        static(paired + main.replace("1,2,3,4", "1,0,0,1"), target, axes, add_code, cases=16)
        digits, _ = accept(translated, [2401], target, full=True)
        signed = unit("range0:0 0 range1:0 1 range2:-3 -3 range3:-4294967300 -4294967296",
                      "sub(x3,x2)", "return d-c;", "wide")
        signed += f"fn main({ARGS})->i64 {{ return wide(a,b,c,d); }}\n"
        wide, _ = accept(signed, [10], target, full=True)
        if target == HOST:
            assert int(launch([machine["build"]])) == 10
            assert int(launch([wide["build"], "0", "1", "-3", "-4294967298"])) == -4294967295
            for args in [(1, 2, 3, 4), (6, 4, 2, 0), (0, 0, 0, 6)]:
                assert int(launch([digits["build"], *map(str, args)])) == sum(
                    v * 10**k for k, v in enumerate(args))
            view = reply([compiler, "query", grid["source"], "--function", "popDelayMs"])["symbol"]
            assert [item["name"] for item in view["parameters"]] == ["x", "y", "ox", "oy"]
            assert view["machine"]["proof"]["casesPerPath"] == 2401
            for args in [(0, 0, 0, 0), (0, 0, 6, 6), (2, 3, 0, 6), (6, 1, 1, 4)]:
                x, y, ox, oy = args
                assert int(launch([grid["build"], *map(str, args)])) == (abs(x-ox)+abs(y-oy))*40
                assert int(launch([both["build"], *map(str, args)])) == (abs(x-ox)+abs(y-oy))*40
        # A false formula must be rejected even when the exported object is unchanged.
        row["spec"]["result"] = row["spec"]["result"].replace(",40)", ",41)")
        changed = dict(grid, proof=fresh(".json"))
        changed["proof"].write_text(json.dumps(report), encoding="ascii")
        bad = check(changed, failure="spec_mismatch")
        assert (bad["inputs"], bad["expected"], bad["actual"]) == ([1, 0, 0, 0], 41, 40)
        dest = fresh(".json")
        bad = reply([*TOOL, "create", *pair(changed), "-o", dest], 1)
        assert bad["reason"] == "spec_mismatch" and not dest.exists()
        totals["manifestRefusals"] += 1

    # Independent runtime oracle, traversing x0 fastest, as in scalar proof replay.
    sweep = DELAY.split("fn main")[0] + """
fn main()->unit {
    for oy in 0..7 { for ox in 0..7 { for y in 0..7 { for x in 0..7 {
        print(popDelayMs(x,y,ox,oy));
    }}}}
}
"""
    files, _ = accept(sweep, [2401], full=True)
    actual = list(map(int, launch([files["build"]]).split()))
    assert len(actual) == 2401
    for i, (oy, ox, y, x) in enumerate(product(range(7), repeat=4)):
        result = 40*(abs(x-ox)+abs(y-oy))
        assert actual[i] == result, (x, y, ox, oy, result, actual[i])
        if trace:
            trace.write(json.dumps([x, y, ox, oy, result, actual[i]]) + "\n")
        totals["gridPoints"] += 1

    # The original game formula uses the maximum of two signed differences.
    game = "const POP_STAGGER_MS = 40;\n" + DELAY.replace(
        "sub(max(x0,x2),min(x0,x2)),sub(max(x1,x3),min(x1,x3))",
        "max(sub(x0,x2),sub(x2,x0)),max(sub(x1,x3),sub(x3,x1))"
    ).replace("* 40;", "* POP_STAGGER_MS;")
    assert "max(sub(x0,x2)" in game and "* POP_STAGGER_MS;" in game
    for target in TARGETS:
        accept(game, [2401], target, full=True)
        accept(unit(ref="x3", body="return d;"), [16], target)
        # Use all four inputs in each term, with different pairings.
        accept(unit(ref="add(add(mul(add(x0,x1),add(x2,x3)),mul(add(x0,x2),add(x1,x3))),"
                        "mul(add(x0,x3),add(x1,x2)))",
                    body="return (a+b)*(c+d)+(a+c)*(b+d)+(a+d)*(b+c);"), [16], target)
        # Exercise input slot 3 after a wide literal, then a legacy polynomial.
        old = "@spec {range0:0 1 result:add(x0,70000)}\nfn large(x:i64)->i64{return x+70000;}\n"
        poly = "@spec {range0:-32 32 range1:0 3 range2:0 5 proof:poly result:x2}\n" \
               "fn third(x:i64,y:i64,z:i64)->i64{return z;}\n"
        accept(old + poly, [2, 2], target, bundle=True)
        accept(old + unit(ref="x3", body="return d;") + poly, [2, 16, 2], target, bundle=True)
        accept(unit("range3:-2 2 range1:5 6 range0:1 1 range2:1 3",
                    "min(x0,x3)", "if a < d { return a; } return d;"), [30], target)
        accept(unit(f"range0:{LO} {LO} range1:0 0 range2:-1 -1 range3:{HI} {HI}",
                    "add(x0,x3)", "return a+d;"), [1], target)
        accept(unit("range0:0 2 range1:0 4 range2:0 16 range3:0 256", "7", "return 7;"),
               [65535], target)
        files, doc = accept(unit(BOX), [65536], target)
        row, = doc["exports"]
        row["spec"]["result"] = "min(" + SUM + ",59)"
        altered = dict(files, proof=fresh(".json"))
        altered["proof"].write_text(json.dumps(doc), encoding="ascii")
        last = check(altered, failure="spec_mismatch")
        assert (last["inputs"], last["expected"], last["actual"]) == ([15]*4, 59, 60)
        row["spec"]["result"] = "add(" + SUM + ",div(0,sub(1,x3)))"
        altered["proof"].write_text(json.dumps(doc), encoding="ascii")
        undefined = check(altered, failure="spec_domain")
        assert undefined["inputs"] == [0, 0, 0, 1] and undefined["operation"] == "div"
        row["spec"]["result"] = SUM
        row["spec"]["cases"] = 4096
        altered["proof"].write_text(json.dumps(doc), encoding="ascii")
        assert check(altered, failure="evidence_mismatch")["expected"] == 65536
        row["spec"]["cases"] = 65536
        row["inputRanges"][3]["argument"] = 2
        altered["proof"].write_text(json.dumps(doc), encoding="ascii")
        assert check(altered, failure="invalid_range")["argument"] == 3
        row["inputRanges"][3]["argument"] = 3
        row["arithmetic"] = "polynomial"
        row["spec"]["grid"] = [16]*4
        altered["proof"].write_text(json.dumps(doc), encoding="ascii")
        check(altered, failure="evidence_mismatch")
        del row["spec"]["grid"]
        row["arithmetic"] = "exhaustive"
        for axis in row["inputRanges"]:
            axis.update(min=LO, max=HI)
        altered["proof"].write_text(json.dumps(doc), encoding="ascii")
        refused = check(altered, failure="spec_budget", status=2)
        caps = json.loads(launch([checker, "capabilities", "--json"]))
        # Six live additions (three in each graph), plus two per tuple.
        assert refused["actual"] == 2**256
        assert refused["limit"] == caps["workUnits"] * caps["workUnitSize"] // 8

    reject(DELAY.replace("* 40;", "* 41;"), "S324", reason="spec_mismatch",
           inputs=[1, 0, 0, 0], expected=40, actual=41, token="*")
    reject(unit(body="return a+b+c;"), "S324", reason="spec_mismatch",
           inputs=[0, 0, 0, 1], expected=1, actual=0)
    reject(unit(BOX, "min(" + SUM + ",59)"), "S324", reason="spec_mismatch",
           inputs=[15]*4, expected=59, actual=60)
    reject(unit(ref="div(0,sub(1,x3))", body="return 0;"), "S324",
           reason="spec_domain", inputs=[0, 0, 0, 1])
    reject(unit(BIN.replace("range3: 0 1", f"range3: {HI-1} {HI}"), "add(x3,1)", "return d+1;"),
           "S324", reason="spec_domain", inputs=[0, 0, 0, HI])
    reject(unit("range0:0 0 range1:0 0 range2:0 0 range3:0 65536 work:2 proof:exhaustive", "0", "return 0;"),
           "S324", reason="spec_budget", actual=65537, limit=65536)
    reject(unit(" ".join(f"range{i}:{LO} {HI}" for i in range(4)) +
                " work:2 proof:exhaustive", "0", "return 0;"),
           "S324", reason="spec_budget", actual=HI, limit=65536)
    reject(unit(BIN.split(" range3")[0], "add(add(x0,x1),x2)"), "S353", token="d", advice="range3")
    reject(unit(BIN + " range3: 0 1"), "S353", token="range3")
    reject(unit(BIN.replace("range3: 0 1", "range3: 1 0")), "S353", token="range3")
    reject(unit(BOX + " proof:poly", body="return a+b+c;"), "S324",
           reason="spec_mismatch", inputs=[0, 0, 0, 1], expected=1, actual=0)
    reject(paired.replace("c + d;", "c;"), "S324", reason="spec_mismatch",
           inputs=[0, 0, 0, 1], expected=1, actual=0)
    reject(combined.replace("* 40;", "* 41;"), "S324", reason="spec_mismatch",
           inputs=[1, 0, 0, 0], expected=40, actual=41)
    reject(paired.replace(BIN, "range0:0 0 range1:0 0 range2:0 0 range3:0 65536 work:8 proof:exhaustive"),
           "S324", reason="spec_budget", actual=65537, limit=65536)
    reject(paired.replace("return a + b + c + d;", "if a<d {return a;} return d;"),
           "S350", token="if")
    reject(unit(ref="x4"), "S357", token="x4")
    reject(unit(ref="x3").replace(", d:i64", "").replace(" range3: 0 1", ""),
           "S357", token="x3", advice="rangeN")
    reject(unit() + unit(ref="x3", body="return c;", name="last"), "S324",
           reason="spec_mismatch", inputs=[0, 0, 1, 0], expected=0, actual=1)
    return dict(ok=True, passed=sum(totals[k] for k in
                ("accepted", "rejected", "checkerRefusals", "manifestRefusals")), **totals)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, default=DEFAULT)
    parser.add_argument("--checker", type=Path)
    parser.add_argument("--trace", type=Path, help="New JSONL file with x,y,ox,oy,expected,actual rows")
    options = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    cc = options.compiler.resolve(strict=True)
    with TemporaryDirectory() as folder:
        root = Path(folder)
        if options.checker:
            checker = options.checker.resolve(strict=True)
        else:
            checker = root / ("checker.exe" if HOST == "windows-x64" else "checker")
            p = subprocess.run([cc, "dev", "build", ROOT / "verify_scalar.gy", "-o", checker],
                               cwd=root, capture_output=True, check=True, timeout=90)
            assert not p.stderr and json.loads(p.stdout) == {"ok": True, "certified": False, "mode": "development"}
        if options.trace:
            with options.trace.open("x", encoding="ascii", newline="\n") as stream:
                report = run(cc, checker, root, stream)
        else:
            report = run(cc, checker, root, None)
        print(json.dumps(report))
