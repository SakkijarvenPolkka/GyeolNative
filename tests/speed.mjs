import assert from 'node:assert/strict';
import {instructions} from '../win64/layout.mjs';
import {seed,ref,copy,session} from './harness.mjs';
const i64=x=>BigInt.asIntN(64,x);
const low=-(1n<<63n),high=-low-1n;
const rows=instructions(),bytes=id=>rows.subarray(id*32+1,id*32+1+rows[id*32]);
const profiles=[ref,copy,seed];
function divSource(d){
  const points=new Set([low,low+1n,low+2n,high,high-1n,high-2n,-1n,0n,1n]);
  for(const base of [-(high/d)*d,-1001n*d,-d,d,998n*d,(high/d)*d]){
    for(const off of [-1n,0n,1n])points.add(i64(base+off));
  }
  for(let i=1n;i<25n;i++)points.add(i64(i*347835624127301487n-8099167034110759n));
  const checks=Array.from(points,x=>'assert(verify('+x+','+x/d+','+x%d+','+d+'));').join('\n');
  return {count:points.size,source:
    'fn quotient(x:i64)->i64{return x/'+d+';}fn remainder(x:i64)->i64{return x%'+d+';}'+
    'fn verify(x:i64,q:i64,r:i64,d:i64)->bool{var a:i64=x;var b:i64=x;a/='+d+';b%='+d+';'+
    'return x/d==q && x%d==r && a==q && b==r && quotient(x)==q && remainder(x)==r && x/'+d+'==q && x%'+d+'==r && q*d+r==x;}'+
    'fn main()->i64{'+checks+'return '+points.size+';}'};
}
export function arithmetic({test,fixture,compile,program,remove,reject,report}){
  const divisors=[1,2,3,4,5,8,10,16,32,64,128,256,512,1024];
  for(const d of divisors)test('signed constant '+d,()=>{
    const info=divSource(BigInt(d)),src=fixture(info.source);
    const code=d===1?0:d===3?1115:d===5?1117:d===10?1119:1095+2*(Math.log2(d)-1);
    for(const cc of profiles){
      const p=compile(cc,src);
      program(p.exe,[],info.count);
      if(code){
        assert.equal(p.bytes.includes(bytes(code)),cc===seed);
        assert.equal(p.bytes.includes(bytes(code+1)),cc===seed);
      }
      report.divisionCases+=info.count;
      remove(p.exe);
    }
    remove(src);
  });
  const samples=[
    ['return n / 0;',[[-1,'R001 '],[0,'R001 ']]],
    ['return n % 0;',[[-1,'R001 '],[0,'R001 ']]],
    ['return n / -1;',[[low,low],[high,-high],[-9,9]]],
    ['return n % -1;',[[low,0],[high,0],[-9,0]]],
    ['return n/0003*5+n%0003;',[[-8,-12],[8,12]]],
    ['return (n/3)/5*10+n%4;',[[-22,-12],[22,12]]],
    ['return n/7+ n%7;',[[10,4],[-10,-4]]],
    ['var v:i64=n;v/=3+2; v%=2*3;return v;',[[23,4],[-23,-4]]],
    ['if n==0 || 9/n==0{return 8;}return n%3;',[[0,8],[-4,-1],[4,1]]],
    ['return n/(n-2);',[[2,'R001 '],[5,1]]],
    ['return n/1025+n%1025;',[[1030,6],[-1030,-6]]],
    ['return n / 00003 + n % 00003;',[[19,7],[-19,-7]]],
  ];
  for(const [body,items] of samples)test('fallback '+body,()=>{
    const src=fixture('fn main(n:i64)->i64{'+body+'}');
    for(const cc of profiles){
      const p=compile(cc,src);
      for(const [arg,want] of items){program(p.exe,[arg],want);report.arithmeticEdges++;}
      remove(p.exe);
    }
    remove(src);
  });
  for(const [expr,code] of [['true%4','S305'],['3/5[0]','S305'],['2%true','S305'],['10/9999999999999999999999','S104']]){
    test('invalid arithmetic '+expr,()=>{
      const src=fixture('fn main()->i64{return '+expr+';}');
      for(const cc of profiles)reject(cc,src,code);
      remove(src);
    });
  }
}

export function replacements({test,fixture,compile,program,remove,report,reject}){
  const start='fn main(k:i64)->i64{var a:[i64;4]=[7,11,13,17];let b:[i64;4]=a;';
  const tail='assert(b[0]==7 && b[3]==17 && array_sum(b)==48);return array_sum(a);}';
  const data=[
    ['a=array_replace(a,k,a[0]+1);',true,[[0,49],[3,39],[-1,'R007 '],[4,'R007 '],[high,'R007 ']]],
    ['a=array_replace(b,k,a[0]+1);',false,[[0,49],[3,39],[-1,'R007 ']]],
    ['a=(array_replace(a,k,a[0]+1));',false,[[0,49],[3,39]]],
    ['a=array_replace((a),k,a[0]+1);',false,[[0,49],[3,39]]],
    ['a=array_replace(a,k,4/0);',true,[[-1,'R001 '],[3,'R001 ']]],
    ['a=array_replace(a,8/0,a[-1]);',true,[[0,'R001 ']]],
    ['a=array_replace(a,k,a[9]);',true,[[-1,'R007 1:'+'0']]],
    ['a=array_replace(a,k,array_replace(a,0,55)[0]);',true,[[0,96],[3,86],[-1,'R007 ']],1],
    ['a=array_replace(array_replace(a,k,3),1,0);',false,[[0,33],[3,23],[4,'R007 ']],2],
    ['for i in 0..k{a=array_replace(a,i%4,a[i%4]+1);}',true,[[0,48],[1,49],[1024,1072]]],
  ];
  function count(image,pattern){
    let n=0;for(let p=0;(p=image.indexOf(pattern,p))!==-1;p+=pattern.length)n++;
    return n;
  }
  for(const [stmt,fast,cases,nested=0] of data)test('ownership '+stmt,()=>{
    const body=start+stmt+tail,src=fixture(body);
    for(const cc of profiles){
      const p=compile(cc,src);
      const stores=count(p.bytes,bytes(1083)),copies=count(p.bytes,bytes(1077));
      assert.equal(stores,Math.max(1,nested)+(fast?nested:0));
      const expected=2+stores+1-(fast&&cc===seed?2:0);
      assert.equal(copies,expected);
      if(fast&&cc===seed)report.copiesAvoided+=2;
      for(const [i,out] of cases){
        const want=out==='R007 1:0'?'R007 1:'+(body.indexOf('[9]')+1)+' ':out;
        program(p.exe,[i],want);report.rebindInvocations++;
      }
      remove(p.exe);
    }
    remove(src);
  });
  const programs=[
    ['fn id(a:[i64;4])->[i64;4]{return a;}'+start+'let saved:[i64;4]=id(a);a=array_replace(a,0,k);assert(saved[0]==7);'+tail,[[8,49],[0,41]]],
    ['fn array_replace(a:[i64;4],n:i64,t:i64)->[i64;4]{return [t,n,7,9];}'+start+'a=array_replace(a,k,5);'+tail,[[-1,20],[4,25]]],
    ['fn main(i:i64)->i64{var a:[i64;0]=[];a=array_replace(a,i,i);return 0;}',[[0,'R007 '],[-1,'R007 ']]],
    ['fn relay(a:[i64;4],n:i64)->[i64;4]{var v:[i64;4]=a;if n==0{return v;}let i:i64=n%4;v=array_replace(v,i,a[i]+1);return relay(v,n-1);}'+start+'a=relay(a,k);'+tail,[[0,48],[466,514],[467,'R004 ']]],
    ['fn main(k:i64)->i64{let t:str="결";var a:[i64;4]=[1,2,3,4];a=array_replace(a,k,codepoint_at(t,0));return a[k];}',[[3,44208],[-1,'R007 ']]],
    ['fn main(k:i64)->i64{var a:[i64;4]=[0;4];var b:[i64;4]=[1;4];a=b;b=array_replace(b,0,k);a=array_replace(a,1,b[0]);return a[0]+a[1]+b[1];}',[[5,7],[-1,1]]]
  ];
  for(const [text,cases] of programs)test('aliases and recursion '+text.slice(0,38),()=>{
    const src=fixture(text);
    for(const cc of profiles){
      const p=compile(cc,src);
      for(const [n,w] of cases){program(p.exe,[n],w);report.rebindInvocations++;}
      remove(p.exe);
    }
    remove(src);
  });
  for(const [text,c] of [
    ['let a:[i64;1]=[0];a=array_replace(a,0,1);','S304'],
    ['var a:[i64;4]=[1;4];a=array_replace(a,0,true);','S305'],
    ['var a:[i64;4]=[1;4];a=array_replace(a,0,5)[0];','S305'],
    ['var a:[i64;1023]=[7;1023];a=array_replace(a,0,1);a=array_replace(a,1,2);a=array_replace(a,2,3);','S410']
  ])test('error retained '+c,()=>{
    const src=fixture('fn main()->i64{'+text+'return 0;}');
    for(const cc of profiles)reject(cc,src,c);
    remove(src);
  });
}
export function vectors({test,fixture,compile,program,remove,report}){
  for(let first=0;first<1024;first+=32)test('vector group '+first+'..'+(first+31),()=>{
    let body='',checks='';
    for(let n=first;n<first+32;n++){
      const update=n?'v=array_replace(v,'+(n-1)+',x+19);':'';
      body+='fn sum'+n+'(x:i64)->i64{var v:[i64;'+n+']=[x;'+n+'];let b:[i64;'+n+']=v;'+update+
        'assert(array_sum(b)==x*'+n+');return array_sum(v);}';
      checks+='assert(sum'+n+'(x)==x*'+n+(n?'+19':'')+');';
    }
    const src=fixture(body+'fn main(x:i64)->i64{'+checks+'return '+first+';}');
    for(const cc of profiles){
      const p=compile(cc,src);
      assert.equal(p.bytes.includes(bytes(1090)),cc===seed);
      for(const v of [0n,-13n,high,low]){
        program(p.exe,[v],first);report.vectorRuns++;report.vectorChecks+=64;
      }
      remove(p.exe);
    }
    report.lengths+=32;
    remove(src);
  });
  for(const n of [0,1,2,4,13,14,15,16,17,18,19,20,31,32,33,62,63,64,255,256,512,1023]){
    test('constant sum '+n,()=>{
      const v=Array.from({length:n},(_,i)=>i64(high-BigInt(i)*73201973351777n));
      const want=i64(v.reduce((a,b)=>a+b,0n));
      const src=fixture('fn main()->i64{return array_sum(['+v.join(',')+']);}');
      for(const cc of profiles){
        const p=compile(cc,src);
        assert.equal(p.bytes.includes(bytes(1090)),cc===seed&&n>=16);
        program(p.exe,[],want);report.vectorRuns++;
        remove(p.exe);
      }
      remove(src);
    });
  }
}
if(process.argv.includes('--speed'))session('speed',s=>{
  const report={divisionCases:0,arithmeticEdges:0,copiesAvoided:0,rebindInvocations:0,vectorRuns:0,vectorChecks:0,lengths:0};
  let done=0;
  for(const fn of [arithmetic,replacements,vectors]){
    fn({...s,report,test:(n,f)=>{try{f();done++;}catch(e){console.error(n);throw e;}}});
    console.log(fn.name,done,JSON.stringify(report));
  }
});
