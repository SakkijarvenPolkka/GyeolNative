"""Bind wide, mixed, piecewise and spilling leaves to a single hosted image."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scalar_mixed import generate as mixed
from scalar_spill import generate as spill
from scalar_symbolic import signature
from spec_auto import HIGH, LOW, Suite, TARGETS
from variants import cc, invoke


def program():
    # The only varying argument is beyond the first machine word of axes.
    last = (HIGH - LOW).bit_length()
    partition = signature("last", [(0, 0)] * last + [(LOW, HIGH)],
                          f"max(v{last},0)", f"max(x{last},0)", "pieces")
    args = ",".join(["0"] * last + ["1"])
    # Require independent physical observations on the partition itself.
    bounds = "@machine_contract { target:x86_64 max_bytes:256 branchless:true max_rodata_bytes:0 }\n"
    decls = [partition.replace("fn last(", bounds + "fn last(")]
    calls = [f"print(last({args}));"]
    for source, call, *_ in (mixed("r" + "ifr" * 6), spill(14, "f32")):
        decls.append(source)
        calls.append(call)
    return "".join(decls) + "fn main()->unit {" + "".join(calls) + "}\n"


def exercise(suite, target):
    files = suite.compile(program(), target, ("build", "proof", "object"))
    fresh = suite.work / ("rebuilt-" + target)
    suite.cmd([cc, "dev", "build", files["source"], "--target", target, "-o", fresh])
    view = suite.cmd([cc, "inspect", "--symbols", files["source"], "--target", target])
    symbols = suite.work / "map.json"
    symbols.write_text(json.dumps(view), "ascii")
    args = [suite.checker, files["proof"].name, "--object", files["object"].name,
            "--image", files["build"].name, "--reference", fresh.name, "--symbols", symbols.name]
    receipt = invoke(args, suite.work).stdout
    result = json.loads(receipt)
    assert result["ok"]
    assert result["scope"] == "scalar-image" and result["imageCompared"]
    rows = json.loads(files["proof"].read_bytes())["exports"]
    assert result["exports"] == suite.replay(files)["exports"]
    first = next(row["spec"] for row in rows if row["symbol"] == "last")
    assert first["pieces"] == 2 and first["cases"] == 4
    resources = next(row["resources"] for row in result["exports"] if row["symbol"] == "last")
    assert resources["branchless"] and resources["rodataBytes"] == 0
    frames = sum(row["proof"]["stackBytes"] > 0 for row in rows)
    assert frames and len(result["linked"]) == len(rows)
    relocations = 3 * (len(rows) + frames) if target == "windows-x64" else 0
    assert result["relocations"]["count"] == relocations
    certificate = suite.work / "receipt.json"
    # Preserve canonical byte ordering and whitespace for exact replay.
    certificate.write_bytes(receipt)
    assert suite.cmd([*args, "--certificate", certificate.name]) == result
    suite.counts["linked"] += len(rows)
    for function in view["functions"]:
        if not function["machine"]["leaf"]:
            continue
        # Alter the last parameter, which lies beyond the first register bank.
        last = function["parameters"][-1]
        original = last["type"]
        last["type"] = "f64" if original != "f64" else "i64"
        symbols.write_text(json.dumps(view), "ascii")
        last["type"] = original
        assert suite.cmd(args, 1)["reason"] == "image_mismatch"
        suite.counts["typeRefused"] += 1


if __name__ == "__main__":
    with TemporaryDirectory() as work:
        suite = Suite(Path(work))
        for target in TARGETS:
            exercise(suite, target)
        print(json.dumps(dict(passed=sum(suite.counts.values()), **suite.counts)))
