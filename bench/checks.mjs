import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {createHash} from 'node:crypto';
import {home} from '../tests/harness.mjs';
import {oracle,inputs} from '../tests/oracle.mjs';
import {handImage} from './x64.mjs';

export const sha=b=>createHash('sha256').update(b).digest('hex');
const read=name=>readFileSync(join(home,name));
const digest=value=>assert.match(value,/^[0-9a-f]{64}$/);
const num=n=>assert.ok(Number.isFinite(n)&&n>0);
function percentile(values,fraction){
  const list=[...values].sort((a,b)=>a-b);
  const x=(list.length-1)*fraction,i=Math.floor(x),w=x-i;
  return list[i]*(1-w)+list[Math.ceil(x)]*w;
}
const median=values=>values.length?percentile(values,0.5):null;
function summarize(row,cfg,expected,long){
  assert.equal(row.blocks.length,cfg.blocks);
  const want=String(expected);
  assert.equal(long?row.expected:row.want,want);
  const groups=[],build=[],wall=[],kernel=[];
  for(const [i,b] of row.blocks.entries()){
    assert.equal(b.id,i);
    if(!long){
      assert.equal(b.build.length,row.mode.startsWith('python')?0:cfg.builds);
      for(const ms of b.build){num(ms);build.push(ms);}
    }
    assert.equal(b.wall.length,cfg.pairs);assert.equal(b.kernel.length,cfg.pairs);
    for(const p of b.wall){assert.equal(p.result,want);num(p.ms);wall.push(p.ms);}
    const series=[];
    for(const p of b.kernel){
      assert.equal(p.result,want);num(p.ticks);num(p.hz);
      assert.ok(Number.isSafeInteger(p.ticks)&&Number.isSafeInteger(p.hz));
      const ms=1000*p.ticks/p.hz;
      series.push(ms);kernel.push(ms);
    }
    groups.push(median(series));
  }
  const computed={build:median(build),wall:median(wall),kernel:median(kernel)};
  if(!long)assert.deepEqual(row.medianMs,computed);
  return {...computed,groups,lo:percentile(kernel,0.25),hi:percentile(kernel,0.75),
    task:row.task,mode:row.mode,result:want,count:build.length+wall.length+kernel.length};
}
export function verifyRuns(main,long){
  const a=JSON.parse(read('bench/'+main)),b=JSON.parse(read('bench/'+long));
  assert.equal(a.format,'gyeol-win64-comparison-1');assert.equal(b.format,'gyeol-long-1');
  assert.deepEqual(a.config,{blocks:3,warmups:1,builds:3,pairs:5});
  assert.equal(a.previous,true);
  assert.equal(a.host.cpu,b.cpu);
  assert.ok(Date.parse(a.start)<Date.parse(a.finish)&&Date.parse(a.finish)<Date.parse(b.start)&&Date.parse(b.start)<Date.parse(b.finish));
  assert.equal(a.tools.python,sha(read('bench/python.py')));
  const asm=read('bench/x64.mjs').toString('utf8').replaceAll('../bootstrap/','../../src/');
  assert.equal(a.tools.hand,sha(asm));
  for(const item of Object.values(a.tools))digest(item);
  assert.deepEqual(a.inputs,inputs);
  const tasks=Object.keys(inputs);
  const expected=tasks.flatMap(task=>['gyeol',task==='packing'?'reference':'previous',
    ...(['triangular','squares'].includes(task)?['x64']:[]),'python',...(task==='triangular'?['python-builtin']:[])]
    .map(mode=>task+' '+mode));
  assert.deepEqual(a.rows.map(row=>row.task+' '+row.mode),expected);
  const samples=[];
  for(const row of a.rows){
    assert.deepEqual(row.input,inputs[row.task]);
    assert.equal(row.source,sha(read('examples/'+row.task+'.gy')));
    if(row.mode.startsWith('python')){
      assert.equal(row.normalSHA256,null);assert.equal(row.timedSHA256,null);
      assert.equal(row.normalBytes,null);assert.equal(row.timedBytes,null);
    }else{
      for(const timed of [false,true]){
        const hash=timed?row.timedSHA256:row.normalSHA256;
        digest(hash);num(timed?row.timedBytes:row.normalBytes);
        if(row.mode==='x64')assert.equal(hash,sha(handImage(row.task,timed)));
        if(row.mode==='previous'){
          const now=a.rows.find(r=>r.task===row.task&&r.mode==='gyeol');
          assert.equal(hash===(timed?now.timedSHA256:now.normalSHA256),['triangular','squares'].includes(row.task));
        }
      }
    }
    samples.push(summarize(row,a.config,oracle(row.task),false));
  }
  assert.equal(a.samples,samples.reduce((s,x)=>s+x.count,0));
  assert.equal(a.samples,972);
  assert.equal(b.n,120000000);assert.equal(b.groups,5);assert.equal(b.rounds,6);assert.equal(b.warmup,1);
  assert.deepEqual(b.rows.map(row=>row.task+' '+row.mode),['triangular gyeol','triangular x64','squares gyeol','squares x64']);
  const extended=b.rows.map(r=>{
    const prev=a.rows.find(p=>p.mode===r.mode&&p.task===r.task);
    assert.equal(prev.normalSHA256,r.normalSHA256);
    assert.equal(prev.timedSHA256,r.timedSHA256);
    return summarize(r,{blocks:b.groups,pairs:b.rounds},BigInt.asIntN(64,oracle(r.task,[b.n])),true);
  });
  assert.equal(b.samples,extended.reduce((s,x)=>s+x.count,0));
  assert.equal(b.samples,240);
  const ratios=tasks.map(name=>{
    const group=samples.filter(x=>x.task===name);
    const [gy,control]=group;
    const py=group.filter(x=>x.mode.startsWith('python'));
    const fastest=prop=>Math.min(...py.map(x=>x[prop]));
    return {name,calc:fastest('kernel')/gy.kernel,wall:fastest('wall')/gy.wall,prior:control.kernel/gy.kernel,
      wins:gy.groups.filter((n,i)=>n<control.groups[i]).length};
  });
  return {a,b,samples,extended,ratios};
}
