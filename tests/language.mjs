import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
const main=(s,args='')=>'fn main('+args+')->i64{'+s+'}';
const ret=(s,args='')=>main('return '+s+';',args);
const low=-(1n<<63n),high=-low-1n;
const i64=x=>BigInt.asIntN(64,x);
const sources=n=>Array.from({length:n},(_,i)=>'let z'+i+':i64='+i+';').join('');
const messages={R001:'division by zero',R004:'call stack limit reached',R006:'code point index out of range',R007:'array index out of range',R008:'assertion failed'};
function trap(source,code,at,number=1){
  let p=-1;
  for(let i=0;i<number;i++)p=source.indexOf(at,p+1);
  assert.ok(p>=0,at);
  const lines=source.slice(0,p).replace(/^\ufeff/,'').split(/\r\n|\r|\n/);
  return code+' '+lines.length+':'+(Buffer.byteLength(lines.at(-1))+1)+' '+messages[code];
}
export function language({test,seed,ref,copy,fixture,compile,run,home,report}){
  const example=name=>readFileSync(join(home,'examples',name+'.gy'),'utf8');
  function check(name,source,cases,timed=false,all=false){
    test(name,()=>{
      const src=fixture(source);
      const modes=[[seed,false],[ref,false]];
      if(timed)modes.push([seed,true]);
      if(all)modes.push([copy,false]);
      for(const [tool,time] of modes){
        assert.deepEqual(JSON.parse(run(tool,['check',src]).out),{ok:true});
        const file=compile(tool,src,time);
        report.languageImages++;
        for(const [args,expected] of cases){
          const error=typeof expected==='string'&&/^R\d+ /.test(expected);
          const result=run(file,args,error?2:0);
          report.languageRuns++;
          if(error){
            assert.deepEqual(result,{out:'',err:expected});
            report.languageErrors++;
          }else{
            assert.equal(result.err,'');
            const fields=result.out.split(/\s+/);
            assert.equal(fields[0],String(expected));
            assert.equal(fields.length,time?3:1);
            if(time)assert.ok(Number(fields[1])>=0 && Number(fields[2])>0);
          }
        }
      }
    });
  }
  check('signed range, equal or reversed',main('var t:i64=0;for i in a..b{t+=i;}return t;','a:i64,b:i64'),
    [[[-3,4],0],[[4,-3],0],[[9,9],0],[[7,10],24],[[low,low+2n],1],[[high-2n,high],-5],[[high,low],0]],true);
  check('range both ends, computed increment cannot overflow',example('bounds'),[[[],4]],true);
  check('endpoint variables changed in body',example('steps'),[[[-1],0],[[5],40],[[100],130]],true);
  check('early break before extremely distant endpoint',main('var t:i64=0;for i in -9223372036854775808..9223372036854775807{t+=1;if t==7{break;}}return t;'),[[[],7]]);
  check('continue advances before retest',example('filter'),[[[10,2],1],[[100,10],25],[[0,1],0],[[100,0],0],[[20,21],100]]);
  check('reusable local range names, whitespace and comments',main('var t:i64=0;for i in 0 // low\n .. 4 {t+=i;}for i in -1..1{ t+=i; }let i:i64=4;return t+i;'),[[[],9]]);
  check('bounds computed once in source order from immutable values',
    'fn id(v:i64)->i64{return v;}'+main('var l:i64=-2;var h:i64=4;var t:i64=0;for i in id(l)..id(h){h-=1;l+=1;t+=i;}return t*100+l*10+h;'),[[[],338]],true,true);
  const endpoints=main('var t:i64=0;for i in 1/a..[1,2][b]{t+=i;}return t;','a:i64,b:i64');
  check('lower bound evaluated before upper, including empty intervals',endpoints,[
    [[0,-1],trap(endpoints,'R001','/')],[[1,-1],trap(endpoints,'R007','[b]')],[[1,1],1],[[1,0],0]]);
  const deep='fn bound(x:i64)->i64{if x<1{return 0;}return 1+bound(x-1);}'+
    main('var t:i64=0;for i in bound(2)..bound(8){t+=i;}return t;');
  check('calls and recursion in both endpoints',deep,[[[],27]],true,true);
  const loop='var t:i64=0;for i in -1..10{if i<0{continue;}if i==3{continue;}if i==7{break;}if i==9{break;}t+=i;}return t;';
  for(const n of [0,4,5,6,7,14,29])check('loop slots '+n,main(sources(n)+loop),[[[],18]]);
  check('exactly 32 slots',main(sources(30)+'for i in 1..3{assert(i>0);}return z29;'),[[[],29]]);
  check('many nested range scopes',main(Array.from({length:16},(_,i)=>'for i'+i+' in 0..1{').join('')+
    'assert(i15==i0);'+'}'.repeat(16)+'return 8;'),[[[],8]]);
  check('maximum while nesting',main('while true{'.repeat(47)+'break;'+'}break;'.repeat(46)+'}return 2;'),[[[],2]]);
  for(const testExpr of ['i<n','i+0<n']){
    const program=main('var i:i64=0;var t:i64=0;while '+testExpr+'{i+=1;if i==1{continue;}if i==3{continue;}if i==8{break;}if i==10{break;}t+=i;}return t;','n:i64');
    check('while optimized and general '+testExpr,program,[[[0],0],[[2],2],[[20],24]],true);
  }
  const nested=main('var total:i64=0;for a in 0..10{if a==5{break;}for b in 0..8{if b==2{continue;}if b==4{break;}total+=a*10+b;}if a==1{continue;}total+=1000;}return total;');
  check('break and continue restore outer lists',nested,[[[],4320]],true);
  check('both branches exit current loop body',
    main('var t:i64=0;for i in 0..8{t+=1;if i==4{break;}else{continue;}}return t;'),[[[],5]]);
  check('generic while has no fallthrough in body',main('var t:i64=0;while t<20{t+=1;if t==5{break;}else{continue;}}return t;'),[[[],5]]);
  check('while with one blocking return branch',main('for i in 0..n{if i==2{return i;}else{continue;}}return -1;','n:i64'),[[[1],-1],[[5],2]]);
  const contexts=main('var break:i64=1;var continue:i64=2;var for:i64=3;var in:i64=4;var assert:i64=5;break+=1;continue-=1;for*=2;in/=2;assert%=3;return break+continue+for+in+assert;');
  check('context words outside control positions',contexts,[[[],13]]);
  check('old names including assert are callable in expressions',
    ['min','max','array_sum','array_contains','array_find','assert','for'].map(n=>'fn '+n+'(x:i64)->i64{return x+1;}').join('')+
    ret('min(max(array_sum(array_contains(array_find(assert(for(1)))))))'),[[[],8]]);
  const opCases=[[high,1n],[low,-1n],[-17n,5n],[17n,-5n],[-17n,-5n],[0n,4n],[5n,0n],[low,low],[high,high]];
  const ops={'+':(a,b)=>a+b,'-':(a,b)=>a-b,'*':(a,b)=>a*b,'/':(a,b)=>a/b,'%':(a,b)=>a%b};
  for(const [op,fn] of Object.entries(ops))for(const slots of [0,8]){
    const src=main(sources(slots)+'var v:i64=a;v'+op+'=b;return v;','a:i64,b:i64');
    check('compound '+op+' slots '+slots,src,opCases.map(([a,b])=>[[a,b],b===0n&&'/%'.includes(op)?trap(src,'R001',op+'='):i64(fn(a,b))]),!slots);
  }
  check('compound assignment uses whole RHS and prior value',
    'fn add(x:i64,y:i64)->i64{return x+y;}'+main('var t:i64=4;t*=add(t,2)+1;t-=t/7+3;t+=t*t;return t;'),[[[],462]],true,true);
  check('same variable on both sides',main('var t:i64=3;t+=t;t*=t;t-=t;return t;'),[[[],0]]);
  const before=main('var t:i64=3;t/=[0][i];return t;','i:i64');
  check('RHS error precedes compound zero trap',before,[[[-1],trap(before,'R007','[i]')],[[0],trap(before,'R001','/=')]]);
  check('division and remainder preserve signs',example('integer'),[[[-17,5],-5],[[17,-5],-8],[[0,1],8],[[1,0],'R001 6:11 division by zero']]);
  for(const op of Object.keys(ops))test('compound result and byte equivalence '+op,()=>{
    const wrap=rhs=>main('var v:i64=x;'+rhs+';return v;','x:i64,y:i64');
    const now=fixture(wrap('v'+op+'=y')),then=fixture(wrap('v=v'+op+'y'));
    for(const cc of [seed,ref]){
      const one=compile(cc,now),two=compile(cc,then);
      if('+-*'.includes(op))assert.ok(readFileSync(one).equals(readFileSync(two)));
      for(const [x,y] of opCases.filter(([,y])=>y!==0n)){
        assert.deepEqual(run(one,[x,y]),run(two,[x,y]));
      }
      report.loopProfiles++;
    }
  });
  const paired=[[low,high],[high,low],[-2n,-2n],[-4n,-1n],[0n,0n],[3n,9n]];
  for(const op of ['min','max']){
    check(op+' signed ordering',ret(op+'(a,b)','a:i64,b:i64'),paired.map(([a,b])=>[[a,b],(op==='min'?a<b:a>b)?a:b]),true);
  }
  const both=ret('max(5/a,min([1][b],8))','a:i64,b:i64');
  check('min and max keep left-to-right error order',both,[[[0,2],trap(both,'R001','/')],[[1,2],trap(both,'R007','[b]')],[[1,0],5]]);
  check('array_sum uses modular addition and identity zero',example('empty'),[[[],0]],true);
  check('find returns first position and -1 for absence',example('search'),[[[9],0],[[-3],1],[[42],3],[[4],5],[[0],4],[[7],-1]],true);
  check('find and contains on i64 boundaries',main('let a:[i64;4]=[x,-1,0,x];if array_contains(a,y){return array_find(a,y);}return -1;','x:i64,y:i64'),
    [[[low,low],0],[[low,high],-1],[[high,high],0],[[high,-1],1],[[high,0],2]]);
  check('large array first and last elements',
    main('let a:[i64;1023]=array_replace([0;1023],1022,7);assert(array_find(a,7)==1022);assert(!array_contains(a,-1));assert(array_sum(a)==7);return array_find(a,0);'),[[[],0]],true);
  const call='fn pair(x:i64)->[i64;2]{return [x,x+1];}'+ret('array_find(pair(10),array_sum(pair(5)))');
  check('earlier array survives another call',call,[[[],1]],true,true);
  const empty=ret('array_find([1/a;0],42/b)','a:i64,b:i64');
  check('empty search still evaluates both operands',empty,[[[0,0],trap(empty,'R001','/')],[[1,0],trap(empty,'R001','/',2)],[[1,1],-1]]);
  const quick=main('assert(true||array_find([1/0],7)==0);assert(!(false&&[0][-1]==0));return 3;');
  check('assert preserves short circuit',quick,[[[],3]],true);
  const encoding='\ufeff// utf8\r\nfn main(n:i64)->i64{\r let t:str="결🙂";assert(n>0);return codepoint_count(t);}';
  check('BOM, CR and UTF-8 byte columns',encoding,[[[0],trap(encoding,'R008','assert')],[[1],2]],true);
  const multi=main('assert(i!=1);assert([1][j]==1);assert(i!=3);return 9;','i:i64,j:i64');
  check('first failing assertion or operand determines location',multi,[[[1,-1],trap(multi,'R008','assert')],[[2,-1],trap(multi,'R007','[j]')],[[3,0],trap(multi,'R008','assert',3)],[[4,0],9]],true);
  const recursive=example('recurse');
  check('recursive values, assertion and stack boundary',recursive,[[[-1],trap(recursive,'R008','assert')],[[0],0],[[466],1],[[467],trap(recursive,'R004','fill')]],true,true);
  const mutual='fn a(n:i64,t:str)->str{assert(byte_len(t)>0);if n==0{return t;}return b(n-1,t);}'+
    'fn b(n:i64,t:str)->str{assert(codepoint_count(t)==3);if n==0{return t;}return a(n-1,t);}'+
    main('let t:str=a(k,"결");assert(byte_len(t)==9&&t!="결");return codepoint_count(t);','k:i64');
  check('mutual recursion, decomposed Hangul and assertion handlers',mutual,[[[466],3],[[467],trap(mutual,'R004','b(n:')]],true);
  check('histogram leaves initial array intact',example('histogram'),[[[-2],0],[[0],0],[[10],23],[[500000],1250000]],true);
  check('assertion shape selected before array shape',main('assert(true);let a:[i64;2]=[x,x+1];return array_sum(a);','x:i64'),[[[10],21]]);
  check('array shape selected before assertion shape',main('let a:[i64;2]=[x,x+1];assert(array_sum(a)==21);return a[0];','x:i64'),[[[10],10]]);
}
