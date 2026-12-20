import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {readFileSync,writeFileSync,readdirSync,mkdtempSync,unlinkSync,rmdirSync,existsSync,statfsSync} from 'node:fs';
import {resolve,join,dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
import {withFileRetry} from '../bootstrap/files.mjs';

export const home=resolve(dirname(fileURLToPath(import.meta.url)),'..');
export const root=dirname(home),build=join(home,'build');
export const seed=join(build,'gyeol-seed.exe'),ref=join(build,'gyeol-reference.exe'),copy=join(build,'gyeol-copy-leaf.exe');
export function run(exe,params=[],status=0,cwd=home,timeout=30000,env=undefined){
  const started=process.hrtime.bigint();
  const p=spawnSync(exe,params.map(String),{cwd,env,shell:false,windowsHide:true,encoding:'utf8',timeout});
  const elapsed=Number(process.hrtime.bigint()-started)/1e6;
  if(p.error)throw p.error;
  const info=exe+' '+params.join(' ')+'\n'+p.stdout+p.stderr;
  assert.equal(p.status,status,info);
  return {out:p.stdout.replace(/\r?\n$/,''),err:p.stderr.replace(/\r?\n$/,''),elapsed};
}

export function session(prefix,cb){
  assert.match(prefix,/^[a-z0-9-]+$/);
  const fs=statfsSync(build);
  assert.ok(fs.bavail*fs.bsize>128*1024*1024,'Need 128 MiB of free working space');
  const dir=mkdtempSync(join(build,prefix+'-'));
  let seq=0;
  const files=new Set();
  function tmp(ext){
    assert.match(ext,/^\.[a-z0-9]+$/);
    const file=join(dir,'case-'+(++seq)+ext); files.add(file);
    return file;
  }
  function fixture(text,ext='.gy'){
    const file=tmp(ext);writeFileSync(file,text,{flag:'wx'});return file;
  }
  function remove(file){
    assert.equal(dirname(file),dir);
    assert.ok(files.has(file));
    if(existsSync(file))withFileRetry(()=>unlinkSync(file));
    files.delete(file);
  }
  function compile(cc,src,timed=false){
    const exe=tmp('.exe'),params=['build',src,'-o',exe];
    if(timed)params.push('--timed');
    const p=run(cc,params,0,dir);
    assert.deepEqual(JSON.parse(p.out),{ok:true});
    assert.equal(p.err,'');
    return {exe,ms:p.elapsed,bytes:readFileSync(exe)};
  }
  function reject(cc,src,code,location){
    for(const op of ['check','build']){
      const dest=tmp('.exe'),params=op==='check'?[op,src]:[op,src,'-o',dest];
      const p=run(cc,params,1,dir);
      assert.equal(p.err,'');
      const diag=JSON.parse(p.out);
      assert.equal(diag.code,code);
      if(location)assert.deepEqual(diag,{ok:false,code,...location});
      assert.equal(existsSync(dest),false);
      remove(dest);
    }
  }
  function program(exe,args,want,timed=false){
    const e=typeof want==='string'&&want.startsWith('R');
    const p=run(exe,args,e?2:0,dir),lines=p.out.split(/\r?\n/);
    if(e){
      assert.equal(p.out,'');assert.ok(p.err.startsWith(want),p.err+' , expected '+want);
    }else{
      assert.equal(p.err,'');assert.equal(lines[0],String(want));assert.equal(lines.length,timed?2:1);
      if(timed)assert.match(lines[1],/^[0-9]+ [1-9][0-9]*$/);
    }
    return p;
  }
  try{return cb({dir,fixture,tmp,remove,compile,reject,program});}
  finally{
    assert.equal(dirname(dir),build);
    for(const file of files)remove(file);
    assert.deepEqual(readdirSync(dir),[],'Unexpected scratch entry');
    withFileRetry(()=>rmdirSync(dir));
  }
}
