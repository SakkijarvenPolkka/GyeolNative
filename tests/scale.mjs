import assert from 'node:assert/strict';
import {session,seed,copy,ref,run} from './harness.mjs';
import {chain,wideExamples} from './smoke.mjs';
import {inspectPacked} from './pe.mjs';
const profiles=[seed,ref,copy],max=1048576;
const pad=n=>Array.from({length:n},(_,k)=>'fn pad'+k+'()->i64{return '+k+';}').join('\n')+'\n';
const args='abcd'.split('');
const main=(expr,k=0)=>'fn main('+args.slice(0,k).map(x=>x+':i64').join(',')+')->i64{return '+expr+';}';
function tokens(n){
  // Base program has 19 tokens including EOF. Each statement adds 4
  // tokens plus two per parenthesis pair and one per unary minus.
  let rest=n-19,statements='';
  while(rest>130){
    statements+='x='+'('.repeat(63)+'x'+')'.repeat(63)+';';
    rest-=130;
  }
  assert.ok(rest>=4);
  const depth=Math.floor((rest-4)/2);
  statements+='x='+'-'.repeat((rest-4)%2)+'('.repeat(depth)+'x'+')'.repeat(depth)+';';
  const src='fn main()->i64{var x:i64=0;'+statements+'return x;}';
  assert.equal(src.match(/[a-z0-9]+|->|[^\s]/g).length+1,n);
  return src;
}
function collide(n){
  const names=[];
  for(let i=0;names.length<n;i++){
    const name='field'+i;
    let h=0;for(const c of name)h=(h*131+c.charCodeAt(0))%347;
    if(h===345)names.push(name);
  }
  return names;
}

export function scale({test,fixture,compile,program,reject,remove,report,dir}){
  function valid(source,n,k,items,{modes=[false],compilers=[seed],packed=true,again=false}={}){
    const src=fixture(source);
    let last;
    for(const cc of compilers)for(const timed of modes){
      const a=compile(cc,src,timed);
      if(packed){
        last=inspectPacked(a.bytes,n,k,timed);
        report.packed++;
        report.unwind+=n;
        report.maxFile=Math.max(report.maxFile,a.bytes.length);
      }else{
        assert.notEqual(a.bytes.toString('ascii',64,73),'GYEOL-S10');
      }
      if(again){
        const b=compile(cc,src,timed);
        assert.ok(a.bytes.equals(b.bytes));remove(b.exe);report.reproduced++;
      }
      for(const [args,want] of items){program(a.exe,args,want,timed);report.scaleRuns++;}
      remove(a.exe);
    }
    remove(src);return last;
  }
  function invalid(source,code,where=null,all=false){
    const src=fixture(source);
    for(const cc of all?profiles:[seed])reject(cc,src,code,where);
    report.scaleRejected++;
    remove(src);
  }
  for(let k=0;k<=4;k++)for(const n of [9,16,64,128,256])test('layout '+k+' / '+n,()=>{
    const via='fn f(a:i64,b:i64,c:i64,d:i64)->i64{return a+b+c+d;}';
    const params=args.map((x,i)=>i<k?x:String(i+1)).join(',');
    const source=main('f('+params+')+pad'+(n-3)+'()',k)+pad(n-2)+via;
    valid(source,n,k,[[[1,2,3,4].slice(0,k),10+n-3]],{modes:[false,true],again:n===256});
  });
  for(const [name,src,args,want] of wideExamples())test('wide '+name,()=>{
    const n={ninth:9,full:256,cycle:256,body:1,large:1,arrays:1}[name];
    const result=valid(src,n,1,[[args,want]],{modes:[false,true],compilers:profiles});
    if(name==='full')report.chainTimedBytes=result.bytes;
  });
  test('all declarations collide, wrap to slot zero and resolve',()=>{
    const names=collide(255);
    const code=names.map((name,i)=>'fn '+name+'()->i64{return '+i+';}').join('\n');
    const src=main(names.map(n=>n+'()').join('+'))+code;
    valid(src,256,0,[[[],32385]],{compilers:profiles});
    invalid(src+'fn '+names.at(-1)+'()->i64{return 6;}','S301');
    invalid(main('missing()')+code,'S306');
  });
  test('legacy versions and exact function cap',()=>{
    valid(chain(8),8,1,[[[1],9]],{packed:false});
    invalid(chain(257),'S406',null,true);
    invalid(pad(256)+main('0'),'S406');
  });
  test('small and large source limit',()=>{
    const one=main('9'),padded=n=>' '.repeat(n-one.length)+one;
    valid(padded(65536),1,0,[[[],9]],{packed:false});
    valid(padded(65537),1,0,[[[],9]]);
    valid(padded(max),1,0,[[[],9]]);
    invalid(padded(max+1),'S401',null,true);
  });
  test('precise token cap, EOF included',()=>{
    valid(tokens(262144),1,0,[[[],0]]);
    const src=tokens(262145);
    invalid(src,'S401',{line:1,column:src.length+1,offset:src.length});
  });
  test('millionth byte and line after malformed input',()=>{
    invalid(' '.repeat(max-1)+'?','S101',{offset:max-1,line:1,column:max});
    invalid('\n'.repeat(max),'S308',{offset:max,line:max+1,column:1});
    invalid(Buffer.concat([Buffer.alloc(max-2,32),Buffer.from([0xe1,0x21])]),'S105',
      {offset:max-1,line:1,column:max});
    const bad='\ufeff// 한글\r\n'+' '.repeat(100003)+'?';
    invalid(bad,'S101',{offset:Buffer.byteLength(bad)-1,line:2,column:100004});
  });
  test('runtime byte columns beyond 99999 and seven digit line numbers',()=>{
    const fn='fn main()->i64{return 4/0;}';
    const offset=fn.indexOf('/')+1;
    valid('\n'.repeat(max-fn.length)+fn,1,0,[[[],'R001 '+(max-fn.length+1)+':'+offset+' ']]);
    const front='\ufeff// 결\r\n\r\n'+' '.repeat(1000000);
    valid(front+fn,1,0,[[[],'R001 3:'+(1000000+offset)+' ']]);
    const tail=main('codepoint_at("결",3)');
    valid(' '.repeat(1000000)+tail,1,0,[[[],'R006 1:'+(1000001+tail.indexOf('codepoint_at'))+' ']]);
  });
  test('recursive calls restore registers, snapshots and string identity',()=>{
    const text=pad(6)+
      'fn down(n:i64,a:[i64;2],s:str,d:i64)->[i64;2]{assert(byte_len(s)==3);if n==0{return a;}return up(n-1,array_replace(a,1,a[1]+d),s,d);}'+
      'fn up(n:i64,a:[i64;2],s:str,d:i64)->[i64;2]{assert(codepoint_count(s)==1);if n==0{return a;}return down(n-1,array_replace(a,0,a[0]+d),s,d);}'+
      'fn main(a:i64)->i64{let v:[i64;2]=[a,1];let b:[i64;2]=down(a,v,"결",3);assert(v[0]==a);return array_sum(b);}';
    valid(text,9,1,[[[0],1],[[1],5],[[466],1865],[[467],'R004 ']],{compilers:profiles,modes:[false,true]});
  });
  test('nested break and continue lists above token 8192',()=>{
    const body='fn main(x:i64)->i64{var r:i64=x;'+'r+=1;'.repeat(2500)+
      'for i in 0..11{if i==1{continue;}for j in 0..22{if j==3{break;}if j==1{continue;}r+=j;}if i==7{break;}}return r;}';
    valid(body,1,1,[[[0],2514]],{compilers:profiles});
  });
  test('array bounds, short circuit and handler addresses above id 12',()=>{
    const body=main('pick(a)',1)+pad(15)+'fn pick(a:i64)->i64{assert(a!=5);if a<0||[2][a]==0{return 3;}return 9;}';
    valid(body,17,1,[[[-1],3],[[0],9],[[4],'R007 '],[[5],'R008 ']],{modes:[false,true]});
  });
  test('recursive cycle never inlined even when not reachable from main',()=>{
    const p=pad(7)+'fn forever(x:i64)->i64{return forever(x);}'+main('12');
    valid(p,9,0,[[[],12]],{compilers:profiles});
  });
  test('invalid source in final function does not publish partial code',()=>{
    const text=main('0')+pad(254)+'fn end()->i64{return unknown;}';
    invalid(text,'S303',null,true);
    for(const hidden of ['packed_begin','packed_first','packed_seal','packed_end','fast_pass','emit','user_address']){
      invalid(main(hidden+'(2)')+pad(9),'S306');
    }
  });
  test('dynamic size fallback then exact body limit',()=>{
    function body(a,b,c){return 'fn main(x:i64)->i64{var v:i64=x;'+'v+=1;'.repeat(a)+'v+=x;'.repeat(b)+'v=2;'.repeat(c)+'return v;}';}
    const measure=(a,b,c)=>{
      const src=fixture(body(a,b,c)+' '.repeat(65536)),p=compile(seed,src);
      const len=inspectPacked(p.bytes,1,1,false).user[0].body;
      remove(p.exe);remove(src);
      return len;
    };
    const base=measure(0,0,0),i=measure(1,0,0)-base,j=measure(0,1,0)-base,k=measure(0,0,1)-base;
    for(const bytes of [4096,4097,65535,65536,65537]){
      let found=false;
      for(let c=0;c<7&&!found;c++)for(let b=0;b<7&&!found;b++){
        const a=(bytes-base-c*k-b*j)/i;
        if(a<0||!Number.isInteger(a))continue;
        const src=body(a,b,c);found=true;
        if(bytes>65536)invalid(src,'S405',null,true);
        else {
          const p=valid(src,1,1,[[[1],c?2:1+a+b]],{packed:bytes>4096});
          if(p)assert.equal(p.user[0].body,bytes);
        }
        report.bodyBoundaries.push(bytes);
      }
      assert.ok(found,'cannot synthesize '+bytes+' bytes');
    }
  });
  test('near-full image and total cap',()=>{
    // Proportional generated code, fit well under both lexer limits.
    const fn=(i,n)=>'fn huge'+i+'(x:i64)->i64{return x'+'/x'.repeat(n)+';}\n';
    const measure=n=>{
      const src=fixture(main('42')+fn(0,n)+' '.repeat(65536)),p=compile(seed,src);
      const len=inspectPacked(p.bytes,2,0,false).user[1].body;
      remove(p.exe);remove(src);return len;
    };
    const base=measure(0),step=measure(1)-base;
    const count=Math.floor((65536-base)/step);
    let src=main('42')+Array.from({length:63},(_,i)=>fn(i,count)).join('');
    const info=valid(src,64,0,[[[],42]]);
    assert.ok(info.rawCode>4000000);
    report.fullRawCode=info.rawCode;
    const big=fixture(src);
    assert.equal(run(seed,['run',big],0,dir).out,'42');remove(big);
    src+=fn(63,count)+fn(64,count);
    invalid(src,'S405');
  });
  test('compact and wide work in the same native batch',()=>{
    const a=fixture(main('7')+pad(20)),b=fixture(main('1')),c=fixture(main('false')+pad(18));
    const r=run(seed,['test',a,c,b,a],1,dir);
    assert.deepEqual(JSON.parse(r.out.split(/\r?\n/).at(-1)),{ok:false,total:4,failed:1});
    assert.ok(r.out.includes('"S305"'));
    for(const file of [a,b,c])remove(file);
  });
}
if(process.argv.includes('--scale'))session('scale',s=>{
  const report={packed:0,unwind:0,maxFile:0,scaleRuns:0,scaleRejected:0,reproduced:0,bodyBoundaries:[]};
  let n=0,failed=0;
  scale({...s,report,test:(name,fn)=>{
    n++;try{fn();}catch(e){failed++;console.error(name,e.stack);if(failed===3)throw e;}
  }});
  console.log(JSON.stringify({n,failed,...report}));if(failed)process.exitCode=1;
});
