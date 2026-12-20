import assert from 'node:assert/strict';
import {readFileSync,readdirSync} from 'node:fs';
import {join} from 'node:path';
import {home,build,seed,copy,ref,run} from './harness.mjs';
import {knapsack,pathCost} from './oracle.mjs';
import {inspectPacked} from './pe.mjs';
import {handImage} from '../bench/x64.mjs';

export const demos={"triangular":[[1000],500500],"multiples":[[1000],234168],"squares":[[1000],333833500],"sum32":[[10],1760],"update4":[[10],23],"scatter":[[1000],1004],"packing":[[48,150,7],1038],"route":[[70,120,11],1397],"parser":[[0],17],"invariants":[[],0]};
const modes=[seed,copy,ref],i64=x=>BigInt.asIntN(64,x),low=-(1n<<63n),high=-low-1n;
const file=name=>join(home,'examples',name+'.gy');

export function applications({test,fixture,compile,program,remove,tmp,dir,report,shipped=false}){
  for(const [name,[args,want]] of Object.entries(demos))test('executable '+name,()=>{
    const src=file(name);
    assert.equal(run(seed,['run',src,...args],0,dir).out,String(want));
    const first=compile(seed,src),again=compile(seed,src);
    assert.ok(first.bytes.equals(again.bytes));
    if(shipped)assert.ok(first.bytes.equals(readFileSync(join(build,name+'.exe'))));
    const dest=first.exe;
    assert.equal(JSON.parse(run(seed,['build',src,'-o',dest],1,dir).out).code,'S503');
    assert.ok(first.bytes.equals(readFileSync(dest)));
    program(first.exe,args,want);
    if(name==='packing'||name==='parser')inspectPacked(first.bytes,name==='parser'?10:9,args.length,false);
    remove(first.exe);remove(again.exe);report.demos++;
  });
  for(const [code,words] of [['S401',['1048576','262144']],['S405',['65536','4 MiB']],['S406',['256']],['R007',['array_len']]]){
    test('new capacity diagnostic '+code,()=>{
      const msg=JSON.parse(run(seed,['explain',code]).out);
      assert.equal(msg.code,code);for(const word of words)assert.ok(msg.message.includes(word));
    });
  }
  test('profile identity and help',()=>{
    for(const cc of modes){
      assert.equal(run(cc,['--version']).out,'0.2.0-preview.10');
      assert.ok(run(cc,['--help']).out.includes('0.2.0-preview.10'));
    }
  });
  test('hand-written scalar reference loops against closed forms',()=>{
    for(const task of ['triangular','squares'])for(const timed of [false,true]){
      const exe=tmp('.exe');
      const params=[join(home,'bench','x64.mjs'),task,exe,...(timed?['--timed']:[])];
      run(process.execPath,params,0,dir);
      assert.ok(readFileSync(exe).equals(handImage(task,timed)));
      for(const x of [-2,0,1,2,9,1000,4000000]){
        const m=BigInt(Math.max(0,x));
        const want=i64(task==='triangular'?m*(m+1n)/2n:m*(m+1n)*(2n*m+1n)/6n);
        program(exe,[x],want,timed);report.handRuns++;
      }
      remove(exe);
    }
  });
  for(const cc of modes){
    test('knapsack against independent rows and subsets '+cc,()=>{
      const p=compile(cc,file('packing'));
      for(const args of [[0,0,0],[1,0,100],[1,1,0],[10,61,5],[11,128,87],[46,102,11],[52,255,22],[79,7,958],[2000,255,7]]){
        const [n,cap,seed]=args,want=knapsack(...args);
        if(n<=11){
          let best=0;
          for(let mask=0;mask<(1<<n);mask++){
            let weight=0,profit=0;
            for(let i=0;i<n;i++)if(mask&(1<<i)){
              weight+=1+(13*i+seed)%23;profit+=5+(29*i+7*seed)%73;
            }
            if(weight<=cap)best=Math.max(best,profit);
          }
          assert.equal(best,want);
        }
        program(p.exe,args,want);report.packingRuns++;
      }
      for(const args of [[-1,0,0],[5,256,9],[5,2,-1]])program(p.exe,args,'R008 ');
      remove(p.exe);
    });
    test('grid vs reverse recurrence '+cc,()=>{
      const p=compile(cc,file('route'));
      for(const args of [[1,1,7],[1,1000,5],[17,1,4],[2,3,8],[1023,2,13],[78,36,942],[123,67,0],[129,127,1000000]]){
        program(p.exe,args,pathCost(...args));report.gridRuns++;
      }
      for(const args of [[0,10,7],[1024,2,3],[1,0,0]])program(p.exe,args,'R008 ');
      remove(p.exe);
    });
    test('expression grammar and errors '+cc,()=>{
      const p=compile(cc,file('parser'));
      for(const [i,want] of [17,-15,13,47,-3,'R008 ','R001 ','R008 ','R008 '].entries()){
        program(p.exe,[i],want);report.parserRuns++;
      }
      remove(p.exe);
    });
  }
  // Compile the *actual* .gy units as user code. The private host is replaced
  // by typed stubs. Only pure functions and the empty-input path can run here.
  // This is a frontend portability check, not a self-hosting claim.
  test('compile all Gyeol units and run pure functions',()=>{
    const dir=join(home,'src');
    const names=readdirSync(dir).filter(n=>n.endsWith('.gy')).sort();
    const units=names.map(n=>readFileSync(join(dir,n),'utf8')).join('\n');
    let stubs='fn enable_leaf()->bool{return true;}fn borrow_leaf()->bool{return true;}\n';
    for(const [name,count] of Object.entries({peek:1,pattern:2,get:1,put:2,pool_at:1,pool_put:2,
      open_image:1,seal_arrays:0,address:1,packed_first:0,packed_begin:1,packed_end:1,
      packed_seal:2,select_fn:1,pc:0,emit:2,fix:2})){
      stubs+='fn '+name+'('+['i:i64','j:i64'].slice(0,count).join(',')+')->i64{return '+(name==='peek'?'-1':'0')+';}\n';
    }
    const text=units+'\n'+stubs+
      'fn main(x:i64)->i64{assert(digit(48)&&!digit(47)&&word_byte(95));'+
      'assert(paired(47,61)==267&&operation(45)==5&&priority(43)==5);'+
      'assert(paired(46,46)==263&&paired(37,61)==268&&paired(61,61)==257);'+
      'assert(punctuation(91)&&punctuation(93)&&!punctuation(65));'+
      'assert(operation(37)==1062&&operation(47)==1061&&operation(257)==7);'+
      'assert(signature(0)==1049600&&signature(255)==1053680);'+
      'assert(binding(0)==512&&binding(31)==605);'+
      'assert(fault(105,1000000)==-1000000105&&validate_utf8()==0);'+
      'if x==-1{return parse_program();}return priority(x);}';
    const src=fixture(text);
    const n=(text.match(/^fn /gm)??[]).length+1;
    report.coreUnits=names.length;report.coreBytes=Buffer.byteLength(text);
    report.coreFunctions=n;
    assert.ok(n>100&&report.coreBytes>65536);
    for(const cc of modes){
      const p=compile(cc,src);
      inspectPacked(p.bytes,n,1,false);
      for(const [k,want] of [[-1,-308],[0,0],[47,6],[258,3],[262,1]])program(p.exe,[k],want);
      remove(p.exe);
    }
    remove(src);
  });
}

// Cross-profile execution uses a separate BigInt oracle with wrap at every
// boundary. The cases include spill slots, nested calls, signed division,
// compact and packed layouts, and a preserved array snapshot.
export function differential({test,fixture,compile,program,remove,report,legacy}){
  for(let i=0;i<24;i++)test('generated program '+i,()=>{
    const n=[1,3,4,15,16,17,18,19,32,63,128,255][i%12];
    const d=[1,2,3,4,5,8,10,16,32,64,128,256,512,1024,6,7,13,17][i%18];
    const prefix=i%2?'let a0:i64=start;let a1:i64=a0;let a2:i64=a1;let a3:i64=a2;let a4:i64=a3;let a5:i64=a4;':'';
    const body='fn step(x:i64,k:i64)->i64{return x/'+d+'+x%4-(x%10)*k;}'+
      'fn main(limit:i64,start:i64)->i64{'+prefix+'var v:[i64;'+n+']=[start;'+n+'];let saved:[i64;'+n+']=v;'+
      'for i in 0..limit{let at:i64=i%'+n+';v=array_replace(v,at,(step(v[at],i)+i)*3);}'+
      'assert(array_sum(saved)==start*'+n+');return array_sum(v)+v[0];}';
    const padded=i%3===1;
    const src=fixture((padded?' '.repeat(66000):'')+body);
    const expected=[];
    for(const [times,base] of [[0,low],[1,high],[n+3,0n],[n*2,-11n],[73,low+7n],[249,high-4n]]){
      const v=Array(n).fill(base);
      for(let k=0n;k<BigInt(times);k++){
        const at=Number(k%BigInt(n)),x=v[at];
        const step=i64(i64(x/BigInt(d)+x%4n)-i64((x%10n)*k));
        v[at]=i64(i64(step+k)*3n);
      }
      expected.push([[times,base],i64(v.reduce((a,b)=>a+b,v[0]))]);
    }
    for(const cc of [...modes,...(legacy&&!padded?[legacy]:[])]){
      const p=compile(cc,src);
      for(const [input,want] of expected){
        program(p.exe,input,want);
        report.differentialRuns++;
        if(cc===legacy)report.previousRuns++;
      }
      remove(p.exe);
    }
    remove(src);
  });
}
