// A separate, throw-away source tree for an A/B trial. All input source
// names are fixed below. Only the native default profile is rebuilt.
import assert from 'node:assert/strict';
import {mkdtempSync,readFileSync,writeFileSync,mkdirSync,rmdirSync,unlinkSync,readdirSync,existsSync} from 'node:fs';
import {join,dirname} from 'node:path';
import {run,home,build} from '../tests/harness.mjs';
import {withFileRetry} from '../bootstrap/files.mjs';

const optimization=`
// Already validated by the unoptimized pass. Only a bare integer local
// in a nonvolatile register can replace the copy into R10.
fn register_product(op: i64) -> bool {
    if op != 42 || kind() != 1 { return false; }
    if tk(here() + 1) == 40 || tk(here() + 1) == 91 { return false; }
    let slot: i64 = value_slot(here());
    if slot < 0 || slot >= 7 || get(binding(slot) + 1) != 1 { return false; }
    if !fast_pass() { return false; }
    let next: i64 = advance();
    let emitted: i64 = emit(1122 + slot, 0);
    return true;
}
`;
const changes={
  'src/speed.gy':[['\n// Only "varLocal',optimization+'\n// Only "varLocal']],
  'src/expression.gy':[['if !fast_division(op, -1) {','if !register_product(op) && !fast_division(op, -1) {']],
  'win64/layout.mjs':[['OP_COUNT=1122;','OP_COUNT=1129;'],
    ['  assert.ok(table.subarray(0,old.length).equals(old));',
     '  saved.forEach((reg,i)=>op(1122+i,a=>a.mul(A,reg)));\n  assert.ok(table.subarray(0,old.length).equals(old));']]
};
export function variant(callback){
  const path=mkdtempSync(join(build,'candidate-')),created=[];
  const units=['bootstrap.mjs','src/utf8.gy','src/lex.gy','src/arrays.gy','src/computed.gy','src/replace.gy','src/symbols.gy','src/inline.gy','src/utilities.gy','src/expression.gy','src/control.gy','src/packed.gy','src/statements.gy','src/speed.gy','src/io.gy','win64/cli.mjs','win64/diagnostics.mjs','win64/host-pe.mjs','win64/host.mjs','win64/layout.mjs','win64/large-pe.mjs','win64/io.mjs'];
  for(let k=2;k<=10;k++)units.push('win64/layout-'+k+'.mjs');
  units.push('win64/large-pe-10.mjs');
  const compiler=join(path,'build','gyeol-seed.exe');
  try{
    for(const folder of ['src','win64','build'])mkdirSync(join(path,folder));
    for(const name of units){
      let text=readFileSync(join(home,name),'utf8').replaceAll('\r\n','\n');
      for(const [before,after] of changes[name]??[]){
        assert.equal(text.split(before).length,2,name);
        text=text.replace(before,after);
      }
      if(name.endsWith('.mjs'))text=text.replaceAll("from '../","from '../../../");
      if(name==='bootstrap.mjs')text=text.replaceAll("from './bootstrap/","from '../../bootstrap/");
      const dest=join(path,name);
      writeFileSync(dest,text,{flag:'wx'});created.push(dest);
    }
    const p=JSON.parse(run(process.execPath,['bootstrap.mjs'],0,path).out);
    assert.equal(p.compiler,compiler);assert.equal(p.version,'0.2.0-preview.11');
    created.push(compiler);
    return callback(compiler);
  }finally{
    assert.equal(dirname(path),build);
    for(const file of created)if(existsSync(file))withFileRetry(()=>unlinkSync(file));
    for(const folder of ['src','win64','build']){
      const child=join(path,folder);
      if(existsSync(child))withFileRetry(()=>rmdirSync(child));
    }
    assert.deepEqual(readdirSync(path),[]);withFileRetry(()=>rmdirSync(path));
  }
}
