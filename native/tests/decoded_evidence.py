"""No More Hardcoding. Public commands, unrelated input draws and negative controls."""
import argparse
from copy import deepcopy
from pathlib import Path
from random import Random
from runpy import run_path
from tempfile import TemporaryDirectory
import json

HERE = Path(__file__).resolve().parent
support = run_path(str(HERE / "leaf_resources.py"))
issue, require, encode, Probe, dump = (
    support[k] for k in ("issue", "require", "encode", "Probe", "write_json")
)
project = run_path(str(HERE / "scalar_replay.py"))["manifest"]


def standalone(p, rng, axes):
    # A legacy producer may report just scope and size. Check only fields
    # it actually provides. Exercise both companion versions without
    # importing the native checker or changing any saved reference data.
    labels = [f"unit{i}" for i in range(axes)]
    ranges = [f"range{i}: -1 {rng.randint(1, 4)}" for i in range(axes)]
    rng.shuffle(ranges)
    ref = "x0"
    for i in range(1, axes):
        ref = f"add({ref},x{i})"
    name = "mix" + str(rng.randrange(1 << 28))
    code = (
        "@spec { " + " ".join(ranges) + " result:" + ref + " }\n"
        f"fn {name}(" + ",".join(f"{s}:i64" for s in labels) + ")->i64 { "
        "return " + "+".join(labels) + "; }\n"
        "fn main()->i64 { return " + name + "(" + ",".join(["1"] * axes) + "); }\n"
    )
    doc = issue(p, name, code, "proof")
    obj = issue(p, name, code, "object")
    obj_bytes = (p.work / obj).read_bytes()
    row = doc["exports"][0]
    complete = row["proof"]
    row["proof"] = {k: complete[k] for k in ("scope", "bytes")}

    def companion():
        report = project(encode(doc), obj_bytes)
        report["version"] = 2 if axes == 4 else 1
        return ["--object", obj, "--manifest", dump(p, report)]

    ok = p.check("minimal", doc, options=companion())
    require(ok["manifestCompared"] and "resources" not in ok["exports"][0], ok)
    fields = list(complete.keys() - row["proof"].keys())
    fields.sort()
    require("instructions" in fields, fields)
    rng.shuffle(fields)
    for key in fields:
        row["proof"][key] = complete[key]
        exact = companion()
        p.check("supplied-" + key, doc, options=exact)
        row["proof"][key] += rng.randint(1, 17)
        p.check("incorrect-" + key, doc, 1, "resource_mismatch",
                options=companion() if rng.getrandbits(1) else ())
        if key == "instructions":
            p.check("stale-companion", doc, 1, "manifest_mismatch", options=exact)
            p.check("object-count", doc, 1, "resource_mismatch", options=["--object", obj])
            row["proof"][key] = str(complete[key])
            p.check("text-count", doc, 1, "invalid_artifact", options=companion())
        del row["proof"][key]


def challenge(p, rng):
    k = rng.randrange(3, 97)
    name = "limit" + str(rng.randrange(1 << 27))
    axis = "v" + str(rng.randrange(1 << 12))
    # This unrelated, legal application table is outside the checked leaf.
    table = [rng.randrange(0, 256) for _ in range(rng.randint(4, 15))]
    main = (
        "const costs=[" + ",".join(map(str, table)) + "];\n"
        "fn main()->i64 { return " + name + "(0)+costs[1]; }\n"
    )

    def program(limit, fields=None, ref=None, body=None):
        attrs = [
            "target:x86_64", "max_bytes:512", "max_rodata_bytes:0",
            "branchless:true", "max_literals:" + str(limit)
        ]
        if fields:
            rng.shuffle(attrs)
        if body is None:
            body = f"if {axis}<{k} {{ return {k}; }} return {axis};"
        if ref is None:
            ref = f"max(x0,{k})"
        return (
            f"@spec {{ range0:-128 127 result:{ref} }}\n"
            "@machine_contract { " + " ".join(attrs) + " }\n"
            f"fn {name}({axis}:i64)->i64 {{ {body} }}\n" + main
        )

    initial = issue(p, "unconstrained", program(512), "proof")["exports"][0]
    cap = initial["proof"]["immediateLoads"]
    require(cap >= 1, initial)
    exact = program(cap)
    short = program(cap - 1)
    # A true special case is detected from a wrong answer. Source spelling
    # is immaterial if the compiler emits an equivalent branch-free choice.
    delta = rng.randrange(1, 4096)
    wrong = program(512, ref="x0",
                    body=f"if {axis}=={k} {{ return {axis}+{delta}; }} return {axis};")
    for cmd in ("check", "build", "object", "proof", "header", "inspect"):
        issue(p, "declared", short, cmd, "S324",
              dict(actual=cap, limit=cap - 1, reason="max_literals"))
        issue(p, "point", wrong, cmd, "S324",
              dict(inputs=[k], actual=k + delta, expected=k, reason="spec_mismatch"))
    issue(p, "accepted", exact, "check")
    doc = issue(p, "actual", exact, "proof")
    export = doc["exports"][0]
    same = issue(p, "shuffled", program(cap, fields=True), "proof")
    require(doc == same, "the order of contract fields changed the proof")
    require(initial["hex"] == export["hex"], "a limit rewrote arithmetic")
    m = export["proof"]
    require(m["branchless"] and m["immediateLoads"] == cap and m["rodataBytes"] == 0, m)
    ob = issue(p, "object", exact, "object")
    image = issue(p, "release", exact, "build")
    fresh = issue(p, "fresh", exact, "build")
    symbols = issue(p, "symbols", exact, "inspect")
    matches = [i for i, f in enumerate(symbols["functions"]) if f["name"] == name]
    require(len(matches) == 1, matches)
    fn = matches[0]
    for field in ("immediateLoads", "rodataBytes", "instructions", "branches"):
        require(symbols["functions"][fn]["machine"]["proof"][field] == m[field], field)

    cmd = [p.verifier, dump(p, doc), "--object", ob, "--image", image, "--reference", fresh,
           "--symbols", dump(p, symbols)]
    receipt = p.run("bound", cmd, 0)
    require(receipt["scope"] == "scalar-image", receipt)
    require(receipt["exports"][0]["resources"]["maxLiterals"] == cap, receipt)
    first = receipt["linked"][0]
    require(first["branchless"] and first["immediateLoads"] == cap and first["rodataBytes"] == 0, first)
    p.run("confirmed", cmd + ["--certificate", dump(p, receipt)], 0)
    for key in ("rodataBytes", "immediateLoads"):
        alternate = deepcopy(symbols)
        facts = alternate["functions"][fn]["machine"]["proof"]
        facts[key] += 1
        p.run("map-disagrees-" + key, cmd[:-1] + [dump(p, alternate)], 1, "image_mismatch")
        del facts[key]
        p.run("partial-pair-" + key, cmd[:-1] + [dump(p, alternate)], 1, "image_mismatch")
        fake = deepcopy(receipt)
        fake["linked"][0][key] += 1
        p.run("receipt-" + key, cmd + ["--certificate", dump(p, fake)], 1, "certificate_mismatch")
    # A map with neither optional observation still needs the original
    # declaration binding and a complete independent proof/object replay.
    prior = deepcopy(symbols)
    for key in ("immediateLoads", "rodataBytes"):
        del prior["functions"][fn]["machine"]["proof"][key]
    via_old = p.run("old-map", cmd[:-1] + [dump(p, prior)], 0)
    require(via_old["linked"] == receipt["linked"], "lost measured evidence")
    p.run("old-map-distinct-receipt",
          cmd[:-1] + [dump(p, prior), "--certificate", dump(p, receipt)], 1, "certificate_mismatch")
    raw = deepcopy(doc)
    raw["exports"][0]["proof"]["maxLiterals"] = cap - 1
    p.check("impossible-limit", raw, 1, "resource_limit", options=["--object", ob])
    p.check("no-object", doc, 2, "unsupported_profile")
    # Establish the cache through a valid build, edit only the declaration
    # on the same path, and restore. A hit may not bypass a changed bound.
    src = p.work / "edit.gy"
    for label, content in (("populate", exact), ("use", exact), ("deny", short), ("restore", exact)):
        src.write_bytes(content.encode())
        target = p.work / ("edit-" + label + ".bin")
        args = [p.compiler, "build", src.name, "--target", p.target, "-o", target.name,
                "--incremental", "effects.gic"]
        if label == "deny":
            p.run(label, args, 1, code="S324", failure=dict(reason="max_literals", actual=cap, limit=cap-1))
            require(not target.exists(), label)
        else:
            got = p.run(label, args, 0)
            require(target.read_bytes() == (p.work / image).read_bytes(), label)
            if label == "use":
                require(got["incremental"]["cache"] == "hit", got)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("compiler", "verifier", "report"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("--seed", type=int, required=True)
    args = parser.parse_args()
    report = dict(seed=args.seed, steps=[], complete=False)
    require(not args.report.exists(), "use a new report filename")
    try:
        for target in ("linux-x64", "windows-x64"):
            with TemporaryDirectory() as tmp:
                p = Probe(str(args.compiler.resolve()), str(args.verifier.resolve()), target,
                          Path(tmp), report["steps"])
                rng = Random(args.seed)
                challenge(p, rng)
                for axes in range(1, 5):
                    standalone(p, rng, axes)
        report["complete"] = True
        print(json.dumps(dict(ok=True, seed=args.seed, steps=len(report["steps"]))))
    finally:
        with args.report.open("xb") as stream:
            stream.write(encode(report))


if __name__ == "__main__":
    main()
