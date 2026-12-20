import assert from 'node:assert/strict';
import {readFileSync,writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {home} from '../tests/harness.mjs';
import {render} from './report.mjs';

export function verifyBench(){
  const result=render('comparison-20261220T055248409Z.json','long-20261220T060000876Z.json');
  const file=join(home,'bench','RESULTS.md');
  if(process.argv[2]==='--write-report'){
    writeFileSync(file,result.markdown,{flag:'wx'});
  }
  assert.equal(readFileSync(file,'utf8').replace(/\r\n/g,'\n'),result.markdown);
  return result;
}
const checked=verifyBench();
console.log(JSON.stringify({summary:checked.summary,extended:checked.extended}));
