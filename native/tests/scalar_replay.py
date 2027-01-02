"""Black-box tests for the standalone Gyeol scalar checker. Python is test-only."""
from argparse import ArgumentParser
from copy import deepcopy
from hashlib import sha256
from itertools import product
import json
from math import prod
import os
from pathlib import Path
from random import Random
import struct
from subprocess import run
from tempfile import TemporaryDirectory
import unittest

NATIVE = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"
HOST = "windows-x64" if WINDOWS else "linux-x64"
SUFFIX = ".exe" if WINDOWS else ""
ENV = {"PATH": ""}
if WINDOWS:
    ENV.update({k: os.environ[k] for k in ("SystemRoot", "windir") if k in os.environ})
CHECKER = None
COMPILER = None
LO, HI = -(1 << 63), (1 << 63) - 1
IDENT = "4889f8c3"
FIELDS = ("symbol", "linkSymbol", "arithmetic", "inputRanges", "spec")


def encoded(value):
    return json.dumps(value, separators=(",", ":")).encode("ascii")


def digest(data):
    return sha256(data).hexdigest()


def immediate(v):
    return "48b8" + struct.pack("<q", v).hex() + "c3"


def literal(v):
    return (v,) if 0 <= v <= 65535 else (65536, v)


def fnv(data):
    n = 0xcbf29ce484222325
    for b in data:
        n = ((n ^ b) * 1099511628211) % (1 << 64)
    return f"{n:016x}"


def row(name="ident", axes=((LO, HI),), result="x0", code=IDENT, grid=(2,),
        terms=((-1,),), offset=64, marker="s", symbolic=False):
    """Only the fixture builder knows the intended postfix terms. No checker import."""
    args = [dict(argument=i, min=a, max=b, check="GYEOL_DEBUG header")
            for i, (a, b) in enumerate(axes)]
    cases = prod(grid if grid is not None else [b - a + 1 for a, b in axes])
    spec = dict(result=result, evidence="decoded-x86-64", domain="inputRanges", cases=cases)
    if grid is not None:
        spec["grid"] = list(grid)
    if symbolic:
        assert grid is None
        spec["cases"] = 0
    bound = max(len(code)//2, (128 if len(code)//2 > 65536 else 64) << 10)
    words = [512, bound, HI, bound, 0, 0, 0, 0, (1 << len(axes)) - 1]
    for part in (*axes, (5, 2 if symbolic else int(grid is not None), len(terms)), *terms):
        words.extend(part)
    declaration = fnv(struct.pack("<" + "q" * len(words), *words))
    implementation = fnv(bytes.fromhex(code))
    signature = marker + "i" * (len(axes) + 1)
    return dict(symbol=name, offset=offset, hex=code,
                linkSymbol=f"gyeol_v1_{signature}_{declaration}_{implementation}_{name}",
                inputRanges=args, proof=dict(scope="function", bytes=len(code) // 2),
                arithmetic="bitvector" if symbolic else "polynomial" if grid is not None else "exhaustive",
                spec=spec, performance="unmeasured")


def document(*rows, size=8192):
    return dict(format="ELF64", abi="sysv-amd64", objectBytes=size, exports=list(rows))


def container(doc):
    """Give the arithmetic fixtures valid ELF metadata without invoking the compiler."""
    data = bytearray(doc["objectBytes"])
    sh = len(data) - 6 * 64
    struct.pack_into("<16sHHIQQQIHHHHHH", data, 0, b"\x7fELF\x02\x01\x01",
                     1, 62, 1, 0, 0, sh, 0, 64, 0, 0, 64, 6, 4)
    end = 64
    strings, symbols = bytearray(1), bytearray(24)
    for export in doc["exports"]:
        code = bytes.fromhex(export["hex"])
        off = export["offset"]
        assert end <= off and off % 16 == 0
        data[end:off] = b"\x90" * (off - end)
        data[off:off + len(code)] = code
        end = off + len(code)
        symbols.extend(struct.pack("<IBBHQQ", len(strings), 18, 0, 1, off - 64, len(code)))
        strings.extend(export["linkSymbol"].encode("ascii") + b"\0")
    labels = b"\0.text\0.symtab\0.strtab\0.shstrtab\0.note.GNU-stack\0"
    sym = (end + len(strings) + 7) & ~7
    names = sym + len(symbols)
    assert names + len(labels) < sh  # Leave unrelated padding before the section table.
    data[end:end + len(strings)] = strings
    data[sym:names] = symbols
    data[names:names + len(labels)] = labels

    def section(i, name, kind, flags, start, size, align=1, link=0, info=0, width=0):
        struct.pack_into("<IIQQQQIIQQ", data, sh + i * 64, labels.index(name), kind,
                         flags, 0, start, size, link, info, align, width)

    section(1, b".text", 1, 6, 64, end - 64, 16)
    section(2, b".symtab", 2, 0, sym, len(symbols), 8, 3, 1, 24)
    section(3, b".strtab", 3, 0, end, len(strings))
    section(4, b".shstrtab", 3, 0, names, len(labels))
    section(5, b".note.GNU-stack", 1, 0, names + len(labels), 0)
    return bytes(data)


def manifest(raw, obj):
    doc = json.loads(raw)
    return dict(schema="gyeol.scalar-proof", version=1, format=doc["format"], abi=doc["abi"],
                objectBytes=len(obj), proofSha256=digest(raw), objectSha256=digest(obj),
                exports=[{k: e[k] for k in FIELDS} for e in doc["exports"]])


def launch(args, cwd):
    return run(args, env=ENV, cwd=cwd, capture_output=True, timeout=45)


class Scalar(unittest.TestCase):
    def verify(self, data, reason=None, obj=None, companion=None, work=None, max_bytes=None):
        raw = data if isinstance(data, bytes) else encoded(data)
        args = [CHECKER, "my proof.json"]
        files = {args[-1]: raw}
        if obj is not None:
            args.extend(["--object", "my object.o"])
            files[args[-1]] = obj
        if companion is not None:
            args.extend(["--manifest", "claims.json"])
            files[args[-1]] = companion if isinstance(companion, bytes) else encoded(companion)
        if work is not None:
            args.extend(["--work", str(work)])
        if max_bytes is not None:
            args.extend(["--max-bytes", str(max_bytes)])
        with TemporaryDirectory() as name:
            folder = Path(name)
            for key, blob in files.items():
                (folder / key).write_bytes(blob)
            p = launch(args, folder)
            self.assertEqual(set(f.name for f in folder.iterdir()), set(files))
            for key, blob in files.items():
                self.assertTrue((folder / key).read_bytes() == blob, key)
        self.assertEqual(p.stderr, b"", p.stdout[:200])
        self.assertEqual(p.stdout.count(b"\n"), 1, p.stdout[:200])
        verdict = json.loads(p.stdout)
        self.assertEqual(verdict["scope"], "scalar-arithmetic")
        self.assertIs(verdict["ok"], reason is None, verdict)
        if reason is not None:
            self.assertEqual(verdict["reason"], reason, verdict)
            expected_exit = 2 if reason.startswith("unsupported_") or reason == "spec_budget" else 1
            self.assertEqual(p.returncode, expected_exit)
            self.assertNotIn("exports", verdict)
        else:
            self.assertEqual(p.returncode, 0)
            self.assertEqual(verdict["proofSha256"], digest(raw))
            self.assertIs(verdict["objectCompared"], obj is not None)
            self.assertIs(verdict["manifestCompared"], companion is not None)
            if obj is not None:
                self.assertEqual(verdict["objectSha256"], digest(obj))
            else:
                self.assertNotIn("objectSha256", verdict)
            expected = [dict(symbol=e["symbol"], arithmetic=e["arithmetic"],
                             **{k: e["spec"][k] for k in ("cases", "grid") if k in e["spec"]})
                        for e in json.loads(raw)["exports"]]
            self.assertEqual(verdict["exports"], expected)
        return verdict

    def pinned(self, doc, reason=None):
        raw = encoded(doc)
        obj = container(doc)
        return self.verify(raw, reason, obj, manifest(raw, obj))

    def test_standalone_and_companion(self):
        item = row()
        self.assertEqual(item["linkSymbol"], "gyeol_v1_sii_4c4cd36ba5a32373_da93a4da712ddb7f_ident")
        doc = document(item, row("another", offset=80))
        self.verify(doc)
        self.pinned(doc)
        obj = container(doc)
        self.verify(doc, obj=obj)
        self.verify(doc, "object_mismatch", obj[:-1])
        # Exercise the same leaf byte, final identifier character and terminator.
        key = item["linkSymbol"].encode("ascii")
        terminator = obj.index(key) + len(key)
        for pos in (64, terminator - 1, terminator):
            bad = bytearray(obj)
            bad[pos] ^= 1
            self.verify(doc, "object_mismatch", bad)
        # An unrelated byte is covered only when the caller pins a companion.
        bad = bytearray(obj)
        bad[-6 * 64 - 1] = 1  # Only padding. The first byte now identifies ELF.
        self.verify(doc, obj=bad)
        self.verify(doc, "manifest_mismatch", bad, manifest(encoded(doc), obj))

    def test_file_digests(self):
        raw = encoded(document(row()))
        for n in (0, 1, 7, 32, 55, 56, 57, 63):
            padded = raw + b" " * ((n - len(raw)) % 64)
            self.verify(padded)
        self.verify(raw.replace(b'"format"', b'"f\\u006frmat"').replace(b'"x0"', b'"\\u00780"'))

    def test_json_and_field_types(self):
        for bad in (b"", b"\xff", b"{", b'{"n":0,"n":1}', b'{"x":[{"a":2,"\\u0061":0}]}',
                    b"[][]", b"NaN", b"1.0", b"1e50", b"01", b"-01", b"Infinity",
                    b"9" * 40000, b"[" * 5000 + b"]" * 5000, b'"\x00"', b'"\\uD802"',
                    str(LO - 1).encode(), str(HI + 1).encode()):
            with self.subTest(bad=bad[:30]):
                self.verify(bad, "invalid_json")
        self.verify(b" " * ((4 << 20) + 1), "spec_budget")
        for section, field, value, reason in [
            ("root", "format", "unknown", "unsupported_profile"),
            ("root", "objectBytes", True, "invalid_artifact"),
            ("root", "exports", [], "invalid_artifact"),
            ("root", "unknown", True, "invalid_artifact"),
            ("row", "symbol", "9bad", "invalid_artifact"),
            ("row", "symbol", "gyeol_x", "invalid_artifact"),
            ("row", "symbol", "n__x", "invalid_artifact"),
            ("row", "offset", -1, "invalid_artifact"),
            ("row", "offset", 8190, "invalid_artifact"),
            ("row", "offset", False, "invalid_artifact"),
            ("row", "linkSymbol", "other", "binding_mismatch"),
            ("row", "arithmetic", "unverified", "unsupported_profile"),
            ("row", "spec", {"layout": "u8"}, "unsupported_profile"),
            ("row", "hex", "48 89 f8 c3", "invalid_leaf"),
            ("row", "hex", "4889f8c", "invalid_leaf"),
            ("row", "hex", "4889F8C3", "invalid_leaf"),
            ("row", "hex", 0, "invalid_leaf"),
            ("row", "inputRanges", [], "invalid_range"),
            ("range", "min", False, "invalid_range"),
            ("range", "argument", False, "invalid_range"),
            ("range", "argument", 1, "invalid_range"),
            ("range", "max", HI - 1, "binding_mismatch"),
            ("proof", "maxBytes", 16, "unsupported_profile"),
            ("proof", "futureClaim", True, "unsupported_profile"),
            ("proof", "bytes", 3, "invalid_artifact"),
            ("spec", "evidence", "other", "unsupported_profile"),
            ("spec", "domain", "other", "unsupported_profile"),
            ("spec", "grid", [1], "evidence_mismatch"),
            ("spec", "grid", [True], "evidence_mismatch"),
            ("spec", "cases", True, "evidence_mismatch"),
            ("spec", "cases", 1, "evidence_mismatch"),
            ("spec", "result", "add(x0,0)", "binding_mismatch"),
            ("spec", "result", "x1", "invalid_formula"),
        ]:
            item = row()
            data = document(item)
            sections = dict(root=data, row=item, spec=item["spec"], proof=item["proof"],
                            range=item["inputRanges"][0])
            sections[section][field] = value
            with self.subTest(section=section, key=field, value=value):
                self.verify(data, reason)

    def test_companion_must_match_every_field(self):
        raw = encoded(document(row(), row("next", offset=96)))
        obj = container(json.loads(raw))
        good = manifest(raw, obj)
        self.verify(raw + b"\n", "manifest_mismatch", obj, good)
        self.verify(good, "unsupported_version", obj)
        self.verify(raw, "unsupported_version", obj, {})
        self.verify(raw, "invalid_json", obj, encoded(good).replace(
            b'"version":1', b'"version":1,"ver\\u0073ion":1'))
        for what, value, expected in [
            ("version", True, "unsupported_version"), ("version", 2, "unsupported_version"),
            ("schema", "future", "unsupported_version"), ("extra", 1, "invalid_artifact"),
            ("objectSha256", "0" * 64, "manifest_mismatch"),
            ("proofSha256", good["proofSha256"].upper(), "manifest_mismatch"),
            ("objectBytes", len(obj) + 1, "manifest_mismatch"),
            ("abi", "ms-x64", "manifest_mismatch"),
            ("exports", good["exports"][::-1], "manifest_mismatch"),
            ("exports", good["exports"][:1], "manifest_mismatch"),
        ]:
            self.verify(raw, expected, obj, {**good, what: value})
        for where, key, value, reason in [
            ("claim", "symbol", "other", "manifest_mismatch"),
            ("claim", "linkSymbol", "other", "manifest_mismatch"),
            ("claim", "extra", True, "invalid_artifact"),
            ("interval", "max", HI - 1, "manifest_mismatch"),
            ("spec", "result", "add(x0,0)", "manifest_mismatch"),
            ("spec", "cases", 3, "manifest_mismatch"),
            ("spec", "grid", [3], "manifest_mismatch"),
        ]:
            bad = deepcopy(good)
            last = bad["exports"][1]
            sections = dict(claim=last, interval=last["inputRanges"][0], spec=last["spec"])
            sections[where][key] = value
            self.verify(raw, reason, obj, bad)

    def test_signed_arithmetic_and_word_wrap(self):
        values = [LO, LO + 1, -(1 << 32), -5, -1, 0, 1, 5, 1 << 32, HI]
        for name, op, raw, oracle in (
            ("add", 64, "4801f0", lambda a, b: a + b),
            ("sub", 65, "4829f0", lambda a, b: a - b),
            ("mul", 66, "480fafc6", lambda a, b: a * b),
            ("band", 71, "4821f0", lambda a, b: a & b),
            ("bor", 72, "4809f0", lambda a, b: a | b),
            ("bxor", 73, "4831f0", lambda a, b: a ^ b),
            ("max", 69, "4839f0480f4cc6", max),
            ("min", 68, "4839f0480f4fc6", min),
        ):
            cases = []
            for i, (x, y) in enumerate(product(values, repeat=2)):
                axes = [(x, x), (y, y)]
                result = oracle(x, y)
                word = ((result - LO) % (1 << 64)) + LO
                code = "4889f8" + raw + "c3"
                # Check the reference and recovered computation against separate constants.
                cases.append(row(f"impl{i}", axes, str(word), code, None, (literal(word),), 64 + 32*i))
                ref = row(f"ref{i}", axes, f"{name}(x0,x1)", immediate(word),
                          None, ((-1,), (-2,), (-op,)), 80 + 32*i)
                if result != word:
                    bad = self.verify(document(ref), "spec_domain")
                    self.assertEqual(bad["inputs"], [x, y])
                else:
                    cases.append(ref)
            with self.subTest(op=name):
                self.verify(document(*cases))
        code = "4889f848c7c2010000004801d04829d0c3"
        self.verify(document(row(axes=[(HI, HI)], code=code, grid=None)))
        self.verify(document(row(code=code)))
        err = self.verify(document(row(axes=[(HI, HI)], result="sub(add(x0,1),1)",
                                       grid=None)), "spec_domain")
        self.assertEqual((err["operation"], err["inputs"]), ("add", [HI]))

    def test_literals_and_quotients(self):
        for n in (LO, -(1 << 32), -(1 << 31), -1, 0, 65535, 65536, 1 << 32, HI):
            value = struct.pack("<q", n).hex()
            codes = [immediate(n), "49b9" + value + "4c89c8c3"]
            if -(1 << 31) <= n < 1 << 31:
                codes.append("48c7c0" + value[:8] + "c3")
            for code in codes:
                self.verify(document(row(result=str(n), code=code, grid=[1], terms=(literal(n),))))
        for a, b, quotient, remainder in [
            (-7, 3, -2, -1), (7, -3, -2, 1), (-7, -3, 2, -1),
            (HI, 3, 3074457345618258602, 1), (LO, 3, -3074457345618258602, -2),
            (LO, -1, None, 0), (LO, LO, 1, 0), (HI, LO, 0, HI), (1, 0, None, None),
        ]:
            for op, num, value in [("div", 67, quotient), ("mod", 70, remainder)]:
                item = row("calc", [(a, a), (b, b)], f"{op}(x0,x1)", immediate(value or 0),
                           None, ((-1,), (-2,), (-num,)))
                self.verify(document(item), "spec_domain" if value is None else None)

    def test_prefix_and_expression_limits(self):
        full = "add(-0x8000000000000000,0x7FFFFFFFFFFFFFFF)"
        self.verify(document(row(result=full, code=immediate(-1), grid=[1],
                                 terms=(literal(LO), literal(HI), (-64,)))))
        self.verify(document(row(result="00042", code=immediate(42), grid=[1], terms=((42,),))))
        for value in ("", "x1", "x3", "x5", "x6", "shl(x0,64)", "sar(x0,-1)", "shr(x0,-0)",
                      "sar(x0,add(1,2))", "shl(x0,x0)", "(x0)", "x0+1", "0X1", "-x0", "x0 ", "x0\x00", "-0x",
                      "add(x0)", "add(x0,1,2)", "add(,x0)", "mul(x0, 2)", "01x", "x0)",
                      str(LO - 1), str(HI + 1), "0x8000000000000000", "1" * 10000):
            with self.subTest(text=value[:30]):
                self.verify(document(row(result=value)), "invalid_formula")
        for value in ("x", "x00", "rol(x0,2)", "bad(x0,1)"):
            err = self.verify(document(row(result=value)), "unsupported_formula")
            self.assertEqual(err["formulaOffset"], 0)
        nested = "add(0," * 12 + "x0" + ")" * 12
        self.verify(document(row(result=nested, terms=((0,),)*12 + ((-1,),) + ((-64,),)*12)))
        nested = "add(0," * 48 + "x0" + ")" * 48
        self.verify(document(row(result=nested, terms=((0,),)*48 + ((-1,),) + ((-64,),)*48)))
        for depth in (49, 2048):
            nested = "add(0," * depth + "x0" + ")" * depth
            words = ((0,),)*depth + ((-1,),) + ((-64,),)*depth
            self.verify(document(row(result=nested, terms=words)))
            self.verify(document(row(result=nested[:-1], terms=words)), "invalid_formula")
        expr, terms = "x0", ((-1,),)
        for _ in range(7):
            expr, terms = f"add({expr},{expr})", terms + terms + ((-64,),)
        self.verify(document(row("tree", [(2, 2)], expr, immediate(256), None, terms)))
        extra = terms + ((1,),(-65,))
        result = f"sub({expr},1)"
        self.verify(document(row("tree", [(2, 2)], result, immediate(255), None, extra)))
        self.verify(document(row("tree", [(2, 2)], result, immediate(256), None, extra)),
                    "spec_mismatch")

    def test_register_and_shift_extensions(self):
        # Read the true ABI positions and exercise both upper scratch registers.
        for arity, moved in [(5, "4d89c24c89d0"), (6, "4d89cb4c89d8")]:
            inputs = [(LO, HI)]*arity
            grid = [1]*(arity-1)+[2]
            claim = row("tail", inputs, f"x{arity-1}", moved+"c3", grid, ((-arity,),))
            raw = encoded(document(claim))
            obj = container(document(claim))
            companion = dict(manifest(raw, obj), version=4)
            self.verify(raw, obj=obj, companion=companion)
            self.verify(raw, "unsupported_version", obj, dict(companion, version=3))
            # Missing the final argument must invalidate either the move or the read.
            bad = row("tail", inputs[:-1], code=moved+"c3", grid=grid[:-1])
            self.verify(document(bad), "invalid_leaf")
        # 2**384 exceeds built-in integer types. Check exact unsigned coverage.
        item = row(axes=[(LO, HI)]*6, grid=None)
        item["spec"]["cases"] = 2
        err = self.verify(document(item), "spec_budget")
        self.assertEqual(err["actual"], 1 << 384)
        for op, word, modrm in [("shl", 74, "e0"), ("sar", 75, "f8"), ("shr", 76, "e8")]:
            for count in (0, 1, 7, 32, 63):
                code = "4889f848c1" + modrm + f"{count:02x}c3"
                for symbolic, bounds in [(True, [(LO, HI)]), (False, [(LO+1, LO+7)])]:
                    item = row("shift", bounds, f"{op}(x0,{count})", code, None,
                               ((-1,), (count,), (-word,)), symbolic=symbolic)
                    self.verify(document(item))
                    changed = deepcopy(item)
                    changed["spec"]["result"] = f"{op}(x0,{count ^ 1})"
                    err = self.verify(document(changed), "spec_mismatch")
                    x, = err["inputs"]
                    def expected(n):
                        if op == "shl":
                            return ((x << n) + (1 << 63)) % (1 << 64) - (1 << 63)
                        return x >> n if op == "sar" or n == 0 else (x & ((1 << 64)-1)) >> n
                    self.assertEqual((err["expected"], err["actual"]), (expected(count ^ 1), expected(count)))
        for bad in ("48c1e040", "48c1e0ff", "48c1d003", "4cc1e003", "48d1e0", "48d3e0", "48c1"):
            self.verify(document(row(code="4889f8"+bad+"c3")), "invalid_leaf")

    def test_leaf_and_local_work(self):
        # MOV chains grow code without increasing expression-node counts.
        for size in (65536, 65539, 131071, 131072, 131073):
            # Mix 3-byte moves with one immediate-shift when required by alignment.
            rotations = (size - 1) % 3
            moves = (size - 1 - 4*rotations) // 3
            code = "4889f8"*moves + "48c1e000"*rotations + "c3"
            self.assertEqual(len(code)//2, size)
            item = row(axes=[(0, 1)], code=code, grid=None)
            self.pinned(document(item, size=140000))
        claim = document(row(axes=[(0, 65536)], grid=None))
        self.verify(claim, "spec_budget", work=2)
        self.verify(claim, work=3)
        self.verify(claim, work=HI//65536)
        claim["exports"][0]["spec"]["cases"] = 1
        self.verify(claim, "evidence_mismatch")
        huge = row(axes=[(LO, HI)]*6, grid=None)
        huge["spec"]["cases"] = HI
        err = self.verify(document(huge), "spec_budget", work=HI//65536)
        self.assertEqual(err["actual"], 1 << 384)

    def test_incomplete_arithmetic(self):
        raw = "48c7c6000000004839fe480f4cf74889f0c3"
        for i in range(0, len(raw), 2):
            self.verify(document(row(code=raw[:i])), "invalid_leaf")
        for code in ("c3", IDENT + "c3", "4889f0c3", "4801f8c3", "4889f8480f4cc7c3",
                     "4839ff4889f8c3", "4889f84839f8480f4cf8c3", "4889f84839f8480f4fc7",
                     "48c7c801000000c3", "4cb80000000000000000c3", "4889f8480f00c7c3",
                     "4889f84800c7c3", "4889f84839f8480f4cc0c3"):
            self.verify(document(row(code=code)), "invalid_leaf")

    def test_witness_order_and_last_tuple(self):
        cases = [
            (row("pair", [(0, 3)]*2, "x0", "4889f0c3", None), [1, 0], 1, 0),
            (row("triple", [(0, 1)]*3, "x1", "4889d0c3", None, ((-2,),)), [0, 1, 0], 1, 0),
            (row("last", [(0, 65535)], "min(x0,65534)", IDENT, None,
                 ((-1,), (65534,), (-68,))), [65535], 65534, 65535),
        ]
        for item, inputs, expected, actual in cases:
            err = self.pinned(document(item), "spec_mismatch")
            self.assertEqual((err["inputs"], err["expected"], err["actual"]), (inputs, expected, actual))
        second = row("second", result="0", terms=((0,),), offset=80)
        err = self.pinned(document(row(), second), "spec_mismatch")
        self.assertEqual((err["exportIndex"], err["symbol"], err["inputs"]), (1, "second", [LO]))

    def test_polynomial_grid_uses_both_degrees(self):
        # x + x*(x-1)*(x-2)*(x-3) agrees with x at 0, 1, 2 and 3 only.
        fourth = "4889f84889fe48c7c201000000" + "4829d6480fafc6"*3 + "4801f8c3"
        expr = "add(x0,mul(mul(mul(x0,sub(x0,1)),sub(x0,2)),sub(x0,3)))"
        terms = ((-1,), (-1,)) + tuple(t for n in (1, 2, 3) for t in
                                       ((-1,), (n,), (-65,), (-66,))) + ((-64,),)
        for text, code, words, expected, got in [
            ("x0", fourth, ((-1,),), 4, 28), (expr, IDENT, terms, 28, 4)
        ]:
            item = row("poly", [(0, 256)], text, code, [5], words)
            err = self.pinned(document(item), "spec_mismatch")
            self.assertEqual((err["inputs"], err["expected"], err["actual"]), ([4], expected, got))
            self.pinned(document(row("short", [(0, 1)], text, code, [2], words)))
            item["spec"].update(grid=[4], cases=4)
            self.pinned(document(item), "evidence_mismatch")
        self.pinned(document(row(axes=[(LO, HI)]*3, grid=[2, 1, 1])))
        self.pinned(document(row(axes=[(LO, HI)]*3, grid=[1, 2, 1])), "evidence_mismatch")

    def test_polynomial_bounds(self):
        for text in ("sub(add(x0,1),1)", "mul(x0,x0)", "min(x0,0)", "div(x0,1)"):
            self.verify(document(row(result=text)), "spec_path")
        for code in ("4889f84821f8c3", "4889f84821f84889f8c3"):
            self.verify(document(row(axes=[(0, 1)], code=code)), "spec_path")
        power = "4889f8" + "480fafc0"*65 + "c3"
        self.verify(document(row(code=power)), "spec_budget")
        self.verify(document(row(axes=[(0, 1)], code=power)))
        self.verify(document(row(axes=[(0, 65535)], code=power, grid=[65536])), "spec_mismatch")

    def test_exact_case_diagnostics(self):
        rng = Random(4803)
        examples = [[(0, 65536)], [(LO, HI)], [(LO, HI)]*3, [(0, 65535), (1, 2)],
                    [(LO, -1)], [(LO, 0)], [(-1, HI)], [(LO, HI-1)], [(LO, LO), (LO, HI)]]
        examples.extend([tuple(sorted([rng.randint(LO, HI), rng.randint(LO, HI)]))
                         for _ in range(1+i%3)] for i in range(30))
        for axes in examples:
            item = row(axes=axes, grid=None)
            actual = item["spec"]["cases"]
            item["spec"]["cases"] = 1
            err = self.verify(document(item), "spec_budget", work=2)
            self.assertEqual((err["actual"], err["limit"]), (actual, 65536))

    def test_module_and_node_budgets(self):
        rows = [row("x" + str(i), offset=64 + 16*i) for i in range(256)]
        self.verify(document(*rows))
        self.pinned(document(*rows, size=65536))
        self.verify(document(*rows, row("extra", offset=5000)))
        self.verify(document(row(), row()), "invalid_artifact")
        self.verify(document(row(), row("overlap", offset=67)), "invalid_artifact")
        full = row("last", [(0, 65535)], grid=None, offset=5000)
        self.verify(document(*rows[:255], full))
        self.verify(document(full), work=2)
        err = self.verify(document(rows[0], full), "spec_budget", work=2)
        self.assertEqual((err["actual"], err["limit"]), (65536, 65534))
        for count in (254, 4093, 4094, 5000):
            code = "4889f8" + "4801f8"*count + "c3"
            self.verify(document(row(axes=[(0, 0)], code=code, grid=None), size=16384))
        self.verify(document(row(axes=[(0, 100)], code=code, grid=None), size=16384),
                    "spec_budget", work=1)

    def test_resource_policy(self):
        # Exercise the same full arithmetic proof with different local policies.
        caps = json.loads(launch([CHECKER, "capabilities", "--json"], NATIVE).stdout)
        count = caps["workUnits"] + 1
        rows = [row("z"+str(i),offset=64+16*i) for i in range(count)]
        many = document(*rows, size=64+count*16)
        self.verify(many)
        self.verify(many, work=1)
        rows[-1] = row("invalid", axes=[(7,7)], result="0", grid=None, terms=[(0,)], offset=64+16*count-16)
        self.verify(document(*rows,size=64+count*16), "spec_mismatch", work=count)
        limit = caps["readLimits"]["reportBytes"]
        raw = encoded(document(row())).ljust(limit+1)
        self.verify(raw,"spec_budget")
        self.verify(raw,max_bytes=len(raw))
        self.verify(raw,"spec_budget",max_bytes=len(raw)-1)
        self.verify(b" "*len(raw), "invalid_json", max_bytes=len(raw))
        obj = caps["readLimits"]["objectBytes"]+1
        self.verify(document(row(),size=obj),"spec_budget")
        self.verify(document(row(),size=obj),max_bytes=obj)

    def test_command_syntax(self):
        with TemporaryDirectory() as folder:
            for args in [[], ["--bad"], ["proof", "--object"], ["proof", "--manifest", "m"],
                         ["proof", "--object", "a", "--object", "b"],
                         ["proof", "--work", "1", "--work", "2"],
                         ["proof", "--max-bytes", "1", "--max-bytes", "2"],
                         *[["proof", "--max-bytes", n] for n in ("0","-1","", "3.5",str(HI+1))],
                         *[["proof", "--work", n] for n in ("0", "-1", "12x", str(1 << 47))]]:
                p = launch([CHECKER, *args], folder)
                self.assertEqual(p.returncode, 2)
                self.assertEqual(json.loads(p.stdout)["reason"], "usage")
            p = launch([CHECKER, "missing.json"], folder)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn(b"R019", p.stderr)
            self.assertFalse(p.stdout)
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_real_compiler_round_trip(self):
        source = NATIVE / "tests/scalar_replay.gy"
        expected_cases = [17, 289, 8, 2, 19, 19, 96, 1, 65536, 3]
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.command(["check", source, "--json"], folder)
            for target in ("linux-x64", "windows-x64"):
                self.command(["check", "--export", source, "--json", "--target", target], folder)
                files = {}
                for mode in ("build", "object", "header", "proof"):
                    file = folder / (target + "-" + mode + (".exe" if target == "windows-x64" else ""))
                    self.command([mode, source, "-o", file, "--target", target], folder)
                    files[mode] = file.read_bytes()
                    if mode == "build" and target == HOST:
                        for n in range(-3, 3):
                            p = launch([file, str(n)], folder)
                            self.assertEqual((p.returncode, int(p.stdout), p.stderr),
                                             (0, max(n, 0) + (n + 1)**2, b""))
                raw, obj = files["proof"], files["object"]
                checked = self.verify(raw, obj=obj, companion=manifest(raw, obj))
                self.assertEqual([e["cases"] for e in checked["exports"]], expected_cases)
                self.assertEqual([e["grid"] for e in checked["exports"] if "grid" in e],
                                 [[2, 2, 2], [2], [3]])
                doc = json.loads(raw)
                for e in doc["exports"]:
                    code = bytes.fromhex(e["hex"])
                    self.assertEqual(obj[e["offset"]:e["offset"] + len(code)], code)
                    self.assertIn(code, files["build"])
                    self.assertIn(e["linkSymbol"].encode(), files["header"])
                item = doc["exports"][0]
                self.assertIn("0f4c", item["hex"])
                item["hex"] = item["hex"].replace("0f4c", "0f4f", 1)
                mismatch = self.verify(doc, "spec_mismatch")
                self.assertEqual((mismatch["inputs"], mismatch["expected"], mismatch["actual"]),
                                 ([-8], 0, -8))
                self.verify(doc, "object_mismatch", obj)

    def command(self, args, folder):
        p = launch([COMPILER, 'dev', *args], folder)
        self.assertEqual((p.returncode, p.stderr, json.loads(p.stdout)), (0, b"", {"ok": True, "certified": False, "mode": "development"}))

    def test_compiler_refusals(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / "bad.gy"
            for spec, token, expected in [
                ("range0:0 65535 result:min(x0,65534)", b"return",
                 dict(reason="spec_mismatch", inputs=[65535], expected=65534, actual=65535)),
                ("range0:0 65536 work:2 proof:exhaustive result:x0", b"spec",
                 dict(reason="spec_budget", actual=65537, limit=65536)),
            ]:
                source = (f"// 결 산술\n@spec {{ {spec} }}\nfn cap(n:i64)->i64 {{ return n; }}\n"
                          "fn main(n:i64)->i64 {return cap(n);}\n").encode("utf-8")
                path.write_bytes(source)
                for target in ("linux-x64", "windows-x64"):
                    for mode in ("check", "build", "header", "object", "proof"):
                        exe = mode == "build" and target == "windows-x64"
                        args = (["check", "--export", path, "--json"] if mode == "check"
                                else [mode, path, "-o", folder / ("product.exe" if exe else "product")])
                        p = launch([COMPILER, 'dev', *args, "--target", target], folder)
                        self.assertEqual((p.returncode, p.stderr), (1, b""), p.stdout)
                        diagnostic = json.loads(p.stdout)
                        self.assertEqual(diagnostic["code"], "S324")
                        span = diagnostic["span"]
                        self.assertEqual(source[span["start"]:span["end"]], token)
                        failure = diagnostic["contractFailure"]
                        self.assertEqual({k: failure[k] for k in expected}, expected)
                        self.assertEqual(list(folder.iterdir()), [path])
                        self.assertEqual(path.read_bytes(), source)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled.")
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, default=NATIVE / "build" /
                        ("gyeol.exe" if WINDOWS else "gyeol-linux-x64"))
    parser.add_argument("--checker", type=Path, help="Use an already built checker.")
    args = parser.parse_args()
    COMPILER = args.compiler.resolve()
    with TemporaryDirectory() as tmp:
        if args.checker:
            CHECKER = args.checker.resolve()
        else:
            CHECKER = Path(tmp) / ("gyeol-verify" + SUFFIX)
            source = NATIVE / "verify_scalar.gy"
            for command in (["check", source, "--json"], ["build", source, "-o", CHECKER]):
                result = launch([COMPILER, 'dev', *command], tmp)
                if result.returncode or result.stderr or json.loads(result.stdout) != {"ok": True, "certified": False, "mode": "development"}:
                    raise SystemExit((result.returncode, result.stdout, result.stderr))
        from io import StringIO
        report = StringIO()
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(Scalar)
        result = unittest.TextTestRunner(stream=report, verbosity=2).run(suite)
        if not result.wasSuccessful() or result.skipped or not result.testsRun:
            raise SystemExit(report.getvalue())
        print(json.dumps(dict(ok=True, passed=result.testsRun)))
