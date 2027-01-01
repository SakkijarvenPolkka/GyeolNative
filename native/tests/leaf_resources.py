"""No More Hardcoding: exercise opt-in limits through the public hosted CLI.

Run with --compiler, --verifier, --seed and a new --report path. Each
negative control gets its own verdict. No input is patched into the compiler.
"""
import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from random import Random
from runpy import run_path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve()
shared = run_path(str(HERE.with_name("scalar_symbolic.py")))
Probe, require, encode = (shared[name] for name in ("Probe", "require", "encode"))
FORMS = ("check", "proof", "object", "header", "inspect", "build")


def declared(limits, body="return max(x,0);", reference="max(x0,0)", method=""):
    return (f"@spec {{ range0: -20 20 {method}result: {reference} }}\n"
            f"@machine_contract {{ target: x86_64 max_bytes: 256 {limits} }}\n"
            f"fn score(x:i64)->i64 {{ {body} }}\n"
            f"fn main()->i64 {{ return score(-8); }}\n")


def buffer(flag):
    return ("""@spec {layout:u8x4 lanes:[x2,x1,x0,x3]}
@machine_contract { target:x86_64 max_bytes:512 max_branches:20 """ + flag + """ }
fn invert_channels(samples:*mut u8, count:usize)->i32 {
    kernel u8x4 {
        let src=widen(samples);
        return pack_sat(shuffle(src,2,1,0,3));
    }
}
fn main()->i64 { return 0; }
""")


def issue(p, label, src, command, code=None, why=None, flags=()):
    name = f"leaf{len(p.report)}"
    path = p.work / (name + ".gy")
    path.write_bytes(src.encode())
    out = p.work / (name + ".bin")
    args = [p.compiler, command, path.name, "--target", p.target]
    file = command in ("build", "object", "proof", "header")
    args.extend(["-o", out.name] if file else ["--symbols" if command=="inspect" else "--json"])
    result = p.run(label+"-"+command, args+list(flags), 1 if code else 0, code=code, failure=why)
    p.report[-1]["source"] = src
    require(out.exists() == (file and code is None), (command, "publication"))
    if code or not file:
        return result
    p.report[-1]["sha256"] = sha256(out.read_bytes()).hexdigest()
    if command == "proof":
        return json.loads(out.read_bytes())
    return out.name


def trial(p, name, source):
    doc = issue(p, name, source, "proof")
    obj = issue(p, name, source, "object")
    result = p.check(name+"-verified", doc, options=["--object", obj])
    row = doc["exports"][0]
    metrics = result["exports"][0]["resources"]
    counts = row["proof"]
    require(all(key in counts and type(value) is type(counts[key]) and value == counts[key]
                for key, value in metrics.items()), (name, metrics, counts))
    require(metrics["branchless"] is True and metrics["rodataBytes"] == 0, metrics)
    return doc, obj, metrics


def paired(p, seed):
    rng = Random(seed)
    # Compare order-preserving declarations with omitted, zero and false.
    fields = ["max_literals: 1", "max_rodata_bytes: 0", "branchless: true"]
    src = declared(" ".join(fields))
    doc, obj, metrics = trial(p, "all", src)
    require(metrics["immediateLoads"] == metrics["maxLiterals"] == 1, metrics)
    p.check("no-object", doc, 2, "unsupported_profile")
    p.check("old-manifest", doc, 2, "unsupported_version", options=[
        "--object", obj, "--manifest", write_json(p, dict(schema="gyeol.scalar-proof", version=1))])
    for order in (fields[::-1], rng.sample(fields, len(fields))):
        other = declared(" ".join(order))
        require(issue(p, "order", other, "proof") == doc, "declaration order")
    for mask in range(1, 8):
        subset = [x for i,x in enumerate(fields) if mask & (1<<i)]
        rng.shuffle(subset)
        options = []
        if rng.getrandbits(1):
            options.append(f"max_instructions: {metrics['instructions']}")
        if rng.getrandbits(1):
            options.append(f"max_branches: {rng.randrange(5)}")
        claim, _, got = trial(p, f"subset-{mask}", declared(" ".join(subset+options)))
        for i, key in enumerate(("maxLiterals", "maxRodataBytes", "requireBranchless")):
            require((key in got) == bool(mask & (1<<i)), (got,key))
        require(got["checkedFields"] & 0x1c00 == mask << 10, got)
    zeros, _, got = trial(p, "no-constants", declared("max_literals:0", "return x;", "x0"))
    require(got["immediateLoads"] == got["maxLiterals"] == 0, got)
    # Modes exercise the independent proof engines on this opt-in profile.
    for method in ("poly", "auto", "symbolic"):
        _, _, m = trial(p, method, declared("branchless:false", "return x*x;", "mul(x0,x0)",
                                          f"proof: {method} "))
        require(m["requireBranchless"] is False and m["branchless"] is True, m)
    # Code, declaration and report mutations must not be confused.
    for key, value, reason in [
        ("maxLiterals", 0, "resource_limit"), ("maxBytes", 1, "resource_limit"),
        ("maxLiterals", 2, "binding_mismatch"), ("maxRodataBytes", 4, "binding_mismatch"),
        ("requireBranchless", False, "binding_mismatch"),
        ("immediateLoads", 0, "resource_mismatch"), ("instructions", 0, "resource_mismatch"),
        ("branches", 1, "resource_mismatch"), ("rodataBytes", 12, "resource_mismatch"),
        ("branchless", False, "resource_mismatch"), ("requireBranchless", 1, "invalid_artifact"),
        ("maxLiterals", -1, "invalid_artifact"), ("unknownEvidence", 0, "invalid_artifact"),
        ("requireSimd", True, "invalid_artifact"), ("maxBranches", 2, "invalid_artifact"),
        ("checkedFields", 3, "unsupported_profile"),
    ]:
        bad = deepcopy(doc)
        bad["exports"][0]["proof"][key] = value
        p.check("alter-"+key, bad, 2 if reason=="unsupported_profile" else 1, reason,
                options=["--object", obj])
    for key in doc["exports"][0]["proof"]:
        bad = deepcopy(doc)
        del bad["exports"][0]["proof"][key]
        if key == "checkedFields":
            p.check("missing-mask", bad, 2, "unsupported_profile", options=["--object", obj])
        else:
            p.check("missing-"+key, bad, 1, "invalid_artifact", options=["--object", obj])
    return src, doc, obj


def write_json(p, value):
    path = p.work / f"attachment{len(list(p.work.glob('attachment*.json')))}.json"
    with path.open("xb") as f:
        f.write(encode(value))
    return path.name


def approved_image(p, name, src):
    image = issue(p, name, src, "build")
    rebuild = issue(p, name+"-fresh", src, "build")
    view = issue(p, name, src, "inspect")
    args = ["--image", image, "--reference", rebuild, "--symbols", write_json(p, view)]
    return args


def images(p, src, doc, obj):
    args = approved_image(p, "trusted", src)
    regular = ["--object", obj] + args
    verdict = p.run("bind", [p.verifier, write_json(p, doc), *regular], 0)
    require(verdict["scope"]=="scalar-image", verdict)
    cert = write_json(p, verdict)
    p.run("certificate", [p.verifier, write_json(p, doc), *regular, "--certificate", cert], 0)
    other = deepcopy(verdict)
    other["exports"][0]["resources"]["maxLiterals"] = 0
    p.run("alter-certificate", [p.verifier, write_json(p, doc), *regular, "--certificate",
                               write_json(p, other)], 1, "certificate_mismatch")
    for name, before, after in [
            ("literal", "max_literals: 1", "max_literals: 2"),
            ("read-only", "max_rodata_bytes: 0", "max_rodata_bytes: 7"),
            ("condition", "branchless: true", "branchless: false")]:
        alt = src.replace(before, after)
        other_doc, other_obj, metrics = trial(p, name, alt)
        row = doc["exports"][0]
        changed = other_doc["exports"][0]
        require(row["hex"] == changed["hex"] and row["linkSymbol"] != changed["linkSymbol"], name)
        other_args = approved_image(p, name, alt)
        require((p.work / args[1]).read_bytes()==(p.work / other_args[1]).read_bytes(), name)
        p.run(name+"-new", [p.verifier, write_json(p, other_doc), "--object", other_obj, *other_args], 0)
        for raw, ob, view in ((doc, obj, other_args), (other_doc, other_obj, args)):
            p.run(name+"-cross", [p.verifier, write_json(p, raw), "--object", ob, *view],
                  1, "image_mismatch")


def constraints(p, seed, src):
    tight = src.replace("max_literals: 1", "max_literals: 0")
    normal = buffer("branchless:false")
    loop = issue(p, "loop", normal, "proof")
    row = loop["exports"][0]
    jumps = row["proof"]["branches"]
    require(jumps>0 and row["proof"]["branchless"] is False, loop)
    loop_obj = issue(p, "loop", normal, "object")
    p.check("buffer-unsupported", loop, 2, "unsupported_profile", options=["--object", loop_obj])
    for cmd in FORMS:
        issue(p, "loop-ok", normal, cmd)
        bad = issue(p, "loop-denied", buffer("branchless:true"), cmd, "S324",
                    dict(actual=jumps, limit=0, reason="branchless"))
        require("instruction" in bad["contractFailure"], bad)
        error = issue(p, "limit-denied", tight, cmd, "S324",
                      dict(actual=1, limit=0, reason="max_literals"))
        span = error["span"]
        require(tight.encode()[span["start"]:span["end"]] == b"max_literals", error)
    issue(p, "joint", buffer("branchless:true").replace("max_branches:20", "max_branches:0"),
          "proof", "S324", dict(reason="branchless", actual=jumps, limit=0))
    for key in ["max_literals:1", "max_rodata_bytes:4"]:
        issue(p, "filter", buffer(key), "proof", "S323")
    for key in ["max_literals:1 max_literals:0", "branchless:1", "max_rodata_bytes:-8", "max_rodata_byte:4"]:
        issue(p, "syntax", declared(key), "proof", "S323")
    # A source condition is legal if the final leaf is branch-free.
    # The special case +1 is wrong no matter how the comparison lowers.
    choices = [12, Random(seed).randint(-18,18)]
    for value in choices:
        prefix = f"if x=={value} {{ return "
        tail = "; } return x;"
        good = prefix + str(value) + tail
        bad = prefix + str(value + 1) + tail
        for limit in ("branchless:true", "branchless:false", "max_literals:20"):
            trial(p, "select-ok", declared(limit, good, "x0"))
            issue(p, "select-error", declared(limit, bad, "x0"), "proof", "S324",
                  dict(reason="spec_mismatch", inputs=[value], expected=value, actual=value+1))
        issue(p, "select-legacy", declared("", good, "x0"), "proof", "S350")
    # A normal table is legal. A scalar proof of a table access is
    # unavailable and must never be described as zero referenced bytes.
    table = "const lookup=[1,2,3,4];\n"
    fn = "return lookup[x];"
    issue(p, "table-app", table + "fn at(x:i64)->i64 { " + fn +
          " }\nfn main()->i64 { return at(2); }\n", "build")
    for limit in (0, 32):
        case = table + declared(f"max_rodata_bytes:{limit}", fn, "add(x0,1)").replace("-20 20","0 3")
        issue(p, "table-unavailable", case, "proof", "S350")
    # Exercise the same source path and cache while changing only the bound.
    path = p.work / "active.gy"
    previous = None
    for label, change, ok in (("create",src,True), ("hit",src,True), ("deny",tight,False),
                              ("relax",src.replace("max_literals: 1", "max_literals: 2"),True)):
        path.write_bytes(change.encode())
        for mode, options in [("fresh",[]), ("snapshot",["--incremental","limits.gic"])]:
            out = p.work / (label+mode+".out")
            command = [p.compiler, "build", path.name, "--target", p.target, "-o", out.name, *options]
            result = p.run("edit-"+label+"-"+mode, command, 0 if ok else 1, code=None if ok else "S324")
            if ok:
                if previous is not None:
                    require(out.read_bytes() == previous, label)
                previous = out.read_bytes()
            else:
                require(not out.exists() and result["contractFailure"]["reason"]=="max_literals", result)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--compiler", required=True, type=Path)
    cli.add_argument("--verifier", required=True, type=Path)
    cli.add_argument("--report", required=True, type=Path)
    cli.add_argument("--seed", type=int, required=True)
    args = cli.parse_args()
    require(not args.report.exists(), "use a new report path")
    log = dict(complete=False, seed=args.seed, steps=[])
    try:
        for target in ("windows-x64", "linux-x64"):
            with TemporaryDirectory() as tmp:
                p = Probe(str(args.compiler.resolve()), str(args.verifier.resolve()), target,
                          Path(tmp), log["steps"])
                src, doc, obj = paired(p, args.seed)
                images(p, src, doc, obj)
                constraints(p, args.seed, src)
        log["complete"] = True
        print(encode(dict(ok=True, seed=args.seed, steps=len(log["steps"]))).decode("ascii"))
    finally:
        with args.report.open("xb") as f:
            f.write(encode(log))


if __name__ == "__main__":
    main()
