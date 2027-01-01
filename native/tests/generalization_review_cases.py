"""CLI regression cases for generalization_review.py, using disposable Git history."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def run():
    here = Path(__file__).resolve()
    passed = 0

    def check(condition, detail):
        nonlocal passed
        if not condition:
            raise AssertionError(detail)
        passed += 1

    with TemporaryDirectory(prefix="generalization-") as folder:
        root = Path(folder)
        script = root / "native/tests/generalization_review.py"

        def write(path, body):
            file = root / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(body.encode())

        def git(*args):
            return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True).stdout.decode().strip()

        def save():
            git("add", "native", ".github", ":(exclude)native/tests/generalization_review.py")
            git("-c", "user.name=Review fixture", "-c", "user.email=review@example.invalid", "commit", "-qm", "fixture")
            return git("rev-parse", "HEAD")

        def cli(status, target, tip="HEAD"):
            result = subprocess.run([sys.executable, "-I", "-B", "-S", script, "--base", target, "--head", tip],
                                    cwd=root, capture_output=True)
            check(result.returncode == status and not result.stderr, (result.stdout, result.stderr))
            report = json.loads(result.stdout)
            check(report["ok"] == (status == 0), report)
            return report

        git("init", "-q")
        (root / ".github").mkdir()
        source = "native/src/schedule.gy"
        initial = "const WORD = 512;\nfn old(arity:i64)->bool { return arity == 3; }\n"
        write(source, initial)
        write("native/bench/cases.py", "SEED = 0xDEAD_BEEF\nSHAPES = [(7, 512)]\nINVALID = ('0X_', '0b_', '0x1g')\n")
        write("native/tests/fixture.gy", 'const Y=310031; // 988831\n')
        base = save()
        # Invoke the actual entry point, with no tracked copy in the fixture corpus.
        script.write_bytes(here.with_name(script.name).read_bytes())
        # Target advances separately. Its changes must stay out of the PR.
        write(source, initial + "const TARGET_ONLY = 310031;\n")
        git("-c", "user.name=Review fixture", "-c", "user.email=review@example.invalid", "commit", "-qam", "target")
        target = git("rev-parse", "HEAD")
        git("switch", "-qc", "topic", base)
        safe = initial + """// arity == 8 and 0xDEADBEEF
fn variable(arity:i64, i:i64)->bool {
    let bit=0; let other=1; let half=WORD/2;
    let y=scalar_load(K_F64,512); let q=n+512;
    if h.slot == s && flags == 1 { return false; }
    let displaced=512; let unused=988831;
    let slot=i; let search_profile=dynamic(i);
    if transform(width) == 512 { return false; }
    return i < arity;
}
"""
        write(source, safe)
        write("native/tests/more.py", 'ID = "fixture_WXYZ"\nB = 0b1101_0011\n# ignored = 988831\n')
        write("native/host/linux.gya",
              '>usage --seed 310031 arity==5\nbytes @6 profile=310031\n'
              'text @587 Gyeol\\20--seed\\20310031\\20profile==512\\00\n'
              'text\t@7\t--seed 310031 arity==5\n')
        write("native/tests/seed.c", "unsigned long long k = 0x3ff5dULL;\n")
        clean = save()
        report = cli(0, target)
        check(report["base"] == base and not report["warnings"], report)
        check(report["changedProductFiles"] == ["native/host/linux.gya", source], report)
        injected = safe + """fn narrow(n:i64, arity:i64)->bool {
    if n == 512 || n == 7 { return true; }
    if width == 512 { return true; }
    if width == (512) { return true; }
    if (width) == 512 { return true; }
    if ((512)) == ((width)) { return true; }
    let slot = 3;
    let search_profile = 3;
    let active_slot:i64 = (3);
    if (profile_type(i)) { return true; }
    if arity ==
       4 { return true; }
    return false;
}
const K = 3735928559;
const MAGIC = 261981;
const SEED = 512;
const P = 211;
const NAME = "fixture_WXYZ";
const Q = 310031;
"""
        write(source, injected)
        write("native/bench/cases.py", "SHAPES = [(7, 512)]\n")
        write("native/verify_scalar.gy", 'const SV_INPUTS = 3;\nfn fixed()->bool { return input[2] == 0; }\n')
        write("native/host/linux.gya",
              "# 310031\n  imm rax 310031\ntext @8 fixture_WXYZ\\00\n"
              "bytes @9 fixture_WXYZ\n>fixture_WXYZ\n")
        write("native/recheck_scalar.gy", 'fn use(p:str)->bool { return profile == "fast"; }\n')
        # A dirty worktree must not replace the selected committed tip.
        cli(0, target, clean)
        tip = save()
        report = cli(1, target, tip)
        warnings = report["warnings"]
        check(report["missing"] == len(warnings) == 5, report)
        check({w["path"] for w in warnings} ==
              {source, "native/host/linux.gya", "native/verify_scalar.gy", "native/recheck_scalar.gy"}, report)
        matches = [m for w in warnings if w["path"] == source for site in w["sites"] for m in site.get("matches", [])]
        check({m["value"] for m in matches} == {"512", "7", "3735928559", "211", "fixture_WXYZ", "310031", "261981"}, matches)
        check({m["why"] for m in matches} == {"seed", "size", "new-to-product"}, matches)
        check(any(m["witness"].startswith("base:native/bench/") for m in matches), matches)
        check(any(m["witness"].startswith("head:native/tests/more.py") for m in matches), matches)
        by_rule = {(w["path"], w["rule"]): w["sites"] for w in warnings}
        literal_sites = by_rule[source, "fixture-literal"]
        fixed_sites = by_rule[source, "fixed-input-or-profile"]
        for fragment in ("width == 512", "width == (512)", "(width) == 512", "((512)) == ((width))"):
            line = injected[:injected.index("if "+fragment)].count("\n")+1
            check(any(site["line"] == line and site["matches"][0]["why"] == "size"
                      for site in literal_sites), (fragment, literal_sites))
        for fragment in ("let slot = 3", "let search_profile = 3", "let active_slot", "if (profile_type"):
            line = injected[:injected.index(fragment)].count("\n")+1
            check(any(site["line"] == line for site in fixed_sites), (fragment, fixed_sites))
        asm = by_rule["native/host/linux.gya", "fixture-literal"]
        check([(s["line"], s["matches"][0]["value"]) for s in asm] ==
              [(2, "310031"), (3, "fixture_WXYZ"), (4, "fixture_WXYZ"), (5, "fixture_WXYZ")], asm)
        check(any(len(w["sites"]) > 1 for w in warnings), warnings)
        reviews = [dict(path=w["path"], id=w["id"], reason="Simulated reason for a disposable fixture only.")
                   for w in warnings]

        def submit(entries, status):
            write(report["records"], json.dumps(entries))
            return cli(status, target, save())

        check(submit(reviews[:-1], 1)["missing"] == 1, "a sibling group was silently excused")
        submit([dict(reviews[0], reason=" ")], 2)
        submit([dict(reviews[0], reason="01234567890123456789")], 2)
        submit([dict(reviews[0], path="native/src/unrelated.gy")], 2)
        submit(reviews + reviews[:1], 2)
        # Each duplicate would otherwise be hidden by a valid last value.
        for key in ("path", "id", "reason"):
            duplicate = json.dumps(reviews).replace("[{", '[{"'+key+'":"ignored",', 1)
            write(report["records"], duplicate)
            rejected = cli(2, target, save())
            check(rejected["error"] == "duplicate review key: "+key, rejected)
        documented = submit(reviews, 0)
        check(len(documented["warnings"]) == len(warnings) and
              all(w["reason"] for w in documented["warnings"]), documented)
        # Same predicate, line, and witnesses, different branch behavior.
        write(source, injected.replace("if width == 512 { return true;", "if width == 512 { return false;"))
        body = cli(2, target, save())
        check("unmatched" in body["error"], body)
        for first, second in zip(warnings, body["warnings"]):
            changed = first["path"] == source
            check(first["sites"] == second["sites"] and
                  (first["sourceBlob"] != second["sourceBlob"]) == changed and
                  (first["id"] != second["id"]) == changed, (first, second))
        write(source, injected + "const EXTRA_SLOT = 9;\n")
        stale = cli(2, target, save())
        check("unmatched" in stale["error"] and stale["missing"] > 0, stale)
        cli(2, "no-such-base-for-this-fixture")
        cli(2, tip, tip)
        cli(2, tip, base)
    print(json.dumps(dict(ok=True, passed=passed)))
    return 0
