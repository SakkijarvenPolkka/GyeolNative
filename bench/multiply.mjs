// Compare one code-generation change. No externally supplied executable.
import assert from 'node:assert/strict';
import {writeFileSync,readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {cpus,release} from 'node:os';
import {join} from 'node:path';
import {session,run,home,seed} from '../tests/harness.mjs';
import {variant} from './variant.mjs';
import {handImage} from './x64.mjs';
const sha=b=>createHash('sha256').update(b).digest('hex');
const median=a=>{const s=[...a].sort((x,y)=>x-y);return (s[Math.floor(s.length/2)]+s[Math.floor((s.length-1)/2)])/2;};
const probe=process.argv[2]==='--probe';
assert.ok(process.argv.length===(probe?3:2));
const log={format:'gyeol-multiply-1',cpu:cpus()[0].model.trim(),os:release(),node:process.version,
  input:120000000,blocks:probe?1:7,rounds:probe?1:6,warmup:1,builds:probe?1:3,
  control:'triangular',task:'squares',start:new Date().toISOString(),rows:[]};
const timers=[];
function control(task,n){
  const k=BigInt(Math.max(0,n));
  return String(BigInt.asIntN(64,task==='squares'?k*(k+1n)*(2n*k+1n)/6n:k*(k+1n)/2n));
}
variant(candidate=>session('multiply',s=>{
  const compilers={current:seed,candidate};
  log.compiler=Object.fromEntries(Object.entries(compilers).map(([k,v])=>[k,sha(readFileSync(v))]));
  const tasks=['triangular','squares'];
  for(const task of tasks){
    const src=join(home,'examples',task+'.gy');
    for(const mode of ['current','candidate','hand']){
      const row={task,mode,source:sha(readFileSync(src)),result:control(task,log.input),blocks:[]};
      const prepare=timed=>{
        if(mode!=='hand')return s.compile(compilers[mode],src,timed);
        const exe=s.tmp('.exe'),bytes=handImage(task,timed);
        writeFileSync(exe,bytes,{flag:'wx'});return {exe,bytes};
      };
      const raw=prepare(false),clock=prepare(true);
      row.normal=sha(raw.bytes);row.timed=sha(clock.bytes);row.bytes=raw.bytes.length;
      if(mode!=='hand'&&task==='squares'){
        const inner=mode==='current'?'4883c7014889f84989fa490fafc24801c64839df0f8c':'4883c7014889f8480fafc74801c64839df0f8c';
        for(const b of [raw.bytes,clock.bytes])assert.ok(b.includes(Buffer.from(inner,'hex')));
        row.inner=inner;
      }
      for(const n of [-1,0,1,17,123456])s.program(raw.exe,[n],control(task,n));
      function sample(kind){
        if(kind==='compile'){
          if(mode==='hand')return null;
          const p=prepare(false);assert.equal(sha(p.bytes),row.normal);s.remove(p.exe);return p.ms;
        }
        const timed=kind==='calculation';
        const p=run(timed?clock.exe:raw.exe,[log.input],0,s.dir);
        assert.equal(p.err,'');const lines=p.out.split(/\r?\n/);assert.equal(lines[0],row.result);
        assert.equal(lines.length,timed?2:1);
        if(!timed)return p.elapsed;
        const [ticks,hz]=lines[1].split(' ').map(Number);
        assert.ok(ticks>0&&hz>0);
        return {ticks,hz};
      }
      log.rows.push(row);timers.push({row,sample});
    }
  }
  assert.equal(log.rows[0].normal,log.rows[1].normal);
  assert.equal(log.rows[0].timed,log.rows[1].timed);
  assert.notEqual(log.rows[3].normal,log.rows[4].normal);
  for(let b=0;b<log.blocks;b++){
    for(const task of b%2?[...tasks].reverse():tasks){
      const a=timers.filter(t=>t.row.task===task);
      for(const item of a){
        item.row.blocks.push({compile:[],total:[],calculation:[]});
        item.sample('total');item.sample('calculation');
      }
      for(let i=0;i<log.rounds;i++){
        const order=i%2?[...a].reverse():a;
        const phases=(i+b)%2?['calculation','total']:['total','calculation'];
        if(i<log.builds)phases.unshift('compile');
        for(const phase of phases)for(let k=0;k<a.length;k++){
          const {row,sample}=order[(k+b+Math.floor(i/2))%a.length];
          const datum=sample(phase);
          if(datum!==null)row.blocks[b][phase].push(datum);
        }
      }
    }
    console.log('Completed block',b+1);
  }
}));
log.end=new Date().toISOString();
const name='multiply-'+log.start.replace(/\W/g,'')+'.json';
if(!probe)writeFileSync(join(home,'bench',name),JSON.stringify(log,null,2)+'\n',{flag:'wx'});
const calc=p=>1000*p.ticks/p.hz;
console.log(JSON.stringify({name,input:log.input,results:log.rows.map(r=>({task:r.task,mode:r.mode,answer:r.result,
  build:r.mode==='hand'?null:median(r.blocks.flatMap(b=>b.compile)),total:median(r.blocks.flatMap(b=>b.total)),
  kernel:median(r.blocks.flatMap(b=>b.calculation.map(calc))),blocks:r.blocks.map(b=>median(b.calculation.map(calc)))}))}));
