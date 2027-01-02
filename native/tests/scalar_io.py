"""Exercise the standalone checker only through its CLI. Requires the standard library."""
from argparse import ArgumentParser
from collections import Counter
from io import StringIO
from itertools import product
import json
from math import prod
import os
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
import unittest

NATIVE = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"
SUFFIX = ".exe" if WINDOWS else ""
ENV = {"PATH": ""}
if WINDOWS:
    ENV.update({key: os.environ[key] for key in ("SystemRoot", "windir") if key in os.environ})
LO = -(1 << 63)
HI = (1 << 63) - 1
COMPILER = CHECKER = None
OBSERVED = Counter()


def execute(args, folder):
    return run(args, cwd=folder, env=ENV, capture_output=True, timeout=45)


def build(source, exe, folder):
    for args in (["check", source, "--json"], ["build", source, "-o", exe]):
        p = execute([COMPILER, 'dev', *args], folder)
        if p.returncode or p.stderr or json.loads(p.stdout) != {"ok": True, "certified": False, "mode": "development"}:
            raise AssertionError((p.returncode, p.stdout, p.stderr))


def encode(doc):
    return json.dumps(doc, separators=(",", ":")).encode("ascii")


def rows(values):
    return b"".join(encode(t) + b"\n" for t in values)


def listed(result="x0", inputs=((0,),)):
    return dict(schema="gyeol.scalar-io", version=1, symbol="calc", coverage="listed",
                result=result, inputs=inputs, cases=len(inputs))


def box(result="x0", intervals=((0, 1),)):
    return dict(schema="gyeol.scalar-io", version=1, symbol="calc", coverage="exhaustive",
                result=result, cases=prod(hi-lo+1 for lo, hi in intervals),
                inputRanges=[dict(argument=i, min=lo, max=hi) for i, (lo, hi) in enumerate(intervals)])


class ScalarIO(unittest.TestCase):
    def check(self, spec, observations=b"", reason=None, opts=()):
        entry = encode(spec) if not isinstance(spec, bytes) else spec
        observed = rows(observations) if not isinstance(observations, bytes) else observations
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            files = {"trusted statement.json": entry, "my results.jsonl": observed}
            for key, data in files.items():
                (folder / key).write_bytes(data)
            p = execute([CHECKER, *files, *opts], folder)
            self.assertEqual({x.name for x in folder.iterdir()}, set(files))
            for key, data in files.items():
                self.assertTrue((folder / key).read_bytes() == data, key)
        self.assertEqual(p.stderr, b"")
        self.assertEqual(p.stdout.count(b"\n"), 1, p.stdout[:300])
        reply = json.loads(p.stdout)
        self.assertEqual(reply["scope"], "scalar-io")
        self.assertIs(reply["ok"], reason is None, reply)
        if reason:
            self.assertEqual(reply["reason"], reason)
            expected = 2 if reason.startswith("unsupported_") or reason == "spec_budget" else 1
            self.assertEqual(p.returncode, expected)
            self.assertNotIn("cases", reply)
        else:
            d = json.loads(entry)
            size = len(d["inputs"][0]) if d["coverage"] == "listed" else len(d["inputRanges"])
            self.assertEqual(p.returncode, 0)
            self.assertEqual(reply, dict(ok=True, scope="scalar-io", symbol=d["symbol"],
                                         coverage=d["coverage"], arity=size, cases=d["cases"]))
        OBSERVED[reason or "accepted"] += 1
        return reply

    def test_generated_records_and_wrong_program(self):
        source = NATIVE / "examples/scalar_io.gy"
        spec = (NATIVE / "examples/scalar_io.json").read_bytes()
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            exe = folder / ("gap" + SUFFIX)
            build(source, exe, folder)
            p = execute([exe], folder)
            self.assertEqual((p.returncode, p.stderr), (0, b""))
            self.assertEqual([json.loads(line) for line in p.stdout.splitlines()],
                             [[a, b, abs(a-b)] for b in range(-5, 6) for a in range(-7, 8)])
            self.check(spec, p.stdout)
            changed = folder / "wrong.gy"
            data = source.read_bytes()
            self.assertEqual(data.count(b"return max(delta,-delta);"), 1)
            changed.write_bytes(data.replace(b"return max(delta,-delta);", b"return max(delta,-delta)+1;"))
            exe = folder / ("wrong" + SUFFIX)
            build(changed, exe, folder)
            bad = execute([exe], folder)
            self.assertEqual((bad.returncode, bad.stderr), (0, b""))
            err = self.check(spec, bad.stdout, "spec_mismatch")
            self.assertEqual((err["recordIndex"], err["inputs"], err["expected"], err["actual"]),
                             (0, [-7, -5], 2, 3))

    def test_division_and_remainder(self):
        args = [(-7, 3), (7, -3), (-7, -3), (LO, 3), (HI, -3), (LO, LO), (HI, LO)]
        q = [-2, -2, 2, -3074457345618258602, -3074457345618258602, 1, 0]
        r = [-1, 1, -1, -2, 1, 0, HI]
        for op, values in [("div", q), ("mod", r)]:
            spec = listed(f"{op}(x0,x1)", args)
            self.check(spec, [(*p, v) for p, v in zip(args, values)])
        self.check(listed("mod(x0,-1)", [(LO,)]), [(LO, 0)])

    def test_signed_operations(self):
        points = list(product([LO, -5, 0, 1, HI], repeat=2))
        for op, f in [("min", min), ("max", max), ("band", int.__and__),
                      ("bor", int.__or__), ("bxor", int.__xor__)]:
            self.check(listed(f"{op}(x0,x1)", points), [(x, y, f(x, y)) for x, y in points])
        values = [LO, LO+1, -(1 << 53)-1, -1, 0, 1, (1 << 53)+1, HI]
        self.check(listed("x0", [(v,) for v in values]), [(v, v) for v in values])
        self.check(listed("add(-0x8000000000000000,0x7FFFFFFFFFFFFFFF)"), [(0, -1)])
        self.check(listed("sub(00042,0x0F)"), [(0, 27)])
        self.check(listed("mul(x0,x1)", [(-3037000499, -3037000499), (LO, 1)]),
                   [(-3037000499, -3037000499, 9223372030926249001), (LO, 1, LO)])

    def test_domain_errors_and_cancellation(self):
        for x, y, expr, op in [
            (HI, 1, "sub(add(x0,x1),x1)", "add"), (LO, -1, "add(x0,x1)", "add"),
            (LO, 1, "sub(x0,x1)", "sub"), (HI, -1, "sub(x0,x1)", "sub"),
            (-1, LO, "mul(x0,x1)", "mul"), (LO, 2, "mul(x0,x1)", "mul"),
            (HI, -2, "mul(x0,x1)", "mul"), (-3037000500, -3037000500, "mul(x0,x1)", "mul"),
            (LO, -1, "div(x0,x1)", "div"), (0, 0, "div(x0,x1)", "div"),
            (2, 0, "mod(x0,x1)", "mod"),
        ]:
            with self.subTest(x=x, y=y, expr=expr):
                e = self.check(listed(expr, [(x, y)]), [(x, y, 0)], "spec_domain")
                self.assertEqual((e["operation"], e["inputs"]), (op, [x, y]))
        e = self.check(box("div(10,x0)", [(-1, 1)]), [(-1, -10), (0, 0), (1, 10)], "spec_domain")
        self.assertEqual((e["recordIndex"], e["inputs"]), (1, [0]))

    def test_full_cartesian_order_even_when_unused(self):
        intervals = [(-2, -1), (4, 6), (8, 9)]
        spec = box("add(x0,mul(x2,2))", intervals)
        values = [[a, b, c, a+2*c] for c in range(8, 10) for b in range(4, 7) for a in range(-2, 0)]
        self.check(spec, values)
        for i in (0, 5, 10):
            bad = values.copy()
            bad[i] = bad[i+1]
            err = self.check(spec, bad, "input_mismatch")
            self.assertEqual((err["recordIndex"], err["expectedInputs"]), (i, values[i][:3]))
        ignored = box("7", [(1, 2), (0, 1)])
        self.check(ignored, [(1, 0, 7), (2, 0, 7), (1, 1, 7), (2, 1, 7)])
        self.check(ignored, [(1, 0, 7), (1, 1, 7), (2, 0, 7), (2, 1, 7)], "input_mismatch")

    def test_listed_order_and_complete_count(self):
        spec = listed("x0", [(HI,), (LO,), (2,)])
        self.check(spec, [(HI, HI), (LO, LO), (2, 2)])
        self.check(spec, [(LO, LO), (HI, HI), (2, 2)], "input_mismatch")
        self.check(listed("x0", [(1,), (1,)]), reason="duplicate_input")
        self.check(encode(listed("x0", [(1,), (0,)])).replace(b"[1]", b"[-0]"),
                   reason="duplicate_input")
        for points in ([], [[]], [[0], [0, 1]], [[False]], [1], [HI], [[["x"]]]):
            self.check(listed("x0", points), reason="invalid_statement")
        self.check(dict(spec, cases=2), reason="case_count")
        self.check(dict(box(), cases=-1), reason="case_count")

    def test_listed_agreement_does_not_establish_other_inputs(self):
        # Zero is correct at x=0 and x=1. At x=2 the reference returns 2.
        expr = "mul(x0,sub(x0,1))"
        subset = listed(expr, [(0,), (1,)])
        reply = self.check(subset, [(0, 0), (1, 0)])
        self.assertEqual(reply["coverage"], "listed")
        self.check(dict(subset, coverage="polynomial"), [(0, 0), (1, 0)], "unsupported_profile")
        larger = box(expr, [(0, 2)])
        self.check(larger, [(0, 0), (1, 0)], "missing_record")
        e = self.check(larger, [(0, 0), (1, 0), (2, 0)], "spec_mismatch")
        self.assertEqual((e["inputs"], e["expected"], e["actual"]), ([2], 2, 0))

    def test_no_partial_success(self):
        self.check(box(), b"", "missing_record")
        missing = self.check(box(), [(0, 0)], "missing_record")
        self.assertEqual((missing["expectedCases"], missing["expectedInputs"]), (2, [1]))
        extra = self.check(box(), [(0, 0), (1, 1), (1, 1)], "extra_record")
        self.assertEqual((extra["recordIndex"], extra["expectedCases"]), (2, 2))
        self.check(box(), b"[0,0]\n[1,1]\n\n", "extra_record")
        err = self.check(box(), b"[0,0]\r\n[1,2]\r\n", "spec_mismatch")
        self.assertEqual((err["recordIndex"], err["byteOffset"], err["inputs"]), (1, 7, [1]))

    def test_decimal_rows_and_positions(self):
        self.check(box(), b" [ -0,\t0 ] \r\n\t[1, 1] ")
        for raw in (b"[]", b"[0]", b"[0,0,0]", b"[0,true]", b"0,0", b"[0,0] [1,1]",
                    b"[+0,0]", b"[0,0.0]", b"[0,-]", b"[0,1e0]", b"[0,00]", b"[0,-00]",
                    b"[0,0x0]", b'[0,"0"]', b"[0,[0]]", b"[0,0]\r", b"[\n0,0]", b"\n",
                    b"[0,0]\x00", b"\xff", b"\xef\xbb\xbf[0,0]", b"[0,9223372036854775808]"):
            with self.subTest(raw=raw):
                e = self.check(listed(), raw, "invalid_record")
                self.assertEqual(e["recordIndex"], 0)
                self.assertTrue(0 <= e["byteOffset"] <= len(raw))
        e = self.check(box(), b"[0,0]\n[1,+1]\n", "invalid_record")
        self.assertEqual((e["recordIndex"], e["byteOffset"]), (1, 9))

    def test_closed_schema_and_integer_tokens(self):
        good = encode(box())
        self.check(good.replace(b'"result"', b'"res\\u0075lt"'), [(0, 0), (1, 1)])
        for raw in [b"", b"[", b"{}{}", b"\xff", b"[1e0]", b"[1.1]", b"["*9+b"]"*9,
                    str(HI+1).encode(), str(LO-1).encode(),
                    good.replace(b'"version":1', b'"version":1,"v\\u0065rsion":2'),
                    good.replace(b'"min":0', b'"min":0,"min":0'),
                    good.replace(b'"cases":2', b'"cases":02')]:
            self.check(raw, reason="invalid_json")
        for wrong in [dict(box(), schema="gyeol.scalar-proof"), dict(box(), version=True),
                      dict(box(), version=2), {"result": "x0"}]:
            self.check(wrong, reason="unsupported_version")
        for scheme in ("sampled", "polynomial", "unverified"):
            self.check(dict(box(), coverage=scheme), reason="unsupported_profile")
        for patch in [dict(symbol="gyeol_x"), dict(symbol="a__b"), dict(symbol="_abc"),
                      dict(symbol='f"'), dict(cases=True), dict(inputRanges=[]), dict(target="other"),
                      dict(inputs=[[0]]), dict(grid=[2]), dict(result=1)]:
            self.check(dict(box(), **patch), reason="invalid_statement")
        for key, value, reason in [("argument", 1, "invalid_range"), ("min", 4, "invalid_range"),
                                   ("min", False, "invalid_statement"), ("extra", 0, "invalid_statement")]:
            bad = box()
            bad["inputRanges"][0][key] = value
            self.check(bad, reason=reason)

    def test_formula_language_and_budgets(self):
        for value in ("", "x1", "x3", "x" + "9"*100, "(x0)", "x0+1", "0X1", "x0 ", "x0\x00", "-0x", "add(x0)",
                      "add(x0,,1)", "add(x0,1,2)", "mul(x0, 2)", str(LO-1), str(HI+1),
                      "0x8000000000000000", "-0x8000000000000001"):
            self.check(listed(value), reason="invalid_formula")
        for value in ("x00", "shl(x0,2)", "eq(x0,1)", "other(x0,1)"):
            self.check(listed(value), reason="unsupported_formula")
        nested = "add(1,"*4096 + "x0" + ")"*4096
        self.check(listed(nested), [(0, 4096)])
        self.check(listed(nested[:-1]), reason="invalid_formula")
        self.check(listed(nested, [(x,) for x in range(8)]), reason="spec_budget", opts=("--work", "1"))
        self.check(listed(nested, [(x,) for x in range(8)]), [(x, x+4096) for x in range(8)],
                   opts=("--work", "2"))

    def test_statement_sized_inputs(self):
        width = 129
        a, b = list(range(width)), list(reversed(range(width)))
        result = "sub(x128,x10)"
        self.check(listed(result, [a, b]), [a+[118], b+[-118]])
        self.check(listed(result, [a, a]), reason="duplicate_input")
        self.check(listed("x129", [a]), reason="invalid_formula")
        bad = b.copy()
        bad[-1] += 1
        err = self.check(listed(result, [a, b]), [a+[118], bad+[-118]], "input_mismatch")
        self.assertEqual((err["inputs"], err["expectedInputs"]), (bad, b))
        spec = box(result, [(-2, -1)] + [(7, 7)]*(width-2) + [(9, 10)])
        self.check(spec, [[x] + [7]*(width-2) + [y, y-7] for y in (9, 10) for x in (-2, -1)])

    def test_dynamic_work_and_bytes(self):
        count = 65537
        spec = box(intervals=[(0, count-1)])
        data = rows((x, x) for x in range(count))
        self.check(spec, data)
        denied = self.check(spec, data, "spec_budget", ("--work", "3"))
        self.assertEqual((denied["actual"], denied["limit"]), (count, count-1))
        self.check(spec, data, opts=("--work", "4", "--max-bytes", str(len(data))))
        self.check(spec, data, "spec_budget", ("--max-bytes", str(len(data)-1)))
        self.check(spec, data, "spec_budget", ("--max-bytes", str(len(encode(spec))-1)))
        last = self.check(spec, data[:-7] + b"65535]\n", "spec_mismatch")
        self.assertEqual(last["recordIndex"], count-1)
        self.check(listed(inputs=[(x,) for x in range(count)]), data)
        self.check(listed(inputs=[(x,) for x in range(count)]), data, "spec_budget", ("--work", "3"))
        padded = b" " * (4 << 20) + encode(listed())
        large = b" " * (8 << 20) + b"[0,0]"
        self.check(padded, large, opts=("--max-bytes", str(len(large))))

    def test_65536_and_final_witness(self):
        spec = box("min(x0,65534)", [(0, 65535)])
        correct = rows((x, min(x, 65534)) for x in range(65536))
        self.check(spec, correct)
        err = self.check(spec, correct[:-7] + b"65535]\n", "spec_mismatch")
        self.assertEqual((err["recordIndex"], err["inputs"], err["expected"], err["actual"]),
                         (65535, [65535], 65534, 65535))
        self.check(box("x0", [(HI-65535, HI)]), ((x, x) for x in range(HI-65535, HI+1)))

    def test_oversized_domains(self):
        for axes in [[(0, 65536)], [(LO, -1)], [(LO, 0)], [(LO, HI)], [(LO, HI)]*3, [(LO, HI)]*11,
                     [(1, 256), (-1, 254), (0, 1)], [(LO, LO), (-4, HI)], [(HI, HI), (LO, 0)]]:
            d = box(intervals=axes)
            actual = d["cases"]
            d["cases"] = 1
            err = self.check(d, reason="spec_budget", opts=("--work", str(2+len(axes))))
            self.assertEqual((err["actual"], err["limit"]), (actual, 65536))
        self.check(b" " * ((4 << 20)+1), reason="spec_budget")
        self.check(box(), b" " * ((8 << 20)+1), "spec_budget")

    def test_usage(self):
        with TemporaryDirectory() as folder:
            help_text = execute([CHECKER, "--help"], folder)
            self.assertEqual(help_text.returncode, 0)
            self.assertIn(b"OBSERVATIONS.jsonl", help_text.stdout)
            example = help_text.stdout.splitlines()
            self.check(example[-3], example[-1])
            for args in ([], ["statement"], ["a", "b", "c"], ["--other", "rows"],
                         ["a", "b", "--max-bytes", "0"], ["a", "b", "--work", str(HI//65536 + 1)],
                         ["a", "b", "--work", "1", "--work", "2"], ["a", "b", "--work", "-1"],
                         ["a", "b", "--max-bytes", str(HI+1)], ["a", "b", "--other", "1"]):
                p = execute([CHECKER, *args], folder)
                self.assertEqual((p.returncode, json.loads(p.stdout)["reason"]), (2, "usage"))
            self.assertEqual(list(Path(folder).iterdir()), [])


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled.")
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path,
                        default=NATIVE / "build" / ("gyeol.exe" if WINDOWS else "gyeol-linux-x64"))
    parser.add_argument("--checker", type=Path)
    cli = parser.parse_args()
    COMPILER = cli.compiler.resolve()
    with TemporaryDirectory() as folder:
        if cli.checker:
            CHECKER = cli.checker.resolve()
        else:
            CHECKER = Path(folder) / ("gyeol-recheck" + SUFFIX)
            build(NATIVE / "recheck_scalar.gy", CHECKER, folder)
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(ScalarIO)
        details = StringIO()
        result = unittest.TextTestRunner(stream=details, verbosity=2).run(suite)
        if not result.wasSuccessful() or result.skipped or not result.testsRun:
            raise SystemExit(details.getvalue())
        print(json.dumps(dict(OBSERVED, passed=result.testsRun), sort_keys=True))
