"""Check constant scalar shifts against Python, final bytes and proof replay."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spec_auto import HIGH, LOW, TARGETS, Suite, unary
from variants import cc, host, invoke

MASK = (1 << 64) - 1


def signed(n):
    return ((n - LOW) & MASK) + LOW


def module(rows, lo=LOW, hi=HIGH, proof="auto"):
    code = []
    calls = []
    for name, ref, body, _ in rows:
        code.append(f"@spec {{range0:{lo} {hi} proof:{proof} result:{ref}}}\n"
                    f"fn {name}(x:i64)->i64 {{{body}}}\n")
        calls.append(f"{name}(n)")
    ret = calls.pop()
    return ("".join(code) + "fn main(n:i64)->i64 {" +
            "".join(f"print({call});" for call in calls) + f"return {ret};}}\n")


def single(count):
    return [
        ("leftBits", f"shl(x0,{count})", f"return x << {count};", lambda x: signed(x << count)),
        ("signBits", f"sar(x0,{count})", f"return x >> {count};", lambda x: x >> count),
        ("clearBits", f"shr(x0,{count})", f"return x >>> {count};", lambda x: signed((x & MASK) >> count)),
    ]


def run(suite, files, rows, values):
    for x in values:
        out = invoke([files["build"], str(x)], suite.work)
        assert list(map(int, out.stdout.splitlines())) == [fn(x) for *_, fn in rows], (x, out)
        suite.counts["evaluated"] += len(rows)


def full_width(suite, target):
    rows = single(63) + [
        ("rotate", "bor(shl(x0,13),shr(x0,51))", "return (x >>> 51) | (x << 13);",
         lambda x: signed((x << 13) | ((x & MASK) >> 51))),
        ("selectSign", "sar(x0,0x3f)", "if x < 0 {return x >> 63;} return x >>> 0x3f;",
         lambda x: x >> 63),
        ("discard", "shl(x0,1)", "return x * 2;", lambda x: signed(x << 1)),
        ("identity", "shr(x0,0)", "return x << 0;", lambda x: x),
        ("signFlip", "bxor(shl(1,63),x0)", "return (1 << 63) ^ x;", lambda x: LOW ^ x),
        ("shiftLoop", "shl(x0,12)", "return step(step(x));", lambda x: signed(x << 12)),
    ]
    helper = "fn step(x:i64)->i64 {var y=x; for i in 0..3 {y=y<<2;} return y;}\n"
    files = suite.compile(helper + module(rows), target)
    report = suite.replay(files, manifest=True, version=4)
    doc = json.loads(files["proof"].read_bytes())
    view = suite.cmd([cc, "inspect", files["source"], "--symbols", "--json", "--target", target])
    symbols = {f["name"]: f["machine"]["leaf"] for f in view["functions"] if "leaf" in f.get("machine", {})}
    assert len(report["exports"]) == len(doc["exports"]) == len(rows)
    for row, check in zip(doc["exports"], report["exports"]):
        assert check["arithmetic"] == row["arithmetic"] == "bitvector"
        assert check["cases"] == row["spec"]["cases"] == 0
        code = bytes.fromhex(row["hex"])
        pos = row["offset"]
        leaf = symbols[row["symbol"]]
        assert code == files["object"].read_bytes()[pos:pos+len(code)]
        assert code == files["build"].read_bytes()[leaf["start"]:leaf["end"]]
        assert row["linkSymbol"].encode() in files["header"].read_bytes()
        suite.counts["leafCompared"] += 1
    if target == host:
        run(suite, files, rows, [LOW, LOW+1, -123, -1, 0, 1, HIGH])
        altered_bytes(suite, doc)

    err = suite.compile(unary("sar(x0,63)", "return x >>> 63;"), target, reason="spec_mismatch")["failure"]
    assert err["inputs"][0] < 0 and (err["expected"], err["actual"]) == (-1, 1)
    assert err["instruction"] == "shr r64"
    err = suite.compile(unary("shl(add(x0,1),1)", "return (x+1)<<1;"),
                        target, reason="spec_domain")["failure"]
    assert err["inputs"] == [HIGH]


def altered_bytes(suite, doc):
    # Replay the proof alone so the decoder, rather than the object comparison,
    # must catch malformed instructions and changed semantics.
    path = suite.work / "mutated.json"
    for byte, mask, reason in [
            (3, 0x40, "invalid_leaf"),   # noncanonical count
            (0, 0x04, "invalid_leaf"),   # REX.R in an opcode extension
            (2, 0x07, "invalid_leaf"),   # uninitialized RAX
            (3, 0x01, "spec_mismatch"),  # legal but different count
            (2, 0x10, "spec_mismatch")]: # SAR becomes SHR
        altered = deepcopy(doc)
        row = next(r for r in altered["exports"] if r["symbol"] == "signBits")
        code = bytearray.fromhex(row["hex"])
        at = code.index(bytes.fromhex("48c1ff3f"))
        code[at+byte] ^= mask
        row["hex"] = code.hex()
        path.write_text(json.dumps(altered), encoding="ascii")
        error = suite.cmd([suite.checker, path.name], 1)
        assert error["reason"] == reason, error
        suite.counts["replayRefused"] += 1


def high_registers(suite, target):
    # Arguments 4 and 5 require REX.B. Exercise both read-modify-write
    # positions while all six parameters are present in the ABI.
    src = (f"@spec {{range0:0 1 range1:0 1 range2:0 1 range3:0 1 range4:{LOW} {HIGH} "
           f"range5:{LOW} {HIGH} proof:auto result:bxor(shl(x4,47),shr(x5,56))}}\n"
           "fn upperBits(a:i64,b:i64,c:i64,d:i64,e:i64,f:i64)->i64 {"
           "return (e << 47) ^ (f >>> 56); }\n"
           "fn main(a:i64,b:i64)->i64 {return upperBits(0,0,0,0,a,b);}")
    files = suite.compile(src, target)
    suite.replay(files, manifest=True, version=4)
    if target == host:
        for x, y in ((-3, LOW), (0, -1), (HIGH, HIGH)):
            actual = invoke([files["build"], str(x), str(y)], suite.work)
            assert int(actual.stdout) == signed((x << 47) ^ ((y & MASK) >> 56))
            suite.counts["evaluated"] += 1


def small_boxes(suite):
    for count in range(64):
        rows = single(count)
        files = suite.compile(module(rows, -3, 2, "exhaustive"), host, ("proof", "object", "build"))
        report = suite.replay(files)
        assert len(report["exports"]) == 3 and all(r["cases"] == 6 for r in report["exports"])
        run(suite, files, rows, range(-3, 3))


def syntax(suite):
    path = suite.work / "invalid.gy"
    out = suite.work / "invalid.json"
    for ref, body, code in [
            ("shl(x0,0)", "return x;", "S357"),
            ("x0", "return step(x);", "S350")]:
        src = "fn step(x:i64)->i64 {return x << 0;}\n" + unary(ref, body)
        path.write_text(src.replace("proof:auto", "proof:poly"), encoding="ascii")
        err = suite.cmd([cc, "dev", "proof", path, "-o", out], 1)
        assert err["code"] == code and "poly" in err["hint"] and not out.exists(), err
        suite.counts["rejectedPoly"] += 1
    for term in ("-0", "-1", "64", "0x40", "x0", "add(1,1)"):
        body = {"x0": "x", "add(1,1)": "1+1"}.get(term, term)
        for text, code in [(unary(f"shl(x0,{term})", "return x;"), "S357"),
                           (unary("x0", f"return x << {body};"), "S350")]:
            path.write_text(text, encoding="ascii")
            err = suite.cmd([cc, "dev", "proof", path, "-o", out], 1)
            assert err["code"] == code and "0 to 63" in err["hint"] and not out.exists(), err
            suite.counts["rejectedCounts"] += 1


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    with TemporaryDirectory() as folder:
        suite = Suite(Path(folder))
        for target in TARGETS:
            full_width(suite, target)
            high_registers(suite, target)
        small_boxes(suite)
        syntax(suite)
        print(json.dumps(dict(passed=sum(suite.counts.values()), **suite.counts)))
