// Node launches two fresh shells, then stays outside of the compiler and
// program processes. Only these children have a minimal process environment.
// No PATH/registry/profile changes are made in the host or the parent shell.
import {spawnSync} from 'node:child_process';
import {existsSync,copyFileSync,mkdtempSync,readdirSync,rmdirSync,unlinkSync,readFileSync} from 'node:fs';
import {join,dirname,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
import {withFileRetry} from '../bootstrap/files.mjs';

const here=fileURLToPath(import.meta.url);
const home=resolve(dirname(here),'..'),build=join(home,'build');
const system=join(process.env.SystemRoot,'System32');
const shell=join(system,'WindowsPowerShell','v1.0','powershell.exe');
const sha=file=>createHash('sha256').update(readFileSync(file)).digest('hex');

function fresh(cwd,commands,expectedError=''){
  const env={SystemRoot:process.env.SystemRoot,windir:process.env.SystemRoot,
    ComSpec:join(system,'cmd.exe'),PATH:system,PATHEXT:'.COM;.EXE;.BAT;.CMD',
    TEMP:cwd,TMP:cwd};
  const prelude=[
    "$node = @(Get-Command -CommandType Application -Name node,node.exe -ErrorAction SilentlyContinue).Count",
    "$where = & \"$env:SystemRoot\\System32\\where.exe\" node.exe 2>$null",
    "$whereStatus = $LASTEXITCODE",
    "if ($node -ne 0 -or $whereStatus -ne 1) {throw 'Node found in the isolated shell'}"
  ].join('\n');
  // Allow Windows PowerShell to load and exit on a busy host. The separate
  // recursive-program tests retain their own short process timeouts.
  const started=process.hrtime.bigint();
  const p=spawnSync(shell,['-NoLogo','-NoProfile','-NonInteractive','-Command',
    prelude+'\n'+commands+'\nexit 0'],{cwd,env,shell:false,encoding:'utf8',windowsHide:true,timeout:120000});
  if(p.error)throw p.error;
  assert.equal(p.status,0,p.stdout+' '+p.stderr);
  assert.equal(p.stderr.trim(),expectedError);
  const out=JSON.parse(p.stdout.trim());
  assert.equal(out.node,0);
  assert.equal(out.whereStatus,1);
  assert.equal(out.path,system);
  return {...out,shellElapsedMs:Number(process.hrtime.bigint()-started)/1e6};
}

export function isolatedShells(){
  const originalPath=process.env.PATH;
  const compiler=mkdtempSync(join(build,'native-compiler-'));
  const program=mkdtempSync(join(build,'native-program-'));
  const cc='gyeol-seed.exe';
  const programs=['echo','hello','calc','occurrences','number','packing'];
  const sources=[...programs,'selftest'],libs=['decimal','expression','text'];
  const known=[cc,...[...sources,...libs].map(n=>n+'.gy')],images=programs.map(n=>n+'.exe');
  try{
    copyFileSync(join(build,cc),join(compiler,cc));
    for(const name of sources)copyFileSync(join(home,'examples',name+'.gy'),join(compiler,name+'.gy'));
    for(const name of libs)copyFileSync(join(home,'stdlib',name+'.gy'),join(compiler,name+'.gy'));
    const initial=readdirSync(compiler).sort();
    assert.deepEqual(initial,[...known].sort());
    const first=fresh(compiler,String.raw`
$version=& .\gyeol-seed.exe --version
if ($LASTEXITCODE -ne 0){throw 'version'}
foreach ($name in @('echo','hello','packing')){
  $a=& .\gyeol-seed.exe check ($name+'.gy')
  if($LASTEXITCODE -ne 0 -or $a -ne '{"ok":true}'){throw 'check'}
  $b=& .\gyeol-seed.exe build ($name+'.gy') -o ($name+'.exe')
  if($LASTEXITCODE -ne 0 -or $b -ne '{"ok":true}'){throw 'build'}
}
foreach ($name in @('occurrences','number','calc')){
  $files=@(($name+'.gy'),'text.gy')
  if($name -ne 'occurrences'){$files+='decimal.gy'}
  if($name -eq 'calc'){$files+='expression.gy'}
  $a=& .\gyeol-seed.exe check-many @files
  if($LASTEXITCODE -ne 0 -or $a -ne '{"ok":true}'){throw ('check-many '+$name)}
  $b=& .\gyeol-seed.exe build-many -o ($name+'.exe') @files
  if($LASTEXITCODE -ne 0 -or $b -ne '{"ok":true}'){throw ('build-many '+$name)}
}
$single=& .\gyeol-seed.exe run-text echo.gy 'joint text'
if($LASTEXITCODE -ne 0 -or ($single -join '|') -ne 'joint text|10|10'){throw 'run-text'}
$cases=& .\gyeol-seed.exe test selftest.gy selftest.gy
$summary=$cases[-1]|ConvertFrom-Json
if($LASTEXITCODE -ne 0 -or $summary.total -ne 2 -or !$summary.ok){throw 'test'}
$info=& .\gyeol-seed.exe explain S316 | ConvertFrom-Json
if($LASTEXITCODE -ne 0 -or $info.code -ne 'S316'){throw 'explain'}
if(Get-ChildItem -LiteralPath . -Filter 'gyeol-local-*.exe'){throw 'runner cleanup'}
[ordered]@{node=$node;whereStatus=$whereStatus;path=$env:PATH;version=$version;checked=6;built=6;runText=($single -join '|');total=$summary.total;explain=$info.code} | ConvertTo-Json -Compress
`);
    assert.equal(first.version,'0.2.0-preview.11');
    for(const exe of images){
      if(existsSync(join(build,exe)))assert.equal(sha(join(compiler,exe)),sha(join(build,exe)));
      copyFileSync(join(compiler,exe),join(program,exe));
    }
    const only=readdirSync(program).sort();
    assert.deepEqual(only,[...images].sort());
    // A private UTF-8 decoder reads child pipes, leaving console settings intact.
    const second=fresh(program,String.raw`
function Read-GyeolOutput([string]$name,[string]$argument) {
  $settings = New-Object System.Diagnostics.ProcessStartInfo
  $settings.FileName = (Join-Path (Get-Location).Path ($name+'.exe'))
  $settings.UseShellExecute = $false
  $settings.CreateNoWindow = $true
  $settings.RedirectStandardOutput = $true
  $settings.StandardOutputEncoding = [Text.UTF8Encoding]::new($false,$true)
  $settings.Arguments = '"'+$argument+'"'
  $child=[Diagnostics.Process]::Start($settings)
  try {
    $read=$child.StandardOutput.ReadToEnd()
    $child.WaitForExit()
    if($child.ExitCode -ne 0){throw ('program '+$name)}
    return (($read.TrimEnd([char]10,[char]13) -split '\r?\n') -join '|')
  } finally {$child.Dispose()}
}
$k=[string][char]0xacb0
$pair=$k+[char]::ConvertFromUtf32(127793)
$echo=Read-GyeolOutput 'echo' $pair
if($echo -cne ($pair+'|7|2')){throw 'UTF-8'}
$hello=Read-GyeolOutput 'hello' $k
$greeting=-join ([char[]]@(0xc548,0xb155,0xd558,0xc138,0xc694))
if($hello -cne ($greeting+'|'+$k)){throw 'hello'}
$calc=Read-GyeolOutput 'calc' '2 + 3 * (9 - 4)'
if($calc -ne '17'){throw 'calc'}
$search=Read-GyeolOutput 'occurrences' ($k+' abc '+$k)
if($search -cne 'true|true|0|2'){throw 'search'}
$number=Read-GyeolOutput 'number' '-9223372036854775808'
if($number -ne '-9223372036854775808'){throw 'number'}
$packing=& .\packing.exe 48 150 7
if($LASTEXITCODE -ne 0 -or $packing -ne '1038'){throw 'packing'}
[ordered]@{node=$node;whereStatus=$whereStatus;path=$env:PATH;calc=$calc;number=$number;occurrences=$search;packing=$packing;unicode=$true;images=6} | ConvertTo-Json -Compress
`);
    assert.equal(process.env.PATH,originalPath);assert.equal(second.unicode,true);
    return {shell:'Windows PowerShell -NoProfile -NonInteractive',launcher:'Node.js test driver',
      compilerFiles:initial,compiler:first,programFiles:only,program:second,parentPathUnchanged:true};
  }finally{
    for(const [folder,names] of [[compiler,[...known,...images]],[program,images]]){
      assert.equal(dirname(folder),build);
      for(const file of readdirSync(folder)){
        assert.ok(names.includes(file));withFileRetry(()=>unlinkSync(join(folder,file)));
      }
      withFileRetry(()=>rmdirSync(folder));
    }
  }
}
if(process.argv[1] && resolve(process.argv[1])===here)console.log(JSON.stringify(isolatedShells()));
