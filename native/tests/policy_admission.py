"""Check native admission and require issuer refusal before publication."""
from __future__ import annotations
import argparse
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

if not __debug__:
    raise RuntimeError("enable assertions")
ROOT = Path(__file__).resolve().parents[1]
HOST = "windows-x64" if os.name == "nt" else "linux-x64"
PEER = "linux-x64" if os.name == "nt" else "windows-x64"
BILL = "cb15d7906581421d99e7d29471679c789c05b869b88f09bbb309cd5f63c0037b"


def encode(value):
    return json.dumps(value, separators=(",", ":")).encode("ascii")


def declaration(expression, bounds, axes=None):
    # Synthetic declarations, independent of the source parser and compiler.
    size, count, literals = bounds
    budget = dict(maxBytes=size, maxInstructions=count, maxLiterals=literals,
                  maxBranches=0, maxRodataBytes=0, branchless=True)
    f = dict(name="main", ranges=axes or [[-7, 19]], result=expression,
             calls=[], proof="exhaustive", nmh="data", budget=budget)
    return dict(schema="gyeol.project", version=1, revision=3, project="daily_delta",
                profile="closed-i64-v1", targets=[HOST], constants=[], functions=[f],
                nmh=dict(mode="data", suite="grammar-v1", holdoutFamilies=2))


def campaign(compiler, tmp):
    rows = []
    tool = tmp/"trusted"
    policy = tmp/"candidate.json"

    def issue(label, raw, expected=None, pin=None):
        path = tmp/label
        policy.write_bytes(raw)
        digest = pin or sha256(raw).hexdigest()
        cmd = [sys.executable, "-IBS", ROOT/"bootstrap/certify.py", "--compiler", compiler,
               "--policy", policy, "--approve-sha256", digest, "--out", path]
        before = set(tmp.iterdir())
        p = subprocess.run(cmd, cwd=tmp, input=b"", capture_output=True, timeout=180)
        assert not p.stderr and raw == policy.read_bytes(), (label, p)
        answer = json.loads(p.stdout)
        if expected:
            assert p.returncode == 2 and answer["ok"] is False and answer["certified"] is False, (label,p)
            assert answer["reason"] == "policy_rejected" and answer["cause"]["reason"] == expected, (label,p)
            assert before == set(tmp.iterdir()) and not path.exists()
        else:
            assert not p.returncode and label == tool.name and pin == BILL, (label, p)
            assert json.loads((path/"installation.json").read_bytes()) == answer
            assert answer["policySha256"] == digest and answer["policyVersion"] == 1
            assert answer["dependencyModel"] == "legacy-unique-numeric"
        rows.append((label, "issuer", p.returncode, expected or "ok"))

    original = (ROOT/"examples/certified-bill/gyeol.policy.json").read_bytes()
    issue(tool.name, original, pin=BILL)
    verifier = tool/("gyeol-verify.exe" if os.name=="nt" else "gyeol-verify")
    raw = json.loads(original)
    issue("truncated", original[:-4], "invalid_json")
    issue("pin", original+b" ", "policy_unapproved", BILL)
    issue("target", encode(dict(raw, targets=[PEER])), "target_not_approved")
    issue("schema", b"{}", "invalid_artifact")
    weakened = deepcopy(raw)
    weakened["functions"][-1]["budget"]["maxInstructions"] *= 100
    issue("loose", encode(weakened), "budget_unacceptable")
    issue("missing-family", encode(dict(raw,nmh=dict(raw["nmh"],holdoutFamilies=1))), "nmh_required")
    issue("version", encode(dict(raw, version=2)), "unsupported_profile")
    issue("named", encode(dict(declaration("mul(x0,const(PRICE))",(48,16,3)),
                               version=2,profile="closed-i64-v2")), "invalid_formula")

    def admit(label, data, reason=None, field=None):
        blob = data if isinstance(data, bytes) else encode(data)
        p = subprocess.run([verifier,"--project-policy",HOST],cwd=tmp,input=blob,capture_output=True,timeout=30)
        assert not p.stderr, (label,p)
        if reason:
            assert p.returncode in (1,2), (label,p)
            result = json.loads(p.stdout)
            assert result["ok"] is False and result["certified"] is False and result["reason"] == reason, (label,result)
            if field:
                assert "main.budget."+field in result["message"], (label,result)
        else:
            expected = f"gyeol.project-policy/1 {HOST} {sha256(blob).hexdigest()}"
            assert p.returncode == 0 and p.stdout.decode().splitlines() == [expected], (label,p)
        rows.append((label, "policy", p.returncode, reason or "ok"))

    # Independent hand-calculated boundaries for one, three and 29 postfix
    # terms. The longer expression reaches the absolute installation ceilings.
    for label, expr, limits in [("identity", "x0", (32, 16, 2)),
                                ("sum", "add(x0,x0)", (64, 32, 3)),
                                ("long", "add(" * 14 + "x0" + ",x0)" * 14, (256, 64, 16))]:
        case = declaration(expr, limits)
        admit(label + "-at-limit", case)
        for key in ("maxBytes", "maxInstructions", "maxLiterals"):
            changed = deepcopy(case)
            changed["functions"][0]["budget"][key] += 1
            admit(label + "-over-" + key, changed, "budget_unacceptable", key)
    minimal = declaration("x0", (1, 1, 0))
    admit("minimum-declarations-only", minimal)
    for key, value in (("maxBytes", 0), ("maxInstructions", 0), ("maxLiterals", -1),
                       ("maxBranches", 1), ("maxRodataBytes", 1), ("branchless", False)):
        changed = deepcopy(minimal)
        changed["functions"][0]["budget"][key] = value
        admit("bad-" + key, changed, "budget_unacceptable", key)
    admit("boolean-as-number", declaration("x0", (True, 1, 0)), "invalid_artifact")
    admit("duplicate-key", b'{"version":1,' + encode(minimal)[1:], "invalid_json")
    admit("extra-field", dict(minimal, unknown=True), "invalid_artifact")
    admit("unknown-profile", dict(minimal, profile="unknown"), "unsupported_profile")
    admit("no-target", dict(minimal, targets=[]), "target_not_approved")
    admit("byte-cap", encode(minimal).ljust(65536))
    admit("byte-cap-plus-one", encode(minimal).ljust(65537), "spec_budget")
    large = declaration("sub(x0,x1)", (64, 32, 3), [[-128, 127], [0, 255]])
    admit("volume-cap", large)
    large["functions"][0]["ranges"][1][1] += 1
    admit("volume-over", large, "spec_budget")

    return rows


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--compiler",type=Path,required=True)
    args = p.parse_args()
    with TemporaryDirectory(prefix="issuer-preflight-") as d:
        cases = campaign(args.compiler.resolve(strict=True), Path(d))
    print(json.dumps(dict(ok=True, host=HOST, tests=len(cases), cases=cases)))
