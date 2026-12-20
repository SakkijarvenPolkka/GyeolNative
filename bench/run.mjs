// Compare whole CLI processes with separate warmed computations. Each sample
// starts a new process. Build time never includes a second invocation.
import assert from 'node:assert/strict';
import {existsSync,readFileSync,writeFileSync} from 'node:fs';
import {cpus,release,version} from 'node:os';
import {join,isAbsolute} from 'node:path';
import {createHash} from 'node:crypto';
import {home,seed,ref,session,run} from '../tests/harness.mjs';
import {inputs,oracle} from '../tests/oracle.mjs';
import {handImage} from './x64.mjs';
const old=process.env.GYEOL_PREVIOUS;
const args=process.argv.slice(2);
assert.ok(args.every(a=>['--probe','--previous'].includes(a)));
const previous=args.includes('--previous'),probe=args.includes('--probe');
const python=process.env.GYEOL_PYTHON||join(process.env.LOCALAPPDATA,'Python','pythoncore-3.14-64','python.exe');
assert.ok(isAbsolute(python)&&existsSync(python),'Set GYEOL_PYTHON to an installed 64-bit CPython executable');
const pyArgs=['-I','-B','-S'],bench=join(home,'bench'),script=join(bench,'python.py'),assembler=join(bench,'x64.mjs');
const pyVersion=run(python,[...pyArgs,'-c','import sys;print(sys.implementation.name, sys.version.split()[0], sys.maxsize.bit_length()+1)']).out;
assert.match(pyVersion,/^cpython 3\.\d+\.\d+ 64$/);
assert.equal(run(seed,['--version']).out,'0.2.0-preview.10');
assert.equal(run(ref,['--version']).out,'0.2.0-preview.10');
if(previous)assert.ok(old&&isAbsolute(old)&&existsSync(old),'Set GYEOL_PREVIOUS to the absolute preview.9 executable path');
if(previous)assert.equal(run(old,['--version']).out,'0.2.0-preview.9');
const config=probe?{blocks:1,warmups:0,builds:1,pairs:1}:{blocks:3,warmups:1,builds:3,pairs:5};
const sha=b=>createHash('sha256').update(b).digest('hex');
const start=new Date().toISOString();
const record={format:'gyeol-win64-comparison-1',start,config,previous,host:{
  platform:version(),kernel:release(),arch:process.arch,cpu:cpus()[0].model.trim(),threads:cpus().length,node:process.version,python:pyVersion,pyArgs},
  tools:{compiler:sha(readFileSync(seed)),reference:sha(readFileSync(ref)),python:sha(readFileSync(script)),
    hand:sha(readFileSync(assembler)),previous:previous?sha(readFileSync(old)):null},inputs,rows:[]};
const shift=(a,n)=>a.slice(n%a.length).concat(a.slice(0,n%a.length));
const median=a=>{if(!a.length)return null;const b=[...a].sort((m,n)=>m-n);return (b[Math.floor((b.length-1)/2)]+b[Math.floor(b.length/2)])/2;};
const py=m=>m.startsWith('python');
const taskNames=Object.keys(inputs);
const modes=name=>[
  'gyeol',previous&&name!=='packing'?'previous':'reference',
  ...(name==='triangular'||name==='squares'?['x64']:[]),
  'python',...(name==='triangular'?['python-builtin']:[])
];
const results=new Map();
session('bench',({dir,tmp,compile,remove})=>{
  for(const task of taskNames){
    const input=inputs[task],want=String(oracle(task)),source=join(home,'examples',task+'.gy');
    for(const mode of modes(task)){
      const row={task,mode,input,want,source:sha(readFileSync(source)),normalBytes:null,timedBytes:null,
        normalSHA256:null,timedSHA256:null,blocks:[]};
      record.rows.push(row);
      const build=timed=>{
        if(mode==='x64'){
          const exe=tmp('.exe');
          const {elapsed}=run(process.execPath,[assembler,task,exe,...(timed?['--timed']:[])],0,dir);
          const bytes=readFileSync(exe);
          assert.ok(bytes.equals(handImage(task,timed)));
          return {exe,ms:elapsed,bytes};
        }
        return compile(mode==='previous'?old:mode==='reference'?ref:seed,source,timed);
      };
      let plain,timer;
      if(!py(mode)){
        plain=build(false);timer=build(true);
        row.normalBytes=plain.bytes.length;row.timedBytes=timer.bytes.length;
        row.normalSHA256=sha(plain.bytes);row.timedSHA256=sha(timer.bytes);
      }
      function exec(timed){
        const p=py(mode)?run(python,[...pyArgs,script,mode==='python-builtin'?'triangular_builtin':task,timed?'timed':'plain',...input],0,dir):
          run((timed?timer:plain).exe,input,0,dir);
        assert.equal(p.err,'');
        const lines=p.out.split(/\r?\n/);
        assert.equal(lines[0],want,task+' '+mode+' result '+lines[0]+' expected '+want);
        assert.equal(lines.length,timed?2:1);
        if(!timed)return {ms:p.elapsed,result:lines[0]};
        assert.match(lines[1],/^\d+ [1-9]\d*$/);
        const [ticks,hz]=lines[1].split(' ').map(Number);
        assert.ok(Number.isSafeInteger(ticks)&&ticks>0&&hz>0);
        return {ticks,hz,result:lines[0]};
      }
      results.set(task+' '+mode,{row,build,exec});
    }
  }
  for(let b=0;b<config.blocks;b++){
    const order=shift(taskNames,3*b);
    for(const task of order){
      const ids=modes(task);
      const group=ids.map(mode=>{
        const e=results.get(task+' '+mode),samples={id:b,build:[],wall:[],kernel:[]};
        e.row.blocks.push(samples);
        return {...e,samples,mode};
      });
      for(let i=0;i<config.warmups;i++)for(const g of shift(group,b+i)){
        g.exec(false);g.exec(true);
      }
      for(let i=0;i<config.builds;i++)for(const g of shift(group,b+i)){
        if(py(g.mode))continue;
        const p=g.build(false);
        assert.equal(sha(p.bytes),g.row.normalSHA256);
        g.samples.build.push(p.ms);remove(p.exe);
      }
      for(let i=0;i<config.pairs;i++)for(const timed of (b+i)%2?[true,false]:[false,true]){
        for(const g of shift(group,b*config.pairs+i+Number(timed))){
          const p=g.exec(timed);
          g.samples[timed?'kernel':'wall'].push(p);
        }
      }
      console.log('block',b+1,task,group.map(g=>g.mode+'='+median(g.samples.kernel.map(p=>p.ticks*1000/p.hz)).toFixed(4)).join(' '));
    }
  }
});
for(const row of record.rows){
  const b=row.blocks.flatMap(a=>a.build),w=row.blocks.flatMap(a=>a.wall.map(p=>p.ms)),k=row.blocks.flatMap(a=>a.kernel.map(p=>1000*p.ticks/p.hz));
  row.medianMs={build:median(b),wall:median(w),kernel:median(k)};
}
record.finish=new Date().toISOString();
record.samples=record.rows.reduce((acc,r)=>acc+r.blocks.reduce((n,b)=>n+b.build.length+b.wall.length+b.kernel.length,0),0);
if(!probe){
  const filename='comparison-'+start.replace(/[-:.]/g,'')+'.json';
  writeFileSync(join(bench,filename),JSON.stringify(record,null,2)+'\n',{flag:'wx'});
  console.log(JSON.stringify({filename,rows:record.rows.length,samples:record.samples,start,finish:record.finish}));
}else console.log(JSON.stringify({probe,rows:record.rows.length,samples:record.samples,host:record.host}));
