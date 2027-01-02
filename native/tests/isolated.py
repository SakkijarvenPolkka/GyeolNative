"""Run fresh Windows shells with no Git, Node, Python, Rust or .NET command on PATH.
The parent orchestrates isolation only. It never assembles or links the checked images.
"""
from pathlib import Path
from hashlib import sha256
import subprocess as sp
from tempfile import TemporaryDirectory
from shutil import copyfile
import os,json
ROOT=Path(__file__).resolve().parents[1]
BUILD=ROOT/'build'
names=['platform/sources.txt']+(ROOT/'platform'/'sources.txt').read_text('ascii').splitlines()+(ROOT/'platform/inputs.txt').read_text('ascii').splitlines()
sysroot=Path(os.environ['SystemRoot']); system=sysroot/'System32'
shell=system/'WindowsPowerShell'/'v1.0'/'powershell.exe'
def fresh(folder,script):
    env={'SystemRoot':str(sysroot),'windir':str(sysroot),'ComSpec':str(system/'cmd.exe'),
         'PATH':str(system),'PATHEXT':'.COM;.EXE;.BAT;.CMD','TEMP':str(folder),'TMP':str(folder)}
    prefix=r"""
$absent=@('git.exe','node.exe','python.exe','python3.exe','rustc.exe','dotnet.exe')
foreach($tool in $absent){
  $found=@(Get-Command -CommandType Application -Name $tool -ErrorAction SilentlyContinue).Count
  $where=& "$env:SystemRoot\System32\where.exe" $tool 2>$null
  if($found -ne 0 -or $LASTEXITCODE -ne 1){throw ('Unexpected tool '+$tool)}
}
$ErrorActionPreference='Stop'
function Invoke-GyeolChecked([string]$exe,[string[]]$params){
  $result=& $exe @params
  if($LASTEXITCODE -ne 0){throw ($exe+' failed '+($params -join ' ')+' '+$result)}
  return $result
}
"""
    p=sp.run([shell,'-NoProfile','-NoLogo','-NonInteractive','-Command',prefix+script+'\nexit 0'],
        cwd=folder,env=env,stdout=sp.PIPE,stderr=sp.PIPE,timeout=120)
    assert p.returncode==0 and not p.stderr,(p.returncode,p.stdout[:800],p.stderr[:1200])
    result=json.loads(p.stdout)
    assert result['absent']==['git.exe','node.exe','python.exe','python3.exe','rustc.exe','dotnet.exe']
    return result

def isolated(compiler='gyeol.exe',history='gyeol-history.exe'):
    initial_path=os.environ['PATH']
    with TemporaryDirectory(prefix='independent-',dir=BUILD) as d:
        d=Path(d)
        stage=d/'compiler'; out=d/'programs'
        for n in (stage,out,stage/'platform',stage/'src',stage/'host'): n.mkdir()
        for n in names: copyfile(ROOT/n,stage/n)
        copyfile(BUILD/compiler,stage/'cc.exe'); copyfile(BUILD/history,stage/'history.exe')
        for n in ['sum','format','streamtest']: copyfile(ROOT/'examples'/(n+'.gy'),stage/(n+'.gy'))
        # No bootstrap scripts, interpreted source, previous builds or other tools.
        before=sorted(n.relative_to(stage).as_posix() for n in stage.rglob('*') if n.is_file())
        assert len(before)==len(names)+5
        assert all(n.endswith(('.exe','.gy','.gya','.txt')) for n in before)
        first=fresh(stage,r"""
$version=Invoke-GyeolChecked '.\cc.exe' @('--version')
$null=Invoke-GyeolChecked '.\cc.exe' @('rebuild','-o','one.exe')
$null=Invoke-GyeolChecked '.\one.exe' @('rebuild','-o','two.exe')
$null=Invoke-GyeolChecked '.\two.exe' @('dev','check','sum.gy')
$null=Invoke-GyeolChecked '.\two.exe' @('dev','build','sum.gy','-o','sum.exe')
$null=Invoke-GyeolChecked '.\two.exe' @('dev','build','format.gy','-o','format.exe')
$tests=Invoke-GyeolChecked '.\two.exe' @('dev','test','streamtest.gy')
if(!(($tests[-1]|ConvertFrom-Json).ok)){throw 'native test'}
$sum=Invoke-GyeolChecked '.\one.exe' @('dev','run','sum.gy','100')
if($sum -ne '5050'){throw 'wrong sum'}
$null=Invoke-GyeolChecked '.\history.exe' @('init')
$null=Invoke-GyeolChecked '.\history.exe' @('commit','first','sum.gy')
$null=Invoke-GyeolChecked '.\history.exe' @('commit','second','sum.gy','format.gy')
$log=Invoke-GyeolChecked '.\history.exe' @('log')
$verified=Invoke-GyeolChecked '.\history.exe' @('verify')
$null=Invoke-GyeolChecked '.\history.exe' @('restore','1','sum.gy','restored.gy')
$restored=Invoke-GyeolChecked '.\two.exe' @('dev','run','restored.gy','10')
if($restored -ne '55'){throw 'restore failed'}
if(Get-ChildItem -LiteralPath . -Filter 'gyeol-local-*.exe'){throw 'unclean runner'}
[ordered]@{absent=$absent;version=$version;sum=$sum;history=$log;verified=$verified;restored=$restored;nativeTests=1} | ConvertTo-Json -Compress
""")
        assert first['version']==json.loads((ROOT/'docs/language.json').read_bytes())['version']
        assert first['verified']=='verified 2 revisions'
        cc=(stage/'cc.exe').read_bytes()
        assert (stage/'one.exe').read_bytes()==cc==(stage/'two.exe').read_bytes()
        assert (stage/'sum.gy').read_bytes()==(stage/'restored.gy').read_bytes()
        for name in ('sum.exe','format.exe'): copyfile(stage/name,out/name)
        assert sorted(p.name for p in out.iterdir())==['format.exe','sum.exe']
        second=fresh(out,r"""
$sum=Invoke-GyeolChecked '.\sum.exe' @('10')
if($sum -ne '55'){throw 'stand-alone result'}
$launch=New-Object Diagnostics.ProcessStartInfo
$launch.FileName=(Join-Path (Get-Location).Path 'format.exe')
$launch.Arguments='17'
$launch.CreateNoWindow=$true
$launch.UseShellExecute=$false
$launch.RedirectStandardOutput=$true
$launch.StandardOutputEncoding=[Text.UTF8Encoding]::new($false,$true)
$child=[Diagnostics.Process]::Start($launch)
try {
  $s=$child.StandardOutput.ReadToEnd()
  $child.WaitForExit()
  if($child.ExitCode -ne 0 -or $s.TrimEnd() -cne ([char]::ConvertFromUtf32(127793)+' +17')){throw 'text'}
} finally {$child.Dispose()}
[ordered]@{absent=$absent;files=2;sum=$sum;unicode=$true} | ConvertTo-Json -Compress
""")
        # Prove source sensitivity: the new compiler recognizes <> as an
        # additional spelling for !=. Only the temporary source tree is changed.
        lex=stage/'src'/'source.gy'
        old=lex.read_text(encoding='utf-8')
        marker='fn paired(a: i64, b: i64) -> i64 {'
        assert old.count(marker)==1
        lex.write_text(old.replace(marker,marker+'\n    if a == 60 && b == 62 { return 258; }'),encoding='utf-8',newline='\n')
        (stage/'new.gy').write_text('fn main()->i64 { if 5 <> 7 { return 42; } return 0; }',encoding='ascii')
        changed=fresh(stage,r"""
$initial=& .\cc.exe dev check new.gy
if($LASTEXITCODE -ne 1){throw 'old grammar accepted the change'}
$null=Invoke-GyeolChecked '.\two.exe' @('rebuild','-o','experimental.exe')
$answer=Invoke-GyeolChecked '.\experimental.exe' @('dev','run','new.gy')
if($answer -ne '42'){throw 'new grammar did not take effect'}
$null=Invoke-GyeolChecked '.\experimental.exe' @('rebuild','-o','experimental2.exe')
[ordered]@{absent=$absent;oldError=($initial|ConvertFrom-Json).code;newAnswer=$answer} | ConvertTo-Json -Compress
""")
        exp=(stage/'experimental.exe').read_bytes()
        assert exp!=cc and exp==(stage/'experimental2.exe').read_bytes()
        assert initial_path==os.environ['PATH']
        return {'driver':'Python standard library outside the three shells','sourceUnits':len(names),
                'compiler':first,'programs':second,'sourceChange':changed,'originalMatches':3,
                'changedMatches':2,'compilerHash':sha256(cc).hexdigest(),'changedHash':sha256(exp).hexdigest(),
                'originalPathUnchanged':True}
if __name__=='__main__':
    print(json.dumps(isolated(),ensure_ascii=True))
