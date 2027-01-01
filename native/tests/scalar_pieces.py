"""Independent complete small-domain oracle for optional piecewise checking.

Use a new report path for every execution. Only the subprocess/JSON harness
and signed argument order are shared with the symbolic tests.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
from random import Random
from runpy import run_path
from tempfile import TemporaryDirectory


shared = run_path(str(Path(__file__).with_name("scalar_symbolic.py")))
Probe, require, encode, signature, counterexample = (
    shared[k] for k in ("Probe", "require", "encode", "signature", "counterexample")
)
LOW, HIGH = -(1 << 63), (1 << 63) - 1


def accept(p, label, source, exact=None):
    raw = p.emit(label, source)
    row, = raw["exports"]
    report = row["spec"]
    require(row["arithmetic"] == "piecewise", row)
    require(1 <= report["pieces"] <= report["cases"], row)
    if exact is not None:
        require((report["pieces"], report["cases"]) == exact, row)
    checked, = p.check(label + "-replay", raw)["exports"]
    require(checked["arithmetic"] == "piecewise" and
            (checked["pieces"], checked["cases"]) == (report["pieces"], report["cases"]), checked)
    return raw


def disagree(p, label, ranges, body, formula, other, actual, wrong, order=None):
    def code(f):
        return signature("measure", ranges, body, f, "pieces", order)
    evidence = accept(p, label, code(formula))
    witness = counterexample(ranges, actual, wrong)
    p.emit(label + "-compile-wrong", code(other), witness, "S324")
    original = deepcopy(evidence)
    evidence["exports"][0]["spec"]["result"] = other
    # The observer must give a real witness before checking the binding
    # or trusting the producer's partition size.
    p.check(label + "-offline-wrong", evidence, 1, "spec_mismatch", witness)
    return original


def generated(p, seed, trials):
    rng = Random(seed)
    for sample in range(trials):
        n = rng.randint(1, 3)
        order = rng.sample(range(n), n)
        domains = [(-rng.randint(2, 7), rng.randint(4, 11)) for _ in order]
        first, *rest = rng.sample(range(n), n)
        expression = f"v{first}"
        prefix = f"x{first}"
        directions = []
        for index in rest:
            direction = rng.choice((1, -1))
            directions.append((index, direction))
            token, word = ("+", "add") if direction == 1 else ("-", "sub")
            expression = f"({expression}{token}v{index})"
            prefix = f"{word}({prefix},x{index})"
        pivot = rng.randint(0, domains[first][1] - 2)
        def expected(values, edge):
            s = values[first] + sum(values[i]*k for i, k in directions)
            return max(s, edge)
        choose = rng.choice((True, False))
        atom = f"max({pivot},{expression})" if choose else f"max({expression},{pivot})"
        factor = rng.randint(2, 9)
        body = f"let m={atom}; return m*{factor};"
        ref = lambda edge: f"mul({factor},max({prefix},{edge}))"
        disagree(p, f"heldout-{sample}", domains, body, ref(pivot), ref(pivot+1),
                 lambda *v: factor*expected(v, pivot),
                 lambda *v: factor*expected(v, pivot+1), order)


def mirror(p):
    # A mismatch in the lower box must outrank one already seen when
    # reconstructing boxes in reverse order. Repeat with reordered ranges.
    for order in ([0,1],[1,0]):
        disagree(p, f"lower-box-{order[0]}", [(-1,1),(0,1)], "v1", "x1", "min(x0,0)",
                 lambda x,y: y, lambda x,y: min(x,0), order)
    # The two intervals overlap on the original domain. Wide immediates
    # belong to different equivalence classes even off the selected arm.
    distinct = signature("twin", [(0,3)], "v0+65536",
                         "min(add(x0,65536),add(x0,65537))", "pieces")
    accept(p, "distinct-wide-constants", distinct, (2,4))

    # Keep the decoded machine expression and the harmless reference.
    # Widen the raw interval only. The intermediate machine addition is
    # no longer contained in signed integers, even though the result fits.
    limits = [(0,HIGH-1)]
    bounded = signature("step",limits,"(v0+1)-1","x0","pieces")
    raw = accept(p, "bounded-machine", bounded, (1,2))
    raw["exports"][0]["inputRanges"][0]["max"] = HIGH
    p.check("decoded-overflow", raw, 1, "spec_path")


def controls(p):
    for order in ([0, 1], [1, 0]):
        disagree(p, f"later-box-{order[0]}", [(-1, 1), (0, 1)], "v1", "x1", "max(x0,0)",
                 lambda x,y: y, lambda x,y: max(x, 0), order)
        disagree(p, f"earlier-box-{order[0]}", [(0, 2), (0, 1)], "max(v0,1)", "max(1,x0)", "add(1,x1)",
                 lambda x,y: max(x,1), lambda x,y: 1+y, order)
    def sample(bounds, body, spec, name="level"):
        return signature(name, bounds, body, spec, "pieces")
    plain = sample([(LOW, HIGH)], "max(v0,0)", "max(0,x0)")
    spec = accept(p, "signed-axis", plain, (2,4))
    obj = p.emit("signed-object", plain, command="object")
    p.check("signed-pair", spec, options=("--object", obj))
    for version in (1,2):
        manifest = p.work/f"old-{version}.json"
        manifest.write_bytes(encode(dict(schema="gyeol.scalar-proof", version=version)))
        p.check("no-companion", spec, 2, "unsupported_version",
                options=("--object",obj,"--manifest",manifest.name))
    for key in ("cases", "pieces"):
        changed = deepcopy(spec)
        changed["exports"][0]["spec"][key] += 1
        p.check(f"incorrect-{key}",changed,1,"evidence_mismatch")
    for field in ("pieces", "unrelated"):
        changed = deepcopy(spec)
        detail = changed["exports"][0]["spec"]
        if field == "pieces":
            del detail[field]
        else:
            detail[field] = 1
        p.check(f"shape-{field}",changed,1,"invalid_artifact")
    accept(p, "constant", sample([(LOW,HIGH)],"8","8"),(1,1))
    accept(p, "identity", sample([(LOW,HIGH)],"v0","max(x0,x0)"),(1,2))
    accept(p, "same-tree", sample([(-2000000,2000000)],"v0+130001",
           "min(add(130001,x0),add(x0,130001))"),(1,2))
    for limits in [[(LOW, LOW+5)],[(HIGH-4, HIGH)]]:
        edge = sum(limits[0])//2
        accept(p,"endpoint",sample(limits,f"min(v0,{edge})",f"min({edge},x0)"))
    accept(p, "unused", sample([(0,5),(LOW,HIGH),(LOW,HIGH)],"min(2,v0)","min(x0,2)"),(2,4))
    for label,source in [
        ("wide-machine",sample([(0,HIGH)],"(v0+1)-1","x0")),
        ("wide-reference",sample([(0,HIGH)],"v0","sub(add(x0,1),1)")),
        ("other-op",sample([(0,5)],"v0 & 3","band(x0,3)"))]:
        p.emit(label,source,dict(reason="spec_path"),"S324")
    for width in (4, 9, 65):
        accept(p,"extended",sample([(0,1)]*width, f"v{width-1}",f"x{width-1}"),(1,2))
    exact = sample([(0,65535)],"v0","max(x0,add(x0,0))")
    accept(p,"all-points",exact,(65536,65536))
    over = sample([(0,65536)],"v0","max(x0,add(x0,0))")
    accept(p,"one-over",over,(65537,65537))
    for label,source in [("one-over",over),
                         ("diagonal",sample([(0,65536)]*2,"max(v0,v1)","max(x1,x0)")),
                         ("work",exact)]:
        p.emit(label,source.replace('proof: pieces','work: 1 proof: pieces'),dict(reason="spec_budget"),"S324")
    for label,expression,reason,exit_status in [
        ("unbounded-machine","sub(add(x0,1),1)","spec_path",1),
        ("large-partition","max(x0,add(x0,0))","evidence_mismatch",1)]:
        changed = deepcopy(spec)
        entry = changed["exports"][0]
        if label == "large-partition":
            entry["inputRanges"][0].update(min=0,max=65536)
        entry["spec"]["result"] = expression
        p.check(label, changed, exit_status, reason)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("compiler","verifier","report"):
        parser.add_argument("--"+flag,required=True,type=Path)
    parser.add_argument("--seed",required=True,type=int)
    parser.add_argument("--rounds",type=int,default=12)
    args = parser.parse_args()
    require(args.rounds>0 and not args.report.exists(), "expected positive rounds and fresh report")
    data = dict(seed=args.seed,rounds=args.rounds,steps=[],complete=False)
    try:
        for host in ("windows-x64","linux-x64"):
            with TemporaryDirectory() as root:
                p = Probe(str(args.compiler.resolve()),str(args.verifier.resolve()),host,Path(root),data["steps"])
                mirror(p)
                controls(p)
                generated(p,args.seed,args.rounds)
        data["complete"]=True
        print(json.dumps(dict(ok=True,steps=len(data["steps"]),seed=args.seed)))
    finally:
        with args.report.open("xb") as output:
            output.write(encode(data))


if __name__ == "__main__":
    main()
