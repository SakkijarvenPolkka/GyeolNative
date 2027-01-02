"""Run the native scalar checker on compiler output and test the v1 target binding."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples/scalar_proof.gy"
TOOL = ROOT / "bootstrap/scalar_proof.py"
PROFILES = {"linux-x64": ("ELF64", "sysv-amd64"), "windows-x64": ("COFF", "ms-x64")}
WINDOWS = sys.platform == "win32"
DEFAULT = ROOT / "build" / ("gyeol.exe" if WINDOWS else "gyeol-linux-x64")


def digest(data):
    return sha256(data).hexdigest()


def run(compiler, work, native_only, selector):
    checker = work / ("gyeol-verify.exe" if WINDOWS else "gyeol-verify")
    helper = [sys.executable, "-I", "-B", "-S", TOOL]
    checks, observations = {}, {}

    def call(key, command, status=0, reason=None, cwd=work):
        p = subprocess.run(command, cwd=cwd, input=b"", capture_output=True, timeout=90)
        assert p.returncode == status, (key, command, p)
        if reason == "syntax":
            assert not p.stdout and b"--target" in p.stderr, p
            value = None
        else:
            assert not p.stderr, p
            value = json.loads(p.stdout)
            assert value["ok"] is (status == 0), (key, value)
            if status:
                assert value.get("reason", value.get("code")) == reason and "exports" not in value, value
        assert key not in checks
        checks[key] = dict(status=p.returncode, stdout=digest(p.stdout), stderr=digest(p.stderr))
        if status:
            checks[key]["reason"] = reason
        if reason in ("S362", "target_mismatch", "checker_unavailable", "spec_mismatch"):
            checks[key]["diagnostic"] = value
        return value

    call("build-checker", [compiler, "dev", "build", ROOT / "verify_scalar.gy", "-o", checker])
    call("bare-export", [compiler, "dev", "check", "--export", SAMPLE, "--json", "--target", "bare-x64"], 1, "S362")
    if not native_only:
        call("bare-emit", [*helper, "emit", "--dev", SAMPLE, "--compiler", compiler, "--target", "bare-x64",
                           "-o", "absent"], 2, "syntax")
        assert not (work / "absent").exists()

    for target, pair in PROFILES.items():
        folder = work / target
        folder.mkdir()
        proof = folder / "proof.json"
        obj = folder / "object.bin"
        manifest = folder / "manifest.json"
        other, = set(PROFILES) - {target}

        def test(label, command, *expected):
            return call(target + "/" + label, command, *expected, cwd=folder)

        for verb, dest in (("proof", proof), ("object", obj)):
            test(verb, [compiler, 'dev', verb, SAMPLE, "-o", dest, "--target", target])
        raw, binary = proof.read_bytes(), obj.read_bytes()
        report = json.loads(raw)
        assert (report["format"], report["abi"]) == pair
        assert not {"target", "schema", "version"}.intersection(report)
        assert report["objectBytes"] == len(binary)
        expected = dict(ok=True, scope="scalar-arithmetic", proofSha256=digest(raw),
                        objectCompared=False, manifestCompared=False,
                        exports=[dict(symbol="gap", arithmetic="exhaustive", cases=289),
                                 dict(symbol="squares", arithmetic="polynomial", cases=9, grid=[3, 3])])
        direct = [checker, "proof.json"]
        assert test("inline", direct) == expected
        direct += ["--object", "object.bin"]
        expected.update(objectCompared=True, objectSha256=digest(binary))
        assert test("pair", direct) == expected
        observations[target] = dict(pair=pair, proofSha256=digest(raw), objectSha256=digest(binary),
                                    objectBytes=len(binary), exports=expected["exports"])
        if native_only:
            continue

        bundle = folder / "bundle"
        emitted = test("emit", [*helper, "emit", "--dev", SAMPLE, "--compiler", compiler, "--target", target,
                                "-o", bundle])
        assert emitted["independentReplay"] is False and emitted["certified"] is False
        assert (bundle / "proof.json").read_bytes() == raw and (bundle / "object.bin").read_bytes() == binary
        companion = (bundle / "manifest.json").read_bytes()
        manifest.write_bytes(companion)
        doc = json.loads(companion)
        assert doc.keys() == {"schema", "version", "format", "abi", "objectBytes", "proofSha256",
                              "objectSha256", "exports"}
        assert doc["schema"] == "gyeol.scalar-proof" and type(doc["version"]) is int and doc["version"] == 1
        assert (doc["format"], doc["abi"]) == pair and doc["objectBytes"] == len(binary)
        assert doc["proofSha256"] == digest(raw) and doc["objectSha256"] == digest(binary)
        fields = ("symbol", "linkSymbol", "arithmetic", "inputRanges", "spec")
        assert doc["exports"] == [{k: row[k] for k in fields} for row in report["exports"]]
        observations[target]["manifestSha256"] = digest(companion)
        expected["manifestCompared"] = True
        full = [*direct, "--manifest", "manifest.json"]
        assert test("triple", full) == expected
        # The target is never an option of the P40 native checker.
        test("native-unchanged", [*full, "--target", target], 2, "usage")
        test("missing-object", [checker, "proof.json", "--manifest", "manifest.json"], 2, "usage")
        for label, change, code, reason, wrapper in [
                ("raw-extra", dict(target=target), 1, "invalid_artifact", "unsupported_profile"),
                ("raw-mixed", dict(abi=PROFILES[other][1]), 2, "unsupported_profile", "unsupported_target")]:
            (folder / "changed-raw.json").write_text(json.dumps(dict(report, **change)), encoding="ascii")
            test("native-" + label, [checker, "changed-raw.json", "--object", "object.bin"], code, reason)
            args = [*helper, "create", "--proof", "changed-raw.json", "--object", obj,
                    "--checker", checker, "-o", "absent.json"]
            test("tool-" + label, args, 1, wrapper)
            if selector:
                test("filter/" + label, [*args, "--target", target], 1, wrapper)
            assert not (folder / "absent.json").exists()
        for label, change, code, reason, wrapper in [
                ("extra", dict(target=target), 1, "invalid_artifact", "field_mismatch"),
                ("bare", dict(target="bare-x64"), 1, "invalid_artifact", "field_mismatch"),
                ("future", dict(target="bare-x64", version=2), 2, "unsupported_version", "unsupported_version"),
                ("mixed", dict(abi=PROFILES[other][1]), 1, "manifest_mismatch", "field_mismatch")]:
            (folder / "changed.json").write_text(json.dumps(dict(doc, **change)), encoding="ascii")
            test("native-" + label, [*direct, "--manifest", "changed.json"], code, reason)
            args = [*helper, "check", "changed.json", "--proof", proof, "--object", obj, "--checker", checker]
            test("tool-" + label, args, 1, wrapper)
            if selector:
                test("filter/field-" + label, [*args, "--target", target], 1, wrapper)

        for mode in ("check", "create"):
            output = folder / "new.json"
            extra = ["manifest.json"] if mode == "check" else ["-o", output]
            args = [*helper, mode, *extra, "--proof", proof, "--object", obj]
            valid = [*args, "--checker", checker]
            missing = [*args, "--checker", folder / "missing-checker"]
            test(mode + "-missing", missing, 1, "checker_unavailable")
            assert not output.exists()
            result = test(mode, valid)
            assert result["independentReplay"] is True and {"mode", "certified"}.isdisjoint(result)
            assert emitted == dict(result, independentReplay=False, certified=False, mode="development")
            if mode == "create":
                assert output.read_bytes() == companion
                output.unlink()
            if not selector:
                continue
            prefix = "filter/" + mode + "-"
            matched = test(prefix + "match", [*valid, "--target", target])
            assert matched == result and checks[target + "/" + prefix + "match"] == checks[target + "/" + mode]
            if mode == "create":
                assert output.read_bytes() == companion
                output.unlink()
            test(prefix + "missing", [*missing, "--target", target], 1, "checker_unavailable")
            mismatch = test(prefix + "other", [*valid, "--target", other], 1, "target_mismatch")
            assert (mismatch["requestedTarget"], mismatch["declaredTarget"]) == (other, target)
            for label, flags in [("bare", ["bare-x64"]), ("alias", ["BareX64"]), ("empty", [""]),
                                 ("twice", [target, "--target", target]), ("conflict", [other, "--target", target])]:
                test(prefix + label, [*valid, "--target", *flags], 2, "syntax")
            assert not output.exists()

        # A consistent pair of hashes for a false formula still needs native arithmetic replay.
        for data in (report, doc):
            data["exports"][0]["spec"]["result"] = "x0"
        wrong = json.dumps(report).encode("ascii")
        doc["proofSha256"] = digest(wrong)
        (folder / "wrong.json").write_bytes(wrong)
        (folder / "wrong-v1.json").write_text(json.dumps(doc), encoding="ascii")
        bad = test("witness", [checker, "wrong.json", "--object", "object.bin",
                               "--manifest", "wrong-v1.json"], 1, "spec_mismatch")
        assert (bad["inputs"], bad["expected"], bad["actual"]) == ([-8, -8], -8, 0)
        for mode, flags in [("check", ["wrong-v1.json"]), ("create", ["-o", "absent.json"])]:
            args = [*helper, mode, *flags, "--proof", "wrong.json", "--object", obj, "--checker", checker]
            result = test(mode + "-witness", args, 1, "spec_mismatch")
            assert result == {k: v for k, v in bad.items() if k != "scope"}
            if selector:
                assert test("filter/" + mode + "-witness", [*args, "--target", target], 1, "spec_mismatch") == result
            assert not (folder / "absent.json").exists()
        assert (proof.read_bytes(), obj.read_bytes(), manifest.read_bytes()) == (raw, binary, companion)

    accepted = sum(c["status"] == 0 for c in checks.values())
    return dict(summary=dict(ok=True, accepted=accepted, rejected=len(checks)-accepted, passed=len(checks)),
                compiler=digest(compiler.read_bytes()), checker=digest(checker.read_bytes()),
                nativeOnly=native_only, selector=selector, targets=observations, checks=checks)


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--compiler", type=Path, default=DEFAULT)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--native-only", action="store_true", help="require only the source and compiler")
    group.add_argument("--selector", action="store_true", help="also require the optional check/create filter")
    cli.add_argument("--report", type=Path, help="new JSON record of exact output hashes")
    args = cli.parse_args()
    if not __debug__:
        cli.error("assertions are required")
    if not args.native_only and not TOOL.is_file():
        cli.error("add the matching developer tools or pass --native-only")
    with TemporaryDirectory() as temp:
        audit = run(args.compiler.resolve(strict=True), Path(temp), args.native_only, args.selector)
    if args.report:
        with args.report.open("x", encoding="utf8", newline="\n") as stream:
            json.dump(audit, stream, indent=2)
            stream.write("\n")
    print(json.dumps(audit["summary"]))


if __name__ == "__main__":
    main()
