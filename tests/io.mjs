import assert from 'node:assert/strict';
import {readFileSync,existsSync,readdirSync,writeFileSync} from 'node:fs';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {run,session,seed,ref,copy,home,build} from './harness.mjs';
import {inspectPacked} from './pe.mjs';

export const examples={"echo":[["결🌱"],"결🌱\n7\n2",[]],"hello":[["세계"],"안녕하세요\n세계",[]],"calc":[[" 2 + 3 * (9 - 4) "],"17",["text","decimal","expression"]],"occurrences":[["결이 좋은 결"],"true\ntrue\n0\n2",["text"]],"number":[["-9223372036854775808"],"-9223372036854775808",["text","decimal"]]};
export const version='0.2.0-preview.11';
const modes=[seed,ref,copy],json=s=>JSON.parse(s.out);
const normalize=s=>s.replaceAll('\r\n','\n');
const example=n=>join(home,'examples',n+'.gy');
export const sources=n=>[example(n),...examples[n][2].map(lib=>join(home,'stdlib',lib+'.gy'))];
export function linked(s,cc,units,timed=false){
  const exe=s.tmp('.exe'),a=['build-many',...(timed?['--timed']:[]),'-o',exe,...units];
  const c=run(cc,a,0,s.dir);
  assert.equal(c.err,'');assert.deepEqual(json(c),{ok:true});
  return {exe,ms:c.elapsed,bytes:readFileSync(exe)};
}
export function checkOutput(p,want,timed=false){
  assert.equal(p.err,'');
  const lines=normalize(p.out).split('\n');
  if(timed)assert.match(lines.pop(),/^[0-9]+ [1-9][0-9]*$/);
  assert.equal(lines.join('\n'),want);
}
export const freshReport=()=>({layouts:0,unwindEntries:0,ioRuns:0,textInputs:0,textCli:0,unitErrors:0,
  multiRejects:0,multiRuns:0,linkedCore:0,linkedBytes:0,demoRuns:0,calcRuns:0,decimalRuns:0,textRuns:0});
export function ioProfiles(s){
  const {test,fixture,dir,report,compile,remove}=s;
  const typed=['a','b','c','d'];
  for(const unit of [false,true])for(let k=0;k<=5;k++)for(const timed of [false,true]){
    const text=k===5,parameters=text?'arg:str':typed.slice(0,k).map(x=>x+':i64').join(',');
    const result=unit?'unit':'i64',sum=text?'codepoint_count(arg)':typed.slice(0,k).join('+')||'0';
    const args=text?['한🙂a']:[3,-5,7,12].slice(0,k),expected=text?3:args.reduce((a,b)=>a+b,0);
    test('full I/O template '+[k,result,timed].join('/'),()=>{
      const source=fixture('fn main('+parameters+')->'+result+'{'+
        'let n:i64='+sum+';print(n);print(n=='+expected+');print("결");'+
        (unit?'return;':'return n+7;')+'}');
      for(const cc of modes){
        const a=compile(cc,source,timed);
        const packed=inspectPacked(a.bytes,1,text?1:k,timed,true);
        assert.equal(a.bytes.includes(Buffer.from('__wgetmainargs\0')),text);
        assert.equal(a.bytes.includes(Buffer.from('__getmainargs\0')),!text);
        assert.equal(a.bytes.includes(Buffer.from('WideCharToMultiByte\0')),text);
        assert.ok(a.bytes.includes(Buffer.from('WriteConsoleW\0')));
        assert.ok(a.bytes.includes(Buffer.from('WriteFile\0')));
        assert.ok(packed.bytes>0);
        report.unwindEntries+=1+(k===0?10:11);
        const want=expected+'\ntrue\n결'+(unit?'':'\n'+(expected+7));
        checkOutput(run(a.exe,args,0,dir),want,timed);report.ioRuns++;
        const bad=run(a.exe,[...args,9],2,dir);assert.match(bad.err,/^R002 /);
        assert.equal(bad.out,'');report.ioRuns++;
        remove(a.exe);
      }
      report.layouts++;
    });
  }
  for(const [body,want] of [
    ['fn main()->unit{}',''],
    ['fn main()->unit{return;}',''],
    ['fn main()->unit{noop();}fn noop()->unit{}',''],
    ['fn main()->unit{out(-1);out(4);}fn out(n:i64)->unit{if n<0{return;}print(n);}','4'],
    ['fn main()->unit{print(0);print("x\\0y");print(false);print("done");}','0\nx\0y\nfalse\ndone'],
    ['fn main()->unit{print("a\\nb\\t\\\\\\"c");print(-9223372036854775808);}','a\nb\t\\"c\n-9223372036854775808'],
    ['fn print(n:i64)->i64{return n+3;}fn main()->unit{print(print(5));}','8'],
    ['fn main()->unit{let unit:i64=77;print(unit);}','77'],
    ['fn main()->unit{print(1);print(2);print("100% %s");}','1\n2\n100% %s'],
    ['fn main()->unit{display(1,2,3,4);}fn display(a:i64,b:i64,c:i64,d:i64)->unit{print(a+b*10+c*100+d*1000);}','4321'],
    ['fn main()->unit{print(f(1)+f(2)*f(3));}fn f(n:i64)->i64{print(n);return n;}','1\n2\n3\n7'],
    ['fn main()->unit{print(false&&f());print(true||f());}fn f()->bool{print(999);return true;}','false\ntrue'],
    ['fn main()->unit{print(true&&f());print(false||f());}fn f()->bool{print("ok");return false;}','ok\nfalse\nok\nfalse'],
    ['fn main()->unit{for i in 0..5{if i==1{continue;}if i>3{break;}print(i);}}','0\n2\n3'],
    ['fn main()->unit{walk(3);}fn walk(n:i64)->unit{if n<=0{return;}print(n);walk(n-1);print(-n);}','3\n2\n1\n-1\n-2\n-3'],
    ['fn main()->unit{show([1,2+3,4]);}fn show(v:[i64;3])->unit{print(array_sum(v));}','10']
  ])test('procedure '+body.slice(0,48),()=>{
    const src=fixture(body);
    for(const timed of [false,true]){
      const a=compile(seed,src,timed);
      checkOutput(run(a.exe,[],0,dir),want,timed);report.ioRuns++;
      remove(a.exe);
    }
    const p=run(seed,['run',src],0,dir);checkOutput(p,want);report.ioRuns++;
  });
  test('already printed text survives a later fault',()=>{
    const src=fixture('fn main()->unit{print("first");assert(false);print("lost");}');
    for(const timed of [false,true]){
      const p=compile(seed,src,timed);
      const a=run(p.exe,[],2,dir);
      assert.equal(a.out,timed?'':'first');assert.match(a.err,/^R008 1:32 /);
      report.ioRuns++;remove(p.exe);
    }
  });
  for(const [code,bad] of [
    ['S202','fn main(x:unit)->unit{}'],
    ['S202','fn main()->unit{var x:unit=1;}'],
    ['S308','fn main(x:str,y:i64)->i64{return y;}'],
    ['S308','fn main(x:i64,y:str)->unit{}'],
    ['S308','fn main(a:str,b:str)->unit{}'],
    ['S308','fn main()->str{return "";}'],
    ['S308','fn main()->bool{return false;}'],
    ['S308','fn main(x:bool)->unit{}'],
    ['S305','fn main()->unit{print([1,2]);}'],
    ['S307','fn main()->unit{print();}'],
    ['S307','fn main()->unit{print(1,2);}'],
    ['S201','fn main()->unit{print(1)}'],
    ['S317','fn main()->unit{return 1;}'],
    ['S317','fn foo()->unit{}fn main()->i64{return foo();}'],
    ['S317','fn foo()->unit{}fn main()->unit{print(foo());}'],
    ['S317','fn foo()->unit{}fn main()->unit{let x:bool=foo();}'],
    ['S317','fn f()->i64{return 0;}fn main()->unit{f();}'],
    ['S317','fn f()->unit{}fn main()->unit{if f(){return;}}'],
    ['S306','fn main()->unit{unknown();}'],
    ['S310','fn main()->unit{return;print(1);}'],
    ['S307','fn f(a:i64)->unit{}fn main()->unit{f();}'],
    ['S305','fn f(a:i64)->unit{}fn main()->unit{f(true);}'],
    ['S201','fn f()->unit{}fn main()->unit{f()}'],
    ['S309','fn main()->i64{}']
  ])test('invalid '+bad,()=>{
    s.reject(seed,fixture(bad),code);report.unitErrors++;
  });
}

export function unicode(s){
  const {test,fixture,compile,remove,dir,report}=s;
  const texts=['','a','결','결','결🌱','네이티브 도구','🙂𐀀','中文','é','é','नमस्ते','\ufeffstart','끝\ufeff',
    '💡문자🙂','1+2*3','50% complete','--timed','--help','-o','-1','*?.gy','  a\tb  ','   ','"','""',
    '\\','\\\\','\\a\\',' a"b ','hello \\','a \\"b"','a \\\\"b\\\\','a \\\\\\"b\\\\\\','a\nb','x\ry',
    '& < > | ; $(1) %PATH%','가'.repeat(7000),'🐋'.repeat(6000),'a'.repeat(28000)];
  const src=fixture('fn same(a:str,b:str)->bool{return a==b;}'+
    'fn select(s:str,b:bool)->str{if b{return s;}return "결";}'+
    'fn bounce(s:str,n:i64)->str{if n==0{return s;}return bounce(s,n-1);}'+
    'fn main(s:str)->unit{let t:str=bounce(s,10);print(t);print(byte_len(t));print(codepoint_count(t));'+
    'print(same(s,"결"));print(t!="결");print(select(t,true)==s);print(select(t,false)==s);'+
    'print(s=="");print(s=="결🌱");if codepoint_count(s)>0{print(codepoint_at(t,0));print(codepoint_at(t,codepoint_count(t)-1));}}');
  const binaries=modes.map(cc=>compile(cc,src));
  for(const [i,t] of texts.entries())test('UTF-16 argv '+i,()=>{
    const u=Array.from(t),want=[t,Buffer.byteLength(t),u.length,t==='결',t!=='결',true,t==='결',t==='',t==='결🌱'];
    if(u.length)want.push(u[0].codePointAt(0),u.at(-1).codePointAt(0));
    // Piped strings must preserve input bytes. Only print adds CRLF.
    for(const {exe} of binaries){
      const p=run(exe,[t],0,dir);assert.equal(p.err,'');assert.equal(p.out,want.join('\r\n'));
      report.textInputs++;
    }
    const p=run(seed,['run-text',src,t],0,dir);
    assert.equal(p.err,'');assert.equal(p.out,want.join('\r\n'));report.textCli++;
  });
  for(const p of binaries)remove(p.exe);
  for(const [label,text,want] of [
    ['inline equality','fn eq(a:str,b:str)->bool{return a==b;}fn main(s:str)->unit{let t:str="결";print(eq(s,t));print(s!=t);}','true\nfalse'],
    ['spilled text','fn main(s:str)->unit{let a:i64=1;let b:i64=2;let c:i64=3;let d:i64=4;let e:i64=5;let f:i64=6;var g:str=s;print(g);g="x";print(s);print(g);}','결\n결\nx'],
    ['return through multiple args','fn select(a:i64,b:bool,c:str,d:str)->str{if b&&a<10{return d;}return c;}fn main(s:str)->unit{print(select(6,true,"X",s));print(select(51,false,s,"Y"));}','결\n결'],
    ['matching prefix','fn main(s:str)->unit{print("결X"==s);print(s=="결\\0");print("결"==s);print(s!="결");}','false\nfalse\ntrue\nfalse'],
    ['variable selection','fn main(s:str)->unit{var x:str="";for i in 0..4{if i%2==0{x=s;}else{x="결";}print(x==s);}}','true\ntrue\ntrue\ntrue'],
    ['indexed dynamic scalar','fn main(s:str)->i64{return codepoint_at(s,0);}','44208']
  ])test(label,()=>{
    const f=fixture(text);
    for(const cc of modes){
      const p=compile(cc,f);checkOutput(run(p.exe,['결'],0,dir),want);
      report.textInputs++;remove(p.exe);
    }
  });
  for(const [label,arg,index] of [['negative','abc',-1],['at end','결',3],['empty','',0],['huge','🙂','9223372036854775807']])
    test('text bounds '+label,()=>{
      const f=fixture('fn main(s:str)->i64{return codepoint_at(s,'+index+');}');
      const p=run(seed,['run-text',f,arg],2,dir);
      assert.match(p.err,/^R006 1:28 /);assert.equal(p.out,'');report.textCli++;
    });
  const numeric=fixture('fn main(n:i64)->i64{return n;}');
  for(const args of [['run-text',src],['run-text',src,'a','b'],['run-text',numeric,'1'],['run',src,3],
    ['run',src]]){
    test('wrong CLI '+args[0]+' '+args.length,()=>{
      const p=run(seed,args,1,dir);assert.deepEqual(json(p),{ok:false,code:'S500'});report.textCli++;
    });
  }
  test('test batches reset the ABI and the output template',()=>{
    const a=fixture('fn main()->unit{print("가");}'),b=fixture('fn main()->i64{return 42;}');
    const p=run(seed,['test',a,b,a],0,dir);
    assert.equal(p.err,'');assert.deepEqual(normalize(p.out).split('\n'),[
      '{"test":1}','가','{"test":1,"exit":0}','{"test":2}','42','{"test":2,"exit":0}',
      '{"test":3}','가','{"test":3,"exit":0}','{"ok":true,"total":3,"failed":0}']);
  });
}

export function multi(s){
  const {dir,test,fixture,remove,tmp,report}=s;
  const valid='fn main()->i64{return 42;}',a=fixture(valid),empty=fixture(''),bom=fixture('\ufeff');
  const primary=fixture('fn main(n:i64)->i64{return double(n);}// no final newline'),
    twice='\ufeff// 두 배\r\nfn double(x:i64)->i64 {\r\n    return x * 2;\r\n}',product=fixture(twice);
  function reject(units,code,location){
    for(const op of ['check-many','build-many']){
      const dest=tmp('.exe'),args=op==='check-many'?[op,...units]:[op,'-o',dest,...units];
      const p=run(seed,args,1,dir);assert.equal(p.err,'');
      assert.deepEqual(json(p),{ok:false,code,...location},args.join(' '));
      assert.ok(!existsSync(dest));remove(dest);report.multiRejects++;
    }
  }
  function point(fileIndex,line,column,offset){
    return {fileIndex,line,column,offset};
  }
  function verify(units,args,want,cc=seed,timed=false){
    const p=run(cc,['check-many',...units],0,dir);assert.deepEqual(json(p),{ok:true});
    const b=linked(s,cc,units,timed);
    s.program(b.exe,args,want,timed);report.multiRuns++;remove(b.exe);
  }
  for(const [i,units] of [[a],[empty,a,empty],[bom,bom,a],[a,bom,empty,bom],[primary,product],[product,primary],
    [empty,bom,product,bom,primary,empty],Array(63).fill(empty).concat([a])].entries()){
    test('unit map '+i,()=>{
      for(const timed of [false,true])verify(units,units.includes(primary)?[21]:[],42,seed,timed);
    });
  }
  for(const [j,eol] of ['\r','\n','\r\n',''].entries()){
    for(const withBom of [false,true])test('UTF-8 byte position '+j+'/'+withBom,()=>{
      const prefix=(withBom?'\ufeff':'')+'// 한국어\r\nfn double(x:i64)->i64 {\r    print("결"); return ';
      const bad=fixture(prefix+'xx;\n}');
      const first=fixture('fn main(n:i64)->i64{return double(n);}// hi'+eol);
      reject([first,bad],'S303',point(2,3,1+Buffer.byteLength('    print("결"); return '),Buffer.byteLength(prefix)));
    });
  }
  for(const [i,[source,code,offset]] of [
    ['?', 'S101',0],['\ufeff?', 'S101',3],
    [Buffer.from([0xc2]),'S105',0],[Buffer.from([0xf1,0x81,0x80]),'S105',0],
    [Buffer.from([0xed,0xa0,0x80]),'S105',1],
    ['"abc','S106',0],['"\\x"','S107',1],['"A\tB"','S108',2],
    ['fn main()->unit{}','S301',3],['fn','S316',0]
  ].entries()){
    test('unit lexical boundary '+i,()=>{
      const bad=fixture(source);
      const units=code==='S316'?[bad,fixture('main()->unit{}')]:[a,bad,empty];
      const loc=point(code==='S316'?1:2,1,offset===3&&code==='S101'?1:offset+1,offset);
      reject(units,code,loc);
    });
  }
  test('complete function cannot cross a boundary',()=>{
    reject([fixture('fn main()->i64 {'),fixture('return 42;}')],'S316',point(1,1,1,0));
  });
  test('duplicate function uses the later file',()=>{
    reject([primary,product,product],'S301',point(3,2,4,Buffer.byteLength('\ufeff// 두 배\r\nfn ')));
  });
  test('first and last locations',()=>{
    reject([fixture('?'),a],'S101',point(1,1,1,0));
    reject(Array(63).fill(bom).concat([fixture('\ufeff\n?')]),'S101',point(64,2,1,4));
    reject([empty,empty,bom],'S308',point(3,1,1,3));
  });
  test('size limit counts BOM and separators',()=>{
    const max=1048576,spare=max-valid.length-2-3;
    const filler=fixture(' '.repeat(spare)),extra=fixture(' '.repeat(spare+1));
    verify([a,filler,bom],[],42);
    reject([a,extra,bom],'S401');
    reject([fixture(' '.repeat(max)),empty],'S401');
    reject([fixture(' '.repeat(max+1))],'S401');
  });
  test('worst-case line table leaves the complete unit table intact',()=>{
    const last=fixture('\n'.repeat(1048576-64)+'?');
    reject(Array(63).fill(empty).concat([last]),'S101',point(64,1048576-63,1,1048576-64));
  });
  test('one 256-function program in 64 files',()=>{
    const units=Array.from({length:64},(_,u)=>fixture(Array.from({length:4},(_,j)=>{
      const k=u*4+j;
      return 'fn '+(k===0?'main':'k'+k)+'()->i64{return '+(k===255?'1':'1+k'+(k+1)+'()')+';}';
    }).join('\n')));
    const x=linked(s,seed,units);inspectPacked(x.bytes,256,0,false,true);
    s.program(x.exe,[],256);report.multiRuns++;remove(x.exe);
  });
  test('unit count and missing file',()=>{
    reject(Array(64).fill(empty).concat(a),'S500');
    reject([empty,tmp('.gy')],'S501');
    reject([],'S500');
  });
  test('output creation and suffix guard',()=>{
    const x=linked(s,seed,[primary,product]);
    const again=linked(s,seed,[primary,product]);assert.ok(x.bytes.equals(again.bytes));
    assert.deepEqual(json(run(seed,['build-many','-o',x.exe,primary,product],1,dir)),{ok:false,code:'S503'});
    assert.ok(x.bytes.equals(readFileSync(x.exe)));
    for(const wrong of [['build-many','-o',primary,product],['build-many','--timed','-o',x.exe],
      ['build-many','--other','-o',x.exe,a],['build-many','-o',x.exe],['build-many',a,'-o',x.exe],
      ['check-many'],['build-many']]){
      assert.equal(json(run(seed,wrong,1,dir)).code,'S500');
    }
    assert.equal(readFileSync(primary,'utf8'),'fn main(n:i64)->i64{return double(n);}// no final newline');
  });
  for(const [code,expression,token] of [
    ['R001','1/0','/'],['R006','codepoint_at("가",1)','codepoint_at'],
    ['R007','[4,7][2]','[2]'],['R008','assert(false);return 3','assert']
  ])test('runtime location '+code,()=>{
    const start=code==='R008'?'    ':'    return ';
    const line=start+expression+';',text='\ufeff// library\r\nfn f()->i64{\r\n'+line+'\r\n}';
    const one=fixture('fn main()->i64{return f();}'),two=fixture(text);
    const col=1+Buffer.byteLength(line.slice(0,line.indexOf(token)));
    for(const cc of modes){
      const img=linked(s,cc,[one,two]);const p=run(img.exe,[],2,dir);
      assert.equal(p.out,'');assert.ok(p.err.startsWith(code+' 2:3:'+col+' '),p.err+' wanted col '+col);
      report.multiRuns++;remove(img.exe);
    }
  });
  test('mutual recursion across files and typed string return',()=>{
    const first=fixture('fn main(n:i64)->i64{return codepoint_count(a(n,"결🌱"));}'),
      second=fixture('fn a(n:i64,s:str)->str{if n<=0{return s;}return b(n-1,s);}'),
      third=fixture('fn b(n:i64,s:str)->str{if n<=0{return s;}return a(n-1,s);}');
    for(const cc of modes)for(const timed of [false,true]){
      const bin=linked(s,cc,[first,second,third],timed);
      for(const [depth,want] of [[0,2],[466,2],[467,'R004 3:1:4 '],[10000000,'R004 3:1:4 ']]){
        s.program(bin.exe,[depth],want,timed);report.multiRuns++;
      }
      remove(bin.exe);
    }
  });
}

export function libraries(s){
  const {test,fixture,dir,report,remove}=s;
  for(const [name,[args,want,libs]] of Object.entries(examples))test('shipped: '+name,()=>{
    const files=sources(name);
    for(const timed of [false,true])for(const cc of modes){
      const a=libs.length?linked(s,cc,files,timed):s.compile(cc,files[0],timed);
      checkOutput(run(a.exe,args,0,dir),want,timed);report.demoRuns++;
      if(!timed&&cc===seed&&s.shipped)assert.ok(a.bytes.equals(readFileSync(join(build,name+'.exe'))));
      if(libs.length){
        const b=linked(s,cc,[...files].reverse(),timed);
        checkOutput(run(b.exe,args,0,dir),want,timed);report.demoRuns++;remove(b.exe);
      }else if(!timed){
        checkOutput(run(cc,['run-text',files[0],...args],0,dir),want);report.demoRuns++;
      }
      remove(a.exe);
    }
  });
  const calc=linked(s,seed,sources('calc'));
  for(const [text,want] of [
    ['1',1],['  +0  ',0],['-1 + 2',1],['-64/-3 + 9 % 4',22],['-(7+3)*8/3 + 11',-15],
    ['\t(34+\t1)*2\r\n- --2',68],['(9-3)/4*7',7],['1+2*3%4',3],
    ['9223372036854775807+1',-9223372036854775808n],['-9223372036854775808/-1',-9223372036854775808n],
    ['-9223372036854775808%-1',0],['---9223372036854775808',-9223372036854775808n],
    ['('.repeat(64)+'6'+')'.repeat(64),6],['-'.repeat(5000)+'2',2],['1+'.repeat(4000)+'1',4001],
    ['','expected operand\n0'],['1 - ','expected operand\n4'],['1+결','expected operand\n2'],
    ['1/0','zero divisor\n1'],['7 % (3-3)','zero divisor\n2'],['(7+5','expected closing parenthesis\n4'],
    ['3 + 4)','unexpected input\n5'],['7🙂','unexpected input\n1'],['1 2','unexpected input\n2'],
    ['('.repeat(65)+'6'+')'.repeat(65),'nesting limit\n64'],
    ['9223372036854775808','integer literal out of range\n18'],
    ['-9223372036854775809','integer literal out of range\n19']
  ])test('calculate '+text.slice(0,25),()=>{
    checkOutput(run(calc.exe,[text],0,dir),String(want));report.calcRuns++;
  });
  let state=17;
  const choose=n=>{state=(Math.imul(1664525,state)+1013904223)>>>0;return state%n;};
  const wrap=n=>BigInt.asIntN(64,n);
  function expression(depth){
    if(depth===0||choose(5)===0){
      const n=BigInt(choose(2000001)-1000000);return [String(n),n];
    }
    const [a,x]=expression(depth-1),[b,y]=expression(depth-1);
    const op=choose(y===0n?3:5);
    const z=op===0?x+y:op===1?x-y:op===2?x*y:op===3?x/y:x%y;
    return ['('+a+' '+'+-*/%'[op]+' '+b+')',wrap(z)];
  }
  for(let batch=0;batch<8;batch++)test('independent i64 expressions '+batch,()=>{
    for(let i=0;i<12;i++){
      const [text,want]=expression(3+choose(4));
      checkOutput(run(calc.exe,[text],0,dir),String(want));report.calcRuns++;
    }
  });
  remove(calc.exe);
  const number=linked(s,seed,sources('number'));
  for(const [text,want] of [['0','0'],['-0','0'],['+0','0'],['000135','135'],['+9223372036854775807','9223372036854775807'],
    ['-9223372036854775808','-9223372036854775808'],['-9223372036854775809','integer overflow at index\n19'],
    ['9223372036854775808','integer overflow at index\n18'],['9'.repeat(500),'integer overflow at index\n18'],
    ['-','invalid digit at index\n1'],['','invalid digit at index\n0'],['+','invalid digit at index\n1'],
    ['1가','invalid digit at index\n1'],['+7🙂','invalid digit at index\n2'],[' 1','invalid digit at index\n0'],
    ['2 3','invalid digit at index\n1'],['１２３','invalid digit at index\n0']]){
    test('decimal '+text.slice(0,25),()=>{checkOutput(run(number.exe,[text],0,dir),want);report.decimalRuns++;});
  }
  remove(number.exe);
  const lib=join(home,'stdlib','text.gy');
  for(const part of ['','결','결','🙂','🙂결','aba','aa','A','X'])test('scalar search '+part,()=>{
    const src=fixture('fn main(s:str)->unit{let p:str="'+part+'";print(text_count(s,p));print(text_find(s,p,0));'+
      'print(text_find(s,p,1));print(text_starts(s,p));print(text_ends(s,p));print(text_at(s,-1));'+
      'print(text_at(s,9223372036854775807));print(text_matches(s,p,9223372036854775807));}');
    const img=linked(s,seed,[src,lib]);
    for(const t of ['','가','결','결','결결결결','abaabababa','aaaaaa','🙂결🙂결','😎A🙂X','ABA']){
      function find(n){
        const q=Array.from(t);
        if(n>q.length)return -1;
        const from=q.slice(n).join(''),pos=from.indexOf(part);
        return pos===-1?-1:n+Array.from(from.slice(0,pos)).length;
      }
      const count=part===''?Array.from(t).length+1:t.split(part).length-1;
      const want=[count,find(0),find(1),t.startsWith(part),t.endsWith(part),-1,-1,false];
      checkOutput(run(img.exe,[t],0,dir),want.join('\n'));report.textRuns++;
    }
    remove(img.exe);
  });
  // Compile and link each real frontend unit as a separate input. The host
  // stubs are deliberately inert. This proves type and ABI compatibility.
  test('frontend split across actual files',()=>{
    const src=join(home,'src');
    const units=readdirSync(src).filter(n=>n.endsWith('.gy')).sort().map(n=>join(src,n));
    let stubs='fn enable_leaf()->bool{return true;}\nfn borrow_leaf()->bool{return true;}\n';
    for(const [name,n] of Object.entries({peek:1,pattern:2,get:1,put:2,pool_at:1,pool_put:2,
      open_image:1,seal_arrays:0,address:1,packed_first:0,packed_begin:1,packed_end:1,
      packed_seal:2,select_fn:1,pc:0,emit:2,fix:2})){
      stubs+='fn '+name+'('+['i:i64','j:i64'].slice(0,n).join(',')+')->i64{return '+(name==='peek'?'-1':'0')+';}\n';
    }
    stubs+='fn main(s:str)->unit{assert(parse_program()==-308);print(codepoint_count(s));print(priority(42));print(file_cell(64));}';
    units.push(fixture(stubs));
    const source=units.map(n=>readFileSync(n,'utf8')).join('\n');
    const count=source.match(/^fn /gm).length;
    assert.ok(count>100&&units.length>=15);report.linkedCore=count;report.linkedBytes=Buffer.byteLength(source);
    for(const cc of modes){
      const a=linked(s,cc,units);inspectPacked(a.bytes,count,1,false,true);
      checkOutput(run(a.exe,['결🙂'],0,dir),'2\n6\n2169215');report.multiRuns++;remove(a.exe);
    }
  });
}
