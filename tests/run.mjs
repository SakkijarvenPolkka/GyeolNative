import assert from 'node:assert/strict';
import {join} from 'node:path';
import {readFileSync} from 'node:fs';
import {home,seed,ref,copy,run,session} from './harness.mjs';
import {scale} from './scale.mjs';
import {arithmetic,replacements,vectors} from './speed.mjs';
import {applications,differential} from './applications.mjs';
import {language} from './language.mjs';
import {negative} from './negative.mjs';

const spec=JSON.parse(readFileSync(join(home,'docs','language.json'),'utf8'));
const cases={histogram:[[10],23],search:[[9],0],filter:[[100,10],25],steps:[[5],40],
  integer:[[-17,5],-5],bounds:[[],4],empty:[[],0],guard:[[1],44208],recurse:[[466],1],check:[[],0]};
for(const [profile,exe] of [['--default',seed],['--reference',ref],['--copy-leaf',copy]]){
  const p=run(process.execPath,['bootstrap.mjs',profile]);
  assert.equal(JSON.parse(p.out).version,spec.version);
  assert.equal(run(exe,['--version']).out,spec.version);
}
const stats={version:spec.version,passed:0,failed:0,languageImages:0,languageRuns:0,languageErrors:0,loopProfiles:0};
function test(name,f){
  try{f();stats.passed++;}
  catch(e){console.error('FAIL '+name+'\n'+e.stack);stats.failed++;}
}
session('checks',s=>{
  const ctx={test,home,seed,ref,copy,fixture:s.fixture,report:stats,
    compile:(cc,src,timed)=>s.compile(cc,src,timed).exe,
    run:(file,args,status)=>{const {out,err}=run(file,args,status,s.dir);return {out,err};},
    reject:(code,src,ignored,location)=>s.reject(seed,s.fixture(src),code,location)};
  for(const [example,[args,want]] of Object.entries(cases)){
    test('example '+example,()=>{
      const src=join(home,'examples',example+'.gy');
      const a=s.compile(seed,src),b=s.compile(seed,src);
      assert.ok(a.bytes.equals(b.bytes));
      s.program(a.exe,args,want);
      assert.equal(run(seed,['run',src,...args],0,s.dir).out,String(want));
      assert.equal(JSON.parse(run(seed,['build',src,'-o',a.exe],1,s.dir).out).code,'S503');
      assert.ok(readFileSync(a.exe).equals(a.bytes));
    });
  }
  for(const [name,item] of Object.entries({...spec.builtins,...spec.statements})){
    test('contract '+name,()=>{
      const src=s.fixture(spec.exampleTemplate.replace('$'+'{body}',item.body));
      const image=s.compile(seed,src);
      s.program(image.exe,[],item.expected);
    });
  }
  for(const code of spec.diagnostics.codes)test('explain '+code,()=>{
    const info=JSON.parse(run(seed,['explain',code]).out);
    assert.equal(info.code,code);assert.ok(info.message.length>10);
  });
  test('batch test command',()=>{
    const names=['check','bounds','empty'].map(n=>join(home,'examples',n+'.gy'));
    const r=run(seed,['test',...names],0,s.dir);
    assert.deepEqual(JSON.parse(r.out.split(/\r?\n/).at(-1)),{ok:true,total:3,failed:0});
  });
  language(ctx);
  negative(ctx);
});
console.log('Base language tests',stats.passed);
Object.assign(stats,{divisionCases:0,arithmeticEdges:0,copiesAvoided:0,rebindInvocations:0,vectorRuns:0,vectorChecks:0,lengths:0,
  packed:0,unwind:0,maxFile:0,scaleRuns:0,scaleRejected:0,reproduced:0,bodyBoundaries:[],
  handRuns:0,demos:0,parserRuns:0,gridRuns:0,packingRuns:0,differentialRuns:0,previousRuns:0});
for(const fn of [applications,scale,arithmetic,replacements,vectors,differential]){
  const before=stats.passed;
  session(fn.name,s=>fn({...s,test,report:stats}));
  console.log(fn.name,stats.passed-before,'passed, cumulative failures',stats.failed);
}
console.log(JSON.stringify(stats));
if(stats.failed)process.exitCode=1;
