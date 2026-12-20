import assert from 'node:assert/strict';
const body=s=>'fn main()->i64{'+s+'return 0;}';
const expr=s=>'fn main()->i64{return '+s+';}';
const locals=n=>Array.from({length:n},(_,i)=>'let x'+i+':i64=0;').join('');
function where(s,at,nth=1){
  let k=-1;
  for(let i=0;i<nth;i++)k=s.indexOf(at,k+1);
  assert.ok(k>=0,'needle missing: '+at);
  const lines=s.slice(0,k).replace(/^\ufeff/,'').split(/\r\n|\r|\n/);
  return {offset:Buffer.byteLength(s.slice(0,k)),line:lines.length,column:Buffer.byteLength(lines.at(-1))+1};
}
export function negative({test,reject}){
  const bad=(label,code,text,at,k=1)=>test('reject '+label,()=>reject(code,text,false,at?where(text,at,k):null));
  for(const [op,number] of [['break',314],['continue',315]]){
    bad(op+' outside','S'+number,body(op+';'),op);
    bad(op+' after loop','S'+number,body('while false{}'+op+';'),op);
    bad(op+' in another function','S'+number,'fn f()->i64{'+op+';return 0;}'+body('while true{return f();}'),op);
    bad(op+' after control','S310',body('for i in 0..3{'+op+';return i;}'),'return i');
    bad(op+' in two terminating branches','S310',body('while true{if true{'+op+';}else{return 1;}assert(true);}'),'assert');
    bad(op+' before closing brace','S203',body('while false{;'+op+';}'),';'+op);
  }
  for(const [source,code,at] of [
    ['for i in true..1{}','S305','true'],
    ['for i in 1..false{}','S305','false'],
    ['for i in "A"..2{}','S305','"A"'],
    ['for i in 1..[]{}','S305','[]'],
    ['for i in 1..2{i=0;}','S304','i='],
    ['for i in 1..2{i+=1;}','S304','i+='],
    ['for i in 1..2{}let a:i64=i;','S303','i;'],
    ['for i in i..3{}','S303','i..'],
    ['for i in 1..i{}','S303','i{'],
    ['let i:i64=1;for i in 1..4{}','S302','i in'],
    ['for i in 1..4{for i in 0..2{}}','S302','i in 0'],
    ['for i on 1..3{}','S201','on'],
    ['for i in 1 4{}','S201','4{}'],
    ['for i in ..3{}','S204','..'],
    ['for i in 1..{}','S204','{}'],
    ['for i in 0..1 return 0;','S201','return'],
    ['for i in 1.2{}','S101','.'],
    ['for i in 0...1{}','S101','.1'],
    ['for i in 0..=6{}','S204','=6'],
    ['for i in 0..9223372036854775808{}','S104','92233'],
    [locals(31)+'for i in 0..1{}','S403','i in'],
    [locals(30)+'for i in 0..1{let y:i64=1;}','S403','y:'],
    ['assert(0);','S305','0'],
    ['assert("");','S305','""'],
    ['assert([1]);','S305','[1]'],
    ['assert();','S204',');'],
    ['assert(true,false);','S201',',false'],
    ['assert(true;','S201',';return'],
    ['assert(true)','S201','return'],
    ['assert(true || 1);','S305','1);'],
    ['assert(true);break;','S314','break'],
    ['var a:[i64;1]=[1];a[0]+=1;','S312','[0]'],
    ['var n:i64=2;n+ =1;','S201','+ ='],
    ['var n:i64=2;n*=;','S204',';return'],
    ['var n:i64=0;n+=no_such_name;','S303','no_such_name'],
    ['var n:i64=3;n/=true;','S305','true'],
    ['var n:i64=3;n%=4==5;','S305','4=='],
    ['var x:bool=true;x-=1;','S305','x-='],
    ['var x:str="";x+=1;','S305','x+='],
    ['var x:[i64;1]=[0];x*=2;','S305','x*=']
  ])bad(source.slice(-35),code,body(source),at);
  for(const op of ['+=','-=','*=','/=','%=']){
    bad('immutable '+op,'S304',body('let n:i64=1;n'+op+'1;'),'n'+op);
    bad('wrong rhs '+op,'S305',body('var n:i64=1;n'+op+'[0];'),'[0]');
  }
  bad('parameter compound assignment','S304','fn main(x:i64)->i64{x+=1;return x;}','x+=');
  bad('range may be empty','S309','fn main()->i64{for i in 1..3{return i;}}','main');
  bad('loop may not enter','S309','fn main()->i64{while true{break;}}','main');
  bad('UTF-8 byte location','S305','\ufeff// 결\r\nfn main()->i64{\rlet s:str="🙂";assert(s);return 0;}','s)');
  bad('assert not a function','S306',expr('assert(true)'),'assert');
  bad('private compiler utility','S306',expr('utility_id(0)'),'utility_id');
  for(const name of ['min','max','array_find','array_contains','array_sum']){
    const lead=name.startsWith('array_')?'[1]':'9';
    bad(name+' empty','S307',expr(name+'()'),name);
    bad(name+' first type','S305',expr(name+'(true,3)'),'true');
    bad(name+' extra','S307',expr(name+'('+lead+',2,3)'),name);
    if(name==='array_sum')continue;
    bad(name+' missing rhs','S307',expr(name+'('+lead+')'),name);
    bad(name+' second type','S305',expr(name+'('+lead+',false)'),'false');
    bad(name+' missing separator','S201',expr(name+'('+lead+' 3)'),'3)');
  }
  bad('array_contains returns bool','S305',expr('array_contains([4],4)'),'array_contains');
  bad('array_find returns i64','S305',body('assert(array_find([4],4));'),'array_find');
  bad('expression limit','S402',expr('min(1,'.repeat(66)+'1'+')'.repeat(66)));
  bad('assertion slot budget','S405',body('assert(true);'.repeat(2048)));
  bad('loop nesting','S402',body('while true{'.repeat(48)+'break;'+'}'.repeat(48)));
}
