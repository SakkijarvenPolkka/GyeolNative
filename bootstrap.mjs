// Build the native compiler from the shared parser using the included stage-zero tools.
// No subprocess, network, shell or toolchain installation is needed here.
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, readFileSync, renameSync, unlinkSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { check } from './bootstrap/check.mjs';
import { withFileRetry } from './bootstrap/files.mjs';
import { targets, instructions } from './win64/layout.mjs';
import { hostCompiler } from './win64/host.mjs';

const root = dirname(fileURLToPath(import.meta.url));
const output = join(root, 'build');
mkdirSync(output, {recursive: true});
function save(name, bytes, marker, offset) {
  const file = join(output, name);
  if (existsSync(file)) {
    const current = readFileSync(file);
    if (current.equals(bytes)) return;
    assert.equal(current.toString('ascii', offset, offset + marker.length), marker,
      'Refusing to replace an unrelated file ' + file);
  }
  const temp = file + '.tmp-' + process.pid;
  writeFileSync(temp, bytes, {flag: 'wx'});
  try { withFileRetry(() => renameSync(temp, file)); }
  finally { if (existsSync(temp)) withFileRetry(() => unlinkSync(temp)); }
}
const words = 'fn let var if else while return true false i64 bool main str byte_len codepoint_count codepoint_at array_len array_replace break continue for in assert min max array_sum array_contains array_find print unit'.split(' ');
const grammar = Buffer.alloc(words.length * 16);
assert.equal(words.length,30);
words.forEach((word,i)=>{
  assert.ok(word.length < 16);
  grammar.write(word,i*16,'ascii');
});
const profiles = {
  '--reference': ['gyeol-reference.exe',false,false],
  '--copy-leaf': ['gyeol-copy-leaf.exe',true,false],
  '--default': ['gyeol-seed.exe',true,true]
};
const option = process.argv[2] ?? '--default';
assert.ok(Object.hasOwn(profiles,option) && process.argv.length <= 3,'Unknown compiler profile');
const [file,enableLeaf,borrowLeaf] = profiles[option];
const units=["src/utf8","src/lex","src/arrays","src/computed","src/replace","src/symbols","src/inline","src/utilities","src/expression","src/control","src/packed","src/io","src/speed","src/statements"];
const core = units.map(name => readFileSync(join(root,name+'.gy'),'utf8')).join('\n') +
  '\nfn enable_leaf()->bool{return '+enableLeaf+';}\n' +
  '\nfn borrow_leaf()->bool{return '+borrowLeaf+';}\n';
const host = [
  'fn peek(i:i64)->i64{return 0;}',
  'fn pattern(id:i64,i:i64)->i64{return 0;}',
  'fn get(i:i64)->i64{return 0;}',
  'fn put(i:i64,v:i64)->i64{return 0;}',
  'fn pool_at(i:i64)->i64{return 0;}',
  'fn pool_put(i:i64,v:i64)->i64{return 0;}',
  'fn open_image(shape:i64)->i64{return 0;}',
  'fn seal_arrays()->i64{return 0;}',
  'fn address(id:i64)->i64{return 0;}',
  'fn packed_first()->i64{return 0;}',
  'fn packed_begin(at:i64)->i64{return 0;}',
  'fn packed_end(id:i64)->i64{return 0;}',
  'fn packed_seal(at:i64,count:i64)->i64{return 0;}',
  'fn select_fn(id:i64)->i64{return 0;}',
  'fn pc()->i64{return 0;}',
  'fn emit(op:i64, v:i64)->i64{return 0;}',
  'fn fix(site:i64, dest:i64)->i64{return 0;}',
  'fn main()->i64{return parse_program();}'
];
const program = check(core+'\n'+host.join('\n'));
const functions = program.functions.slice(0,-host.length);
const image = hostCompiler(functions, targets(), grammar, instructions());
save(file,image,'GYEOL-SEED',64);
console.log(JSON.stringify({ok:true,version:'0.2.0-preview.11',enableLeaf,borrowLeaf,backend:'gyeol-stage0-win64',
  functions:functions.length,bytes:image.length,compiler:join(output,file)}));
