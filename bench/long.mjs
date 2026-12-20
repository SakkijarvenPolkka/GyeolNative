// Use the same binaries with longer loops. Output includes the wrapped
// square sum. No CPython run or build-time sample is added to this series.
import {writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {join} from 'node:path';
import {cpus} from 'node:os';
import assert from 'node:assert/strict';
import {home,seed,run,session} from '../tests/harness.mjs';
import {handImage} from './x64.mjs';
import {oracle} from '../tests/oracle.mjs';

const sha=b=>createHash('sha256').update(b).digest('hex');
assert.equal(process.argv.length,2);
const record={format:'gyeol-long-1',start:new Date().toISOString(),cpu:cpus()[0].model.trim(),n:120000000,
  groups:5,rounds:6,warmup:1,rows:[]};
session('long',({tmp,compile,dir})=>{
  const tasks=['triangular','squares'],runners=new Map();
  for(const task of tasks){
    const expected=String(BigInt.asIntN(64,oracle(task,[record.n])));
    const pairs=[];
    for(const mode of ['gyeol','x64']){
      const prep=timed=>{
        if(mode==='gyeol')return compile(seed,join(home,'examples',task+'.gy'),timed);
        const bytes=handImage(task,timed),exe=tmp('.exe');
        writeFileSync(exe,bytes,{flag:'wx'});
        return {bytes,exe};
      };
      const plain=prep(false),timer=prep(true);
      const row={mode,task,expected,normalSHA256:sha(plain.bytes),timedSHA256:sha(timer.bytes),blocks:[]};
      record.rows.push(row);
      function exec(timed){
        const p=run(timed?timer.exe:plain.exe,[record.n],0,dir);
        assert.equal(p.err,'');
        const lines=p.out.split(/\r?\n/);
        assert.equal(lines[0],expected);
        assert.equal(lines.length,timed?2:1);
        if(!timed)return {ms:p.elapsed,result:lines[0]};
        const [ticks,hz]=lines[1].split(' ').map(Number);
        assert.ok(ticks>0&&hz>0);
        return {ticks,hz,result:lines[0]};
      }
      pairs.push({row,exec});
    }
    runners.set(task,pairs);
  }
  for(let i=0;i<record.groups;i++){
    for(const task of i%2?[...tasks].reverse():tasks){
      const a=runners.get(task);
      for(const p of a){
        p.row.blocks.push({id:i,wall:[],kernel:[]});
        for(let k=0;k<record.warmup;k++){p.exec(false);p.exec(true);}
      }
      for(let k=0;k<record.rounds;k++)for(const timed of (i+k)%2?[true,false]:[false,true]){
        for(const p of (i+k+Number(timed))%2?[...a].reverse():a){
          p.row.blocks[i][timed?'kernel':'wall'].push(p.exec(timed));
        }
      }
    }
    console.log('group',i+1,'verified');
  }
});
record.finish=new Date().toISOString();
record.samples=record.rows.length*record.groups*record.rounds*2;
const file='long-'+record.start.replace(/[-:.]/g,'')+'.json';
writeFileSync(join(home,'bench',file),JSON.stringify(record,null,2)+'\n',{flag:'wx'});
console.log(JSON.stringify({file,samples:record.samples,start:record.start,finish:record.finish}));
