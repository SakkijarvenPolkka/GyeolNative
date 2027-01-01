"""Independently bind arithmetic evidence to two separately built executable files.

Use a real hosted .gy program with standalone i64 exports. The first positional
argument supplies the source. There is no registered product or per-app answer.
Emit evidence to a NEW directory. Nothing in the directory is executed.
"""
import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import struct
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = sys.platform == "win32"
COMPILER = ROOT/"build"/("gyeol.exe" if WINDOWS else "gyeol-linux-x64")


def digest(data):
    return sha256(data).hexdigest()


def write(path, content):
    with path.open("xb") as f:
        f.write(content)


def encoded(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def examine(directory, source, cc, verify, target):
    directory.mkdir()
    write(directory/"main.gy", source.read_bytes())
    log = []

    def invoke(key, cmd, rc=0, reason=None):
        now = time.monotonic()
        result = subprocess.run(list(map(str, cmd)), cwd=directory, capture_output=True,
                                stdin=subprocess.DEVNULL, timeout=70)
        log.append(dict(key=key, exit=result.returncode, elapsed=time.monotonic()-now,
                        stdout=digest(result.stdout), stderr=digest(result.stderr)))
        write(directory/(key+".out"), result.stdout)
        write(directory/(key+".err"), result.stderr)
        assert result.returncode == rc, (key, result.returncode, result.stdout[:300], result.stderr[:300])
        if reason:
            verdict = json.loads(result.stdout)
            assert verdict["ok"] is False and verdict["reason"] == reason, (key, verdict)
        return result.stdout

    def native(key, *args):
        return invoke(key, [cc, *args, "main.gy", "--target", target])

    assert json.loads(native("check", "check", "--json"))["ok"]
    symbols = native("symbols", "inspect", "--symbols")
    for mode, name in (("proof","proof.json"), ("object","object.bin"), ("header","claims.h"),
                       ("build","release.bin"), ("build","rebuilt.bin")):
        native(name, mode, "-o", name)
    image = (directory/"release.bin").read_bytes()
    obj = (directory/"object.bin").read_bytes()
    proof = (directory/"proof.json").read_bytes()
    assert image == (directory/"rebuilt.bin").read_bytes()
    doc = json.loads(proof)
    by_name = {x["name"]:x for x in json.loads(symbols)["functions"] if x["machine"]["leaf"]}
    assert by_name and len(by_name) == len(doc["exports"])
    pair = [verify, "proof.json", "--object", "object.bin"]
    flags = ["--image", "release.bin", "--reference", "rebuilt.bin", "--symbols", "symbols.out"]
    cmd = pair+flags
    legacy = json.loads(invoke("arithmetic", pair))
    assert legacy["scope"] == "scalar-arithmetic" and "imageCompared" not in legacy
    certificate = invoke("replay", cmd)
    att = json.loads(certificate)
    assert att["ok"] and att["scope"] == "scalar-image" and att["leafOnly"]
    assert att["exports"] == legacy["exports"] and att["target"] == target
    assert att["schema"] == "gyeol.scalar-image" and att["version"] == 1
    assert att["objectFormat"] == doc["format"] and att["objectCompared"]
    assert att["imageCompared"] and att["referenceCompared"] and att["symbolsCompared"]
    assert not att["manifestCompared"] and att["manifestSha256"] is None
    for key, blob in (("proof", proof), ("image", image), ("object", obj),
                      ("reference", image), ("symbols", symbols)):
        assert att[key+"Sha256"] == digest(blob)
    assert len(att["linked"]) == len(by_name)
    header = (directory/"claims.h").read_bytes()
    for link, claim in zip(att["linked"], doc["exports"]):
        assert link["symbol"] == claim["symbol"]
        assert link["linkSymbol"] == claim["linkSymbol"] and link["linkSymbol"].encode() in header
        assert link["inputRanges"] == [[str(axis["min"]), str(axis["max"])] for axis in claim["inputRanges"]]
        offset = claim["offset"]
        assert offset == link["objectOffset"]
        machine = by_name[claim["symbol"]]["machine"]
        a, b = link["start"], link["end"]
        assert 0 <= a < b <= len(image)
        assert machine["leaf"] == dict(start=a, end=b)
        assert obj[offset:offset+b-a] == image[a:b] == bytes.fromhex(claim["hex"])
        assert link["instructions"] == machine["proof"]["instructions"] == claim["proof"]["instructions"]
        assert link["rodataBytes"] == 0 and link["branchless"] and 0 <= link["immediateLoads"] < link["instructions"]
    rel = att["relocations"]
    assert rel["leafCount"] == 0
    if target == "windows-x64":
        # Read the actual .pdata section header, separately from the verifier's symbol-table arithmetic.
        pdata = next(h for h in (20+40*i for i in range(struct.unpack_from("<H",obj,2)[0]))
                     if obj[h:h+8].rstrip(b"\0") == b".pdata")
        start = struct.unpack_from("<I",obj,pdata+24)[0]
        count = struct.unpack_from("<H",obj,pdata+32)[0]
        assert (rel["fileStart"],rel["count"],rel["fileEnd"]) == (start,count,start+10*count)
        assert rel["targetsPerExport"] == [".text",".text",".xdata"] and count == 3*len(by_name)
        for i in range(count):
            assert struct.unpack_from("<IIH",obj,start+10*i) == (4*i,int(i%3==2),3)
    else:
        assert rel["count"] == 0
        directory_at = struct.unpack_from("<Q",obj,40)[0]
        stride, count = struct.unpack_from("<HH",obj,58)
        assert all(struct.unpack_from("<I",obj,directory_at+stride*i+4)[0] not in (4,9)
                   for i in range(count))
    confirm = cmd+["--certificate","replay.out"]
    for suffix, end in [("none",b""), ("lf",b"\n"), ("crlf",b"\r\n")]:
        fname = "previous-"+suffix+".json"
        write(directory/fname,certificate.rstrip(b"\r\n")+end)
        assert invoke("confirm-"+suffix,confirm[:-1]+[fname]) == certificate
    manifest = [sys.executable,"-I","-B","-S",ROOT/"bootstrap/scalar_proof.py","create",
                "--target",target,"--proof","proof.json","--object","object.bin",
                "--checker",verify,"-o","manifest.json"]
    invoke("manifest",manifest)
    mate = cmd+["--manifest","manifest.json"]
    matched = json.loads(invoke("companion",mate))
    assert matched["manifestCompared"] and matched["manifestSha256"] == digest((directory/"manifest.json").read_bytes())
    assert json.loads(invoke("with-manifest",mate+["--certificate","companion.out"])) == matched

    # Corrupt metadata only. Do not execute test objects or change any native binary.
    def bad_document(label,old,trail,value,index,reason):
        data = deepcopy(old)
        focus = data
        for key in trail[:-1]:
            focus = focus[key]
        assert focus[trail[-1]] != value
        focus[trail[-1]] = value
        name = label+".json"
        write(directory/name,encoded(data))
        challenge = list(confirm if reason=="certificate_mismatch" else cmd)
        challenge[index] = name
        invoke(label,challenge,1,reason)

    for label,trail,value in (
        ("revision",["version"],2), ("narrow",["linked",0,"inputRanges",0,0],"not-a-bound"),
        ("relocation",["relocations","count"],rel["count"]+1), ("invented-data",["linked",0,"rodataBytes"],4),
        ("census",["linked",0,"instructions"],att["linked"][0]["instructions"]+1),
        ("literal",["linked",0,"immediateLoads"],att["linked"][0]["immediateLoads"]+1),
        ("full-program",["leafOnly"],False), ("outside",["linked",0,"start"],len(image)),
        ("omit",["exports"],[]), ("reference",["referenceSha256"],"0"*64)):
        bad_document("certificate-"+label,att,trail,value,-1,"certificate_mismatch")
    invoke("companion-omitted",confirm[:-1]+["companion.out"],1,"certificate_mismatch")
    invoke("manifest-added",mate+["--certificate","replay.out"],1,"certificate_mismatch")
    for label,tail in (("extra",b" "),("second",b"\n{}"),("nul",b"\0"),("blank",b"\n\n")):
        name = "trailing-"+label+".json"
        write(directory/name,certificate.rstrip(b"\r\n")+tail)
        invoke("trailing-"+label,confirm[:-1]+[name],1,"certificate_mismatch")
    report = json.loads(symbols)
    for i,row in enumerate(doc["exports"]):
        idx = by_name[row["symbol"]]["index"]
        loc = ["functions",idx,"machine"]
        leaf = report["functions"][idx]["machine"]["leaf"]
        more = row["proof"]["instructions"]+1
        bad_document(f"map-start-{i}",report,loc+["leaf","start"],leaf["start"]+1,-1,"image_mismatch")
        bad_document(f"map-count-{i}",report,loc+["proof","instructions"],more,-1,"image_mismatch")
        bad_document(f"proof-count-{i}",doc,["exports",i,"proof","instructions"],more,1,"image_mismatch")
    for i in range(2,len(cmd),2):
        invoke(f"missing-pair-{i}",cmd[:i]+cmd[i+2:],2,"usage")
    invoke("misplaced",pair+["--certificate","replay.out"],2,"usage")
    invoke("duplicate",confirm+["--certificate","replay.out"],2,"usage")
    invoke("same-reference",pair+["--image","release.bin","--reference","release.bin","--symbols","symbols.out"],2,"usage")
    invoke("wrong-reference",pair+["--image","release.bin","--reference","object.bin","--symbols","symbols.out"],1,"image_mismatch")
    assert (directory/"main.gy").read_bytes() == source.read_bytes()
    assert (directory/"release.bin").read_bytes() == (directory/"rebuilt.bin").read_bytes() == image
    assert (directory/"object.bin").read_bytes() == obj and (directory/"proof.json").read_bytes() == proof
    write(directory/"history.json",encoded(log))
    return dict(target=target,success=sum(not q["exit"] for q in log),expectedRefusal=sum(bool(q["exit"]) for q in log),
                elapsed=sum(q["elapsed"] for q in log),exports=len(doc["exports"]),receipt=digest(certificate))


def main():
    if not __debug__:
        raise RuntimeError("Assertions required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path)
    parser.add_argument("--compiler",type=Path,default=COMPILER)
    parser.add_argument("--verifier",type=Path)
    parser.add_argument("-o",type=Path,required=True)
    args = parser.parse_args()
    out = args.o.resolve()
    out.mkdir()
    cc = args.compiler.resolve(strict=True)
    if args.verifier:
        verify = args.verifier.resolve(strict=True)
    else:
        verify = out/("replay.exe" if WINDOWS else "replay")
        subprocess.run([cc,"build","verify_scalar.gy","-o",verify],cwd=ROOT,check=True,timeout=45)
    for target in ("windows-x64","linux-x64"):
        stats = examine(out/target,args.source.resolve(strict=True),cc,verify,target)
        print(json.dumps(stats),flush=True)


if __name__ == "__main__":
    main()
