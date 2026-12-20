import assert from 'node:assert/strict';
import {session,seed} from './harness.mjs';
export function chain(n,cycle=false){
  return Array.from({length:n},(_,k)=>{
    const next=k===n-1?(cycle?'main(x+1)':'x+1'):'step'+(k+1)+'(x+1)';
    return 'fn '+(k?'step'+k:'main')+'(x:i64)->i64{return '+next+';}';
  }).join('\n');
}
export function wideExamples(){
  return [
    ['ninth',chain(9),[13],22],['full',chain(256),[13],269],
    ['cycle',chain(256,true),[0],'R004 '],
    ['body','fn main(x:i64)->i64{var v:i64=x;'+'v+=1;'.repeat(3000)+'return v;}',[7],3007],
    ['large',' '.repeat(150000)+'fn main(x:i64)->i64{return 99/x;}',[0],'R001 1:150030 '],
    ['arrays',' '.repeat(65536)+'fn main(x:i64)->i64{var v:[i64;2]=[x,3];v=array_replace(v,1,x+2);assert(v[0]==x);return array_sum(v)+byte_len("결");}',[7],19]
  ];
}
if(process.argv.includes('--smoke'))session('smoke',({fixture,compile,program,remove,reject})=>{
  for(const [name,text,args,want] of wideExamples()){
    const src=fixture(text);
    for(const timed of [false,true]){
      const p=compile(seed,src,timed);
      assert.equal(p.bytes.toString('ascii',64,73),'GYEOL-S10');
      program(p.exe,args,want,timed);
      console.log(name,timed,p.bytes.length,p.ms);
      remove(p.exe);
    }
    remove(src);
  }
  reject(seed,fixture(chain(257)),'S406');
});
