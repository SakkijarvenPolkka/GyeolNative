import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {home,session,seed} from '../tests/harness.mjs';
import {variant} from './variant.mjs';
import {handImage} from './x64.mjs';
const sha=b=>createHash('sha256').update(b).digest('hex');
const median=v=>{const s=[...v].sort((a,b)=>a-b);return (s[Math.floor(s.length/2)]+s[Math.floor((s.length-1)/2)])/2;};
const record='multiply-20261220T062906167Z.json';
export function verifyMultiply(){
  const raw=JSON.parse(readFileSync(join(home,'bench',record),'utf8'));
  assert.equal(raw.input,120000000);assert.equal(raw.format,'gyeol-multiply-1');
  assert.equal(raw.blocks,7);assert.equal(raw.rows.length,6);
  assert.equal(raw.rounds,6);assert.equal(raw.warmup,1);assert.equal(raw.builds,3);
  const report={samples:0,matched:0,rows:[]};
  const docs=readFileSync(join(home,'bench','MULTIPLY.md'),'utf8');
  variant(candidate=>session('validate',s=>{
    const compilers={candidate,current:seed};
    for(const [profile,file] of Object.entries(compilers))assert.equal(raw.compiler[profile],sha(readFileSync(file)));
    const n=BigInt(raw.input);
    for(const [i,row] of raw.rows.entries()){
      const mode=['current','candidate','hand'][i%3],task=i<3?'triangular':'squares';
      assert.equal(row.mode,mode);assert.equal(row.task,task);assert.equal(row.blocks.length,7);
      const answer=BigInt.asIntN(64,i<3?n*(n+1n)/2n:n*(n+1n)*(2n*n+1n)/6n);
      assert.equal(row.result,String(answer));
      const src=join(home,'examples',task+'.gy');assert.equal(row.source,sha(readFileSync(src)));
      for(const timed of [false,true]){
        const p=mode==='hand'?{bytes:handImage(task,timed)}:s.compile(compilers[mode],src,timed);
        assert.equal(sha(p.bytes),row[timed?'timed':'normal']);
        if(!timed)assert.equal(row.bytes,p.bytes.length);
        if(mode!=='hand'&&task==='squares')assert.ok(p.bytes.includes(Buffer.from(row.inner,'hex')));
        if(p.exe){
          s.program(p.exe,[raw.input],answer,timed);s.remove(p.exe);
        }
        report.matched++;
      }
      const calc=p=>1000*p.ticks/p.hz;
      for(const b of row.blocks){
        assert.equal(b.compile.length,mode==='hand'?0:3);
        assert.equal(b.total.length,6);assert.equal(b.calculation.length,6);
        for(const ms of [...b.compile,...b.total])assert.ok(Number.isFinite(ms)&&ms>0);
        for(const m of b.calculation)assert.ok(Number.isSafeInteger(m.ticks)&&m.ticks>0&&m.hz>0);
        report.samples+=b.compile.length+b.total.length+b.calculation.length;
      }
      const b=mode==='hand'?'—':median(row.blocks.flatMap(v=>v.compile)).toFixed(3);
      const t=median(row.blocks.flatMap(v=>v.total)).toFixed(3);
      const k=median(row.blocks.flatMap(v=>v.calculation.map(calc))).toFixed(3);
      const line='| '+[task,mode,b,t,k,row.bytes].join(' | ')+' |';
      assert.ok(docs.includes(line),line);
      report.rows.push({task,mode,build:b,total:t,calculation:k});
    }
  }));
  assert.equal(raw.rows[0].normal,raw.rows[1].normal);
  assert.equal(raw.rows[0].timed,raw.rows[1].timed);
  assert.notEqual(raw.rows[3].normal,raw.rows[4].normal);
  assert.equal(report.samples,588);assert.equal(report.matched,12);
  return report;
}
if(process.argv[1]&&resolve(process.argv[1])===fileURLToPath(import.meta.url))console.log(JSON.stringify(verifyMultiply()));
