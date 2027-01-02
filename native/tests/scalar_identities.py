"""Check scalar identities through project certification and standalone exports.

Run from native with python3 -I -B -S tests/scalar_identities.py --compiler
build/gyeol-linux-x64 (or build/gyeol.exe). Only test-owned policies are issued.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
from certify import HOST, PLATFORMS, issue

COMPILER, VERIFIER, _, _ = PLATFORMS[HOST]
IMAGE = "sum.exe" if HOST == "windows-x64" else "sum"
BUDGET = dict(maxBytes=48, maxInstructions=16, maxLiterals=0,
              maxBranches=0, maxRodataBytes=0, branchless=True)
POLICY = dict(schema="gyeol.project", version=1, revision=1, project="zero_lit",
              profile="closed-i64-v1", targets=["windows-x64", "linux-x64"],
              nmh=dict(mode="data", suite="grammar-v1", holdoutFamilies=2), constants=[],
              functions=[dict(name="main", ranges=[[0, 10], [0, 10]], result="add(x0,x1)",
                              calls=[], proof="exhaustive", nmh="data", budget=BUDGET)])
APPROVAL = "57c46d56a8d543fbaba52f6fab5080d2f62a4bab39420678bb83240873735e52"
SOURCE = """@spec { range0:0 10 range1:0 10 proof:exhaustive nmh:data result:add(x0,x1) }
@machine_contract { target:x86_64 max_bytes:48 max_instructions:16 max_branches:0 max_literals:0 max_rodata_bytes:0 branchless:true }
fn main(a:i64,b:i64)->i64 { return a + b; }
"""


def run(work, *args, status=0):
    p = subprocess.run(args, cwd=work, capture_output=True, timeout=180)
    assert p.returncode == status and not p.stderr, (args, p.returncode, p.stdout, p.stderr)
    result = json.loads(p.stdout)
    assert result["ok"] is (status == 0), result
    return result


def project(work, compiler):
    app = work / "project"
    app.mkdir()
    policy = app / "gyeol.policy.json"
    policy.write_bytes((json.dumps(POLICY, indent=2) + "\n").encode())
    (app / "app.gy").write_bytes(SOURCE.encode())
    tools = work / "tools"
    issue(compiler, HOST, tools, policy, APPROVAL)
    cc = tools / COMPILER
    outputs = dict(build=IMAGE, object="sum.obj", header="sum.h", proof="sum.json")
    assert run(app, cc, "check", "app.gy", "--json")["certified"] is True
    for verb, dest in outputs.items():
        result = run(app, cc, verb, "app.gy", "-o", dest)
        assert result["certified"] is True and (app / dest).is_file(), result
    assert run(app, cc, "verify", "app.gy", "-o", IMAGE)["certified"] is True
    assert subprocess.check_output([app / IMAGE, "4", "9"], cwd=app, timeout=10).strip() == b"13"
    receipt = json.loads((app / (IMAGE + ".gyeol.json")).read_bytes())
    assert receipt["policy"] == POLICY and receipt["policySha256"] == APPROVAL
    rows = receipt["cases"]
    assert [r["family"] for r in rows] == [
        "original", "alpha", "result-binding", "holdout-commutation-identity", "holdout-input-aliases"]
    assert len({r["loweredSha256"] for r in rows}) == len(rows)
    for row in rows:
        replay = row["replay"]
        assert all(replay[k] for k in ("objectCompared", "symbolsCompared", "imageCompared", "referenceCompared"))
        claim, = replay["exports"]
        bounds = claim["resources"]
        assert claim["cases"] == 121 and bounds["immediateLoads"] == bounds["maxLiterals"] == 0
        assert row["staticCost"] == rows[0]["staticCost"]
    verifier = tools / VERIFIER
    assert run(app, verifier, "sum.json", "--object", "sum.obj")["objectCompared"]
    claim, = json.loads((app / "sum.json").read_bytes())["exports"]
    leaf, = rows[0]["replay"]["linked"]
    code = bytes.fromhex(claim["hex"])
    start = claim["offset"]
    assert code == (app / "sum.obj").read_bytes()[start:start + len(code)]
    assert code == (app / IMAGE).read_bytes()[leaf["start"]:leaf["end"]]
    assert claim["linkSymbol"].encode() in (app / "sum.h").read_bytes()
    (app / "wrong.gy").write_bytes(SOURCE.replace("a + b", "a - b").encode())
    bad = run(app, cc, "build", "wrong.gy", "-o", "wrong", status=1)
    assert bad["certified"] is False and bad["cause"]["reason"] == "spec_mismatch", bad
    assert bad["cause"]["actual"] != bad["cause"]["expected"]
    assert not (app / "wrong").exists() and not (app / "wrong.gyeol.json").exists()
    return verifier


def standalone(work, cc, verifier, target):
    folder = work / target
    folder.mkdir()
    # Include nested constant folding, sharing, both operand orders and the
    # existing checked zero shifts. Compare with a plain leaf in the same module.
    forms = ["v", "0+v", "v+0", "v-0", "0^v", "v^0", "0|v", "v|0",
             "1*v", "v*1", "(-1)&v", "v&(-1)", "v<<0", "v>>0", "v>>>0",
             "(v+(n-n)) ^ ((1-1)*n)", "((n-n)|v)*((n+1)-n)"]
    main = "fn main(a:i64,b:i64)->i64 { return leaf0(a,b); }\n"
    src = folder / "unit.gy"
    src.write_bytes(("".join(
        SOURCE.replace("main(", f"leaf{i}(").replace("return a + b;", f"let v=a+b; let n=13*7; return {expr};")
        for i, expr in enumerate(forms)) + main).encode())
    for verb, out in (("proof", "unit.json"), ("object", "unit.obj")):
        run(folder, cc, "dev", verb, src.name, "--target", target, "-o", out)
    replay = run(folder, verifier, "unit.json", "--object", "unit.obj")
    exports = json.loads((folder / "unit.json").read_bytes())["exports"]
    assert len(exports) == len(replay["exports"]) == len(forms)
    assert len({r["hex"] for r in exports}) == 1
    assert all(r["resources"]["immediateLoads"] == 0 for r in replay["exports"])

    # Even a known zero must be loaded if another consumer needs it.
    shared = SOURCE.replace("main(", "leaf0(").replace("a + b", "(a+0) - (0-b)")
    src.write_bytes((shared.replace("max_literals:0", "max_literals:1") + main).encode())
    run(folder, cc, "dev", "proof", src.name, "--target", target, "-o", "shared.json")
    entry, = json.loads((folder / "shared.json").read_bytes())["exports"]
    assert entry["proof"]["immediateLoads"] == 1

    # IEEE addition of opposite signed zeroes must keep the operation.
    src.write_bytes(b"""@spec { range0:-9223372036854775808 -9223372036854775808 proof:exhaustive result:f64add(x0,0) }
fn addzero(bits:i64)->i64 { return f64_bits(f64_from_bits(bits)+f64_from_bits(0)); }
fn main()->i64 { return addzero(-9223372036854775808); }
""")
    run(folder, cc, "dev", "build", src.name, "--target", target, "-o", "float" + IMAGE)
    if target == HOST:
        assert subprocess.check_output([folder / ("float" + IMAGE)], cwd=folder, timeout=10).strip() == b"0"

    # A real literal still costs one. Subtraction is directional. Keep
    # dead arithmetic from satisfying nmh:data even behind an identity.
    for body, ref, limit, error in [
        ("(a+b)+1", "add(add(x0,x1),1)", 0, "max_literals"),
        ("0-(a+b)", "sub(0,add(x0,x1))", 0, "max_literals"),
        ("0-(a+b)", "add(x0,x1)", 1, "spec_mismatch"),
        ("(a*0)+0", "0", 1, "no-data")]:
        unit = SOURCE.replace("main(", "leaf0(").replace("a + b", body).replace("add(x0,x1)", ref)
        src.write_bytes((unit.replace("max_literals:0", f"max_literals:{limit}") + main).encode())
        bad = run(folder, cc, "dev", "build", src.name, "--target", target, "-o", IMAGE, status=1)
        assert not (folder / IMAGE).exists() and not (folder / (IMAGE + ".gyeol.json")).exists()
        if error == "no-data":
            assert bad["code"] == "S350", bad
        else:
            failure = bad["contractFailure"]
            assert bad["code"] == "S324" and failure["reason"] == error, bad
            if error == "max_literals":
                assert (failure["actual"], failure["limit"]) == (1, 0)
                span = bad["span"]
                assert src.read_bytes()[span["start"]:span["end"]] == b"max_literals"
            else:
                assert failure["actual"] == -failure["expected"] != 0, bad
    return len(forms)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions are required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True, type=Path)
    compiler = parser.parse_args().compiler.resolve(strict=True)
    with TemporaryDirectory(prefix="gyeol-identities-") as tmp:
        work = Path(tmp)
        verifier = project(work, compiler)
        counts = {target: standalone(work, compiler, verifier, target) for target in PLATFORMS}
        print(json.dumps(dict(ok=True, host=HOST, forms=counts)))
