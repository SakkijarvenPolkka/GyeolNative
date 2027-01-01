"""Replay seeded hosted scalar claims against a mixed-radix integer oracle.

An optional field probe. Supply the compiler and a separately built verifier.
The emitter never receives a witness, and the oracle does not interpret x64.
"""
import argparse
from copy import deepcopy
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import random
import subprocess
from tempfile import TemporaryDirectory
import time


LOW, HIGH = -(1 << 63), (1 << 63) - 1


def encode(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True).encode()


def require(condition, detail):
    if not condition:
        raise AssertionError(detail)


def signature(name, ranges, expr, result, mode, order=None):
    indices = list(range(len(ranges))) if order is None else order
    args = ", ".join(f"v{i}:i64" for i in range(len(ranges)))
    bounds = " ".join(f"range{i}: {ranges[i][0]} {ranges[i][1]}" for i in indices)
    request = f"proof: {mode} " if mode else ""
    body = expr if "return " in expr else "return " + expr + ";"
    return (f"@spec {{ {bounds} {request}result: {result} }}\n"
            f"fn {name}({args})->i64 {{ {body} }}\n")


def counterexample(ranges, real, claim):
    # No division by a zero span, no host overflow, x0 changes fastest.
    for back in product(*(range(a, b + 1) for a, b in reversed(ranges))):
        args = back[::-1]
        expected, actual = claim(*args), real(*args)
        if expected != actual:
            return dict(reason="spec_mismatch", inputs=list(args),
                        expected=expected, actual=actual)
    raise AssertionError("a negative control is indistinguishable on this box")


class Probe:
    def __init__(self, compiler, verifier, target, work, report):
        self.compiler, self.verifier = compiler, verifier
        self.target, self.work, self.report = target, work, report

    def run(self, name, argv, status, reason=None, code=None, failure=None):
        t = time.monotonic()
        p = subprocess.run(argv, cwd=self.work, capture_output=True, timeout=60)
        row = dict(test=name, target=self.target, command=argv[1:], exit=p.returncode,
                   ms=round((time.monotonic() - t) * 1000, 3))
        self.report.append(row)
        try:
            result = json.loads(p.stdout or p.stderr)
        except (ValueError, UnicodeDecodeError):
            raise AssertionError((name, p.returncode, p.stdout[:200], p.stderr[:200]))
        row["result"] = result
        require(p.returncode == status and result.get("ok") is (status == 0), row)
        if reason is not None:
            require(result.get("reason") == reason, row)
        if code is not None:
            require(result.get("code") == code, row)
        if failure:
            got = result["contractFailure"] if "contractFailure" in result else result
            require(all(got.get(key) == value for key, value in failure.items()),
                    (name, failure, got))
        return result

    def emit(self, name, source, failure=None, code=None, command="proof"):
        # Fresh output per call. A failed proof must leave no file behind.
        base = f"sample{len(self.report)}"
        path = self.work / (base + ".gy")
        path.write_bytes(source.encode())
        out = self.work / (base + ".out")
        args = [self.compiler, command, path.name, "--target", self.target, "-o", out.name]
        status = 1 if code or failure else 0
        self.run(name, args, status, code=code, failure=failure)
        self.report[-1]["source"] = source
        require(out.exists() == (status == 0), (name, "publication"))
        if status == 0:
            self.report[-1]["sha256"] = sha256(out.read_bytes()).hexdigest()
            if command == "proof":
                return json.loads(out.read_bytes())
            return out.name

    def check(self, name, doc, status=0, reason=None, failure=None, options=()):
        raw = self.work / f"proof{len(self.report)}.json"
        raw.write_bytes(encode(doc))
        result = self.run(name, [self.verifier, raw.name, *options], status, reason,
                          failure=failure)
        self.report[-1]["artifact"] = doc
        if status == 0:
            require(result["scope"] == "scalar-arithmetic" and
                    result["proofSha256"] == sha256(raw.read_bytes()).hexdigest(), name)
        return result

    def pair(self, name, ranges, expr, true, false, failure, order=None):
        positive = signature("calculate", ranges, expr, true, "symbolic", order)
        negative = signature("calculate", ranges, expr, false, "symbolic", order)
        good = self.emit(name, positive)
        output = self.check(name + "-replay", good)
        require([(v["arithmetic"], v["cases"]) for v in output["exports"]] ==
                [("bitvector", 0)], output)
        self.emit(name + "-reject", negative, failure, "S324")
        changed = deepcopy(good)
        changed["exports"][0]["spec"]["result"] = false
        # Change only the formula. Replay must discover its precise witness
        # on the actual arithmetic bytes before checking the symbol binding.
        self.check(name + "-replay-reject", changed, 1, failure=failure)
        return good

def edges(p):
    r = [(-1, 1)] * 2
    dist = "add(add(x0,x1),1)"
    body = "let d=v0+v1+1; return max(0,1-max(d,0-d));"
    exact = f"max(0,sub(1,max({dist},sub(0,{dist}))))"
    wrong = counterexample(r, lambda x, y: int(x + y == -1), lambda x, y: 0)
    for order in ([0, 1], [1, 0]):
        tag = "axis-" + str(order[0])
        p.pair(tag, r, body, exact, "0", wrong, order)
        for mode in ("", "auto"):
            p.emit(tag + "-" + (mode or "legacy"),
                   signature("delta", r, body, "0", mode, order), wrong, "S324")
    p.pair("operand-order", r, "v0-v1", "sub(x0,x1)", "sub(x1,x0)",
           counterexample(r, lambda x, y: x - y, lambda x, y: y - x))
    for i, (formula, point) in enumerate((("add(sub(x0,1),1)", LOW),
                                          ("sub(add(x0,1),1)", HIGH),
                                          ("mul(mul(x0,-1),-1)", LOW))):
        raw = p.pair(f"intermediate-{i}", [(LOW, HIGH)], "v0", "x0", formula,
                     dict(reason="spec_domain", inputs=[point]))
    for prop, val, reason in (("cases", 1, "evidence_mismatch"),
                              ("grid", [1], "invalid_artifact")):
        changed = deepcopy(raw)
        changed["exports"][0]["spec"][prop] = val
        p.check("spurious-" + prop, changed, 1, reason)
    mixed = (signature("pack", [(0, 1)] * 4, "v0+v3", "add(x0,x3)", "auto") +
             signature("reverse", [(LOW, HIGH)], "v0 ^ -1", "bxor(x0,-1)", "symbolic"))
    obj = p.emit("mixed-object", mixed, command="object")
    doc = p.emit("mixed-proof", mixed)
    reply = p.check("mixed-replay", doc, options=("--object", obj))
    require([e["arithmetic"] for e in reply["exports"]] ==
            ["exhaustive", "bitvector"], reply)
    for version in (1, 2):
        older = p.work / f"companion{version}.json"
        older.write_bytes(encode(dict(schema="gyeol.scalar-proof", version=version)))
        p.check("unsupported-companion", doc, 2, "unsupported_version",
                options=("--object", obj, "--manifest", older.name))
    # The old four-axis boundary and sweep threshold no longer reject valid proofs.
    for width in (4, 5, 9):
        raw = p.emit("poly-wide", signature("wide", [(0, 1)] * width,
                     f"v0+v{width-1}", f"add(x0,x{width-1})", "poly"))
        require(raw["exports"][0]["spec"]["grid"] == [2]+[1]*(width-2)+[2],raw)
        p.check("poly-wide-replay",raw)
    large = signature("many", [(0, 65536)],"v0", "x0", "")
    p.check("large-auto",p.emit("above-threshold",large))
    p.emit("tight-sweep",large.replace("result:", "work: 1 proof: exhaustive result:"),
           dict(reason="spec_budget"), "S324")
    unsupported = signature("ratio", [(0,5)], "v0", "div(x0,1)", "symbolic")
    p.emit("unsupported-operation",unsupported,dict(reason="spec_path"),"S324")
    # Masked product is correct over this box. Reject an incomplete exact
    # decision and expose the allowance rather than a spurious mismatch.
    masked = signature("masked", [(0,65535)]*2, "(v0*v1)&4294967295", "mul(x0,x1)", "symbolic")
    p.emit("tight-symbolic", masked.replace("proof:", "work: 1 proof:"),
           dict(reason="spec_budget"),"S324")
    failure = p.report[-1]["result"]["contractFailure"]
    require(failure["actual"] > failure["limit"] > 0, failure)
    five = signature("axis", [(0, 1)] * 5, "v4", "x4", "symbolic")
    p.check("fifth-argument", p.emit("five",five))
    p.emit("fifth-missing", five.replace("range4: 0 1 ", "").replace("x4","x0"), code="S353")
    # A corner can disprove this multiplication without a full diagram.
    # The witness must reproduce on the exact machine arithmetic.
    limits = [(-32768, 32767)] * 2
    source = signature("cost", limits, "v1*v0", "mul(x0,x1)", "symbolic")
    valid = p.emit("word", source)
    p.check("word-proof", valid)
    a, b = (axis[0] for axis in limits)
    wrong = dict(reason="spec_mismatch",inputs=[a,b],actual=a*b,expected=a*b+1)
    p.emit("product-mismatch", source.replace("result: mul(x0,x1)", "result: add(mul(x0,x1),1)"),
           wrong, "S324")
    valid["exports"][0]["spec"]["result"] = "add(mul(x0,x1),1)"
    p.check("product-mismatch-replay", valid, 1, failure=wrong)


def generated(p, seed, rounds):
    rng = random.Random(seed)
    for t in range(rounds):
        size = 1 + t % 4
        bounds = [(-rng.randrange(1, 6), rng.randrange(1, 7)) for _ in range(size)]
        order = rng.sample(range(size), size)
        axis = rng.randrange(size)
        other = (axis + 1) % size
        a, b = f"v{axis}", f"v{other}"
        x, y = f"x{axis}", f"x{other}"
        coefficient = rng.choice((-9, -7, -4, -3, -2, 2, 3, 5, 6))
        if t % 3 == 0:
            expr = f"({a} ^ {b}) + 2 * ({a} & {b})"
            exact = f"add({x},{y})"
            def result(*args):
                return args[axis] + args[other]
        elif t % 3 == 1:
            expr = f"(({a} ^ -1) & ({b} ^ -1)) ^ -1"
            exact = f"bor({x},{y})"
            def result(*args):
                return args[axis] | args[other]
        else:
            expr = f"{a} * ({coefficient}) + {b} * ({coefficient})"
            exact = f"mul(add({x},{y}),{coefficient})"
            def result(*args):
                return (args[axis] + args[other]) * coefficient
        picked = rng.randrange(size)
        bit = 1 << rng.randrange(2)
        # Quote the full generated formula. No answer is embedded in the body.
        false = f"bxor({exact},band(add(x{picked},{-bounds[picked][0]}),{bit}))"
        def wrong(*args):
            return result(*args) ^ ((args[picked] - bounds[picked][0]) & bit)
        failure = counterexample(bounds, result, wrong)
        p.pair(f"random-{t}", bounds, expr, exact, false, failure, order)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--compiler", required=True, type=Path)
    cli.add_argument("--verifier", required=True, type=Path)
    cli.add_argument("--report", required=True, type=Path)
    cli.add_argument("--seed", type=int, required=True)
    cli.add_argument("--rounds", type=int, default=12)
    cli.add_argument("--target", choices=("linux-x64", "windows-x64", "both"), default="both")
    args = cli.parse_args()
    targets = ["linux-x64", "windows-x64"] if args.target == "both" else [args.target]
    require(args.rounds > 0 and not args.report.exists(), "positive rounds and fresh report required")
    data = dict(seed=args.seed, rounds=args.rounds, targets=targets, steps=[], complete=False)
    try:
        for target in targets:
            with TemporaryDirectory() as root:
                probe = Probe(str(args.compiler.resolve()), str(args.verifier.resolve()),
                              target, Path(root), data["steps"])
                edges(probe)
                generated(probe, args.seed, args.rounds)
        data["complete"] = True
        print(json.dumps(dict(ok=True, targets=targets, seed=args.seed, steps=len(data["steps"]))))
    finally:
        with args.report.open("xb") as out:
            out.write(encode(data))


if __name__ == "__main__":
    main()
