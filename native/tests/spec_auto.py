"""Exercise automatic scalar proof selection, coverage and fail-closed replay."""
from collections import Counter
from copy import deepcopy
from itertools import product
import json
from pathlib import Path
from random import Random
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix

TARGETS = ("linux-x64", "windows-x64")
LOW, HIGH = -(1 << 63), (1 << 63)-1
DEMO = (root / "examples/spec_auto.gy").read_text("ascii")
GAP = DEMO[:DEMO.index("// Each argument")]
TOOL = [sys.executable, "-I", "-B", "-S", root / "bootstrap/scalar_proof.py"]
MODES = ("check", "export", "proof", "object", "header", "build")


def unary(ref, body, low=LOW, high=HIGH):
    return (f"@spec {{ range0:{low} {high} proof:auto result:{ref} }}\n"
            f"fn evaluate(x:i64)->i64 {{ {body} }}\n"
            "fn main()->i64 {return evaluate(0);}\n")


class Suite:
    def __init__(self, work):
        self.work = work
        self.counts = Counter()
        self.checker = work / ("verify" + suffix)
        self.cmd([cc, "dev", "build", root / "verify_scalar.gy", "-o", self.checker])

    def cmd(self, command, status=0):
        p = invoke(command, self.work, status, timeout=90)
        data = json.loads(p.stdout)
        assert data["ok"] is (status == 0), (command, data)
        return data

    def compile(self, text, target, modes=MODES, reason=None):
        unit = self.work / "source.gy"
        unit.write_text(text, encoding="ascii")
        files = {"source": unit}
        for mode in modes:
            out = self.work / (str(sum(self.counts.values())) + "." + mode +
                               (".exe" if mode == "build" and target == "windows-x64" else ""))
            if mode in ("check", "export"):
                args = ["check", unit, "--json"] + (["--export"] if mode == "export" else [])
            else:
                args = [mode, unit, "-o", out]
            result = self.cmd([cc, 'dev', *args, "--target", target], int(reason is not None))
            if reason:
                assert result["code"] == "S324" and not out.exists(), (mode, result)
                failure = result["contractFailure"]
                assert failure["reason"] == reason, (text, failure)
                if "failure" in files:
                    # Object offsets can differ across executable, ELF and COFF layouts.
                    for key in ("inputs", "actual", "expected", "limit"):
                        assert failure.get(key) == files["failure"].get(key), (mode, failure, files)
                files["failure"] = failure
                self.counts["refused"] += 1
            else:
                if mode not in ("check", "export"):
                    assert out.is_file()
                    files[mode] = out
                self.counts["accepted"] += 1
        return files

    def replay(self, files, manifest=False, altered=None, reason=None, version=3):
        path = files["proof"]
        if altered:
            path = self.work / "altered.json"
            path.write_text(json.dumps(altered), encoding="ascii")
        args = [self.checker, path.name, "--object", files["object"].name]
        if manifest:
            dest = self.work / (path.name + ".manifest")
            self.cmd([*TOOL, "create", "--proof", path, "--object", files["object"],
                      "--checker", self.checker, "-o", dest])
            assert json.loads(dest.read_bytes())["version"] == version
            args.extend(["--manifest", dest.name])
        report = self.cmd(args, int(reason is not None))
        if reason:
            assert report["reason"] == reason, report
            self.counts["replayRefused"] += 1
        else:
            assert report["objectCompared"] and report["manifestCompared"] is manifest
            self.counts["replayed"] += 1
        return report

    def demo(self, target):
        files = self.compile(DEMO, target)
        doc = json.loads(files["proof"].read_bytes())
        report = self.replay(files, manifest=True)
        view = self.cmd([cc, "inspect", files["source"], "--symbols", "--json", "--target", target])
        symbols = {f["name"]: f["machine"] for f in view["functions"]}
        expected = [("bitvector", 0), ("polynomial", 16), ("bitvector", 0), ("bitvector", 0)]
        assert [(r["arithmetic"], r["cases"]) for r in report["exports"]] == expected
        assert doc["exports"][1]["spec"]["grid"] == [2]*4
        for row, method in zip(doc["exports"], expected):
            m = symbols[row["symbol"]]
            assert (row["arithmetic"], row["spec"]["cases"]) == method
            assert (m["proof"]["arithmetic"], m["proof"]["casesPerPath"]) == method
            code = bytes.fromhex(row["hex"])
            pos = row["offset"]
            leaf = m["leaf"]
            assert code == files["object"].read_bytes()[pos:pos+len(code)]
            assert code == files["build"].read_bytes()[leaf["start"]:leaf["end"]]
            assert row["linkSymbol"].encode() in files["header"].read_bytes()
            self.counts["leafCompared"] += 1
        if host == target:
            assert int(invoke([files["build"]], self.work).stdout) == 42
        # A checker that treats "zero enumerated" as success would
        # miss both a false result and an undefined intermediate.
        changed = deepcopy(doc)
        claim = changed["exports"][0]
        claim["spec"]["result"] = "sub(x0,x1)"
        bad = self.replay(files, altered=changed, reason="spec_mismatch")
        a, b = bad["inputs"]
        assert a < b and (bad["expected"], bad["actual"]) == (a-b, b-a), bad
        changed = deepcopy(doc)
        changed["exports"][0]["inputRanges"][0]["max"] += 1
        err = self.replay(files, altered=changed, reason="spec_domain")
        assert err["inputs"] == [1 << 62, -(1 << 62)], err
        changed = deepcopy(doc)
        changed["exports"][1]["spec"]["grid"] = [4, 2, 2, 1]
        self.replay(files, altered=changed, reason="evidence_mismatch")

    def boundaries(self, target):
        # Domain and machine-word equality are separate obligations.
        over = GAP.replace("4611686018427387903", "4611686018427387904", 1)
        fail = self.compile(over + "fn main()->i64{return gap(0,0);}", target,
                            reason="spec_domain")["failure"]
        assert fail["inputs"] == [1 << 62, -(1 << 62)], fail
        for formula, point in [("sub(add(x0,1),1)", HIGH), ("sub(0,sub(0,x0))", LOW)]:
            doc = self.compile(unary(formula, "return x;"), target,
                               reason="spec_domain")["failure"]
            assert doc["inputs"] == [point], doc
        for point in (LOW, -139252712941, 0, 27639713, HIGH):
            code = f"if x == {point} {{ return x ^ 1; }} return x;"
            doc = self.compile(unary("x0", code), target, reason="spec_mismatch")["failure"]
            assert (doc["inputs"], doc["expected"], doc["actual"]) == ([point], point, point ^ 1)
        # An arithmetic proof must not bypass the independent byte limit.
        paired = unary("bxor(x0,-1)", "return ~x;").replace(
            "fn evaluate", "@machine_contract {target:x86_64 max_bytes:64}\nfn evaluate")
        files = self.compile(paired, target)
        row, = json.loads(files["proof"].read_bytes())["exports"]
        assert row["arithmetic"] == "bitvector" and row["proof"]["maxBytes"] == 64
        doc = self.compile(paired.replace("max_bytes:64", "max_bytes:1"), target,
                           reason="max_bytes")["failure"]
        assert doc["actual"] == len(bytes.fromhex(row["hex"])) > doc["limit"] == 1

    def asymmetric_grid(self, target):
        # Different per-axis degrees expose accidental slot aliases.
        terms = "add(mul(x2,x2),mul(x3,mul(x3,x3)))"
        src = (f"@spec {{range0:{LOW} {HIGH} range1:0 31 range2:0 31 range3:0 31 "
               f"proof:auto result:add(x1,{terms})}}\n"
               "fn combine(a:i64,b:i64,c:i64,d:i64)->i64{return b+c*c+d*d*d;}")
        files = self.compile(src, target, ("proof", "object"))
        doc = json.loads(files["proof"].read_bytes())
        row, = doc["exports"]
        assert row["spec"]["grid"] == [1, 2, 3, 4] and row["spec"]["cases"] == 24
        self.replay(files)
        # The decoded implementation alone now requires a cubic axis.
        # Both verifiers must retain it even when absent from the formula.
        row["spec"]["result"] = "add(x1,mul(x2,x2))"
        bad = self.replay(files, altered=doc, reason="spec_mismatch")
        assert bad["inputs"] == [LOW, 0, 0, 1] and bad["actual"] == 1
        wrong = src.replace(terms, "mul(x2,x2)").replace("d*d*d", "d*(d-1)*(d-2)")
        bad = self.compile(wrong, target, ("proof", "object"), "spec_mismatch")["failure"]
        assert bad["inputs"] == [LOW, 0, 0, 3] and bad["actual"] == 6

    def work_limits(self):
        # A product of consecutive integers is even. Repeated squaring
        # makes its 32nd power a multiple of 2**32, so the next product
        # vanishes modulo 2**64. This requires 65**3 concrete grid points.
        power = ("@spec {range0:0 128 range1:0 128 range2:0 128 proof:poly result:0}\n"
                 "fn power(x:i64,y:i64,z:i64)->i64 {let sum=x+y+z;let a0=(sum+1)*sum;")
        power += "".join(f"let a{i+1}=a{i}*a{i};" for i in range(5))
        power += "return a5*4294967296;}fn main()->i64{return power(1,2,3);}"
        files = self.compile(power, host, ("proof", "object"))
        assert self.replay(files)["exports"][0]["cases"] == 65**3
        # Identical domains, different live graphs. Division remains
        # available via complete enumeration when it fits the budget.
        ref = "div(x0,1)"
        light = unary(ref, "return x;", 0, 1500000)
        files = self.compile(light, host, ("proof", "object"))
        row, = self.replay(files)["exports"]
        assert row["arithmetic"] == "exhaustive" and row["cases"] == 1500001
        files = self.compile(light.replace("proof:auto", ""), host, ("proof", "object"))
        assert self.replay(files)["exports"][0]["cases"] == 1500001
        self.compile(light.replace("proof:auto", "work:1"), host, ("proof",), "spec_budget")
        for _ in range(10):
            ref = f"div({ref},1)"
        self.compile(unary(ref, "return x;", 0, 1500000), host, reason="spec_budget")
        self.compile(unary("div(x0,1)", "return x;"), host, reason="spec_budget")

    def incremental(self):
        source = self.work / "cached.gy"
        cache = self.work / "cache"
        source.write_text(DEMO, encoding="ascii")
        for state in ("written", "hit", "rejected"):
            out = self.work / (state + suffix)
            args = [cc, "dev", "build", source, "--incremental", cache, "-o", out]
            if state == "rejected":
                before = cache.read_bytes()
                source.write_text(DEMO.replace("max(delta,-delta)", "max(delta,0)"), encoding="ascii")
                assert self.cmd(args, 1)["contractFailure"]["reason"] == "spec_mismatch"
                assert not out.exists() and cache.read_bytes() == before
            else:
                assert self.cmd(args)["incremental"]["cache"] == state
                assert int(invoke([out], self.work).stdout) == 42
            self.counts["cacheChecked"] += 1

    def oracle(self, seed, samples):
        # Determine the exact set of bad inputs by enumeration in
        # unbounded Python integers, without consulting either verifier.
        rng = Random(seed)
        for i in range(samples):
            lo = rng.choice([LOW, HIGH-6, rng.randint(-100, 100)])
            hi = lo + rng.randint(0, 6)
            start = rng.randint(-8, 5)
            stop = start + rng.randint(0, 6)
            key = rng.randint(-65536, 65536)
            pairs = list(product(range(lo, hi+1), range(start, stop+1)))
            invalid = {(a, b) for a, b in pairs if not LOW <= a+b <= HIGH}
            wrong = not invalid and i % 2 == 0
            arg = key ^ int(wrong)
            src = (f"@spec {{range1:{start} {stop} range0:{lo} {hi} proof:auto "
                   f"result:bxor(max(add(x0,x1),x0),{key})}}\n"
                   f"fn probe{i}(a:i64,b:i64)->i64 {{return max(a+b,a) ^ ({arg});}}")
            reason = "spec_domain" if invalid else "spec_mismatch" if wrong else None
            files = self.compile(src, host, ("proof", "object"), reason)
            if reason:
                doc = files["failure"]
                a, b = doc["inputs"]
                if invalid:
                    assert (a, b) in invalid, doc
                else:
                    assert (a, b) in pairs
                    assert doc["expected"] == (max(a+b, a) ^ key)
                    assert doc["actual"] == (max(a+b, a) ^ arg)
            else:
                self.replay(files)
            self.counts["oracleBoxes"] += 1


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    with TemporaryDirectory() as folder:
        suite = Suite(Path(folder))
        for target in TARGETS:
            suite.demo(target)
            suite.boundaries(target)
            suite.asymmetric_grid(target)
        suite.work_limits()
        suite.incremental()
        suite.oracle(619783, 64)
        print(json.dumps(dict(ok=True, passed=sum(suite.counts.values()), **suite.counts)))
