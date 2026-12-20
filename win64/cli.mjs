// Build the native CLI at bootstrap time. Only this compiler opens source and executable files.
// run/test execute only the newly emitted, byte-verified image. No shell,
// path search, source-controlled output filename or arbitrary tool command.
import assert from 'node:assert/strict';
import { A, B, C, D, SP, SI, DI, R8, R9, R10, R11, R12, R13, R14, R15, cc } from '../bootstrap/x64.mjs';
import {diagnostics,help} from './diagnostics.mjs';

export function emitCli(a,blobs,{ctx,SOURCE_MAX,MAX_IMAGE,contextBytes,inputBase,arenaBase}) {
  assert.ok(inputBase>=MAX_IMAGE && contextBytes>=inputBase+Math.max(MAX_IMAGE,SOURCE_MAX));
  const frame=a.begin('entry',[B,SI,DI,R12,R13,R14,R15],84);
  // Stack offsets 0..55 are reserved for Windows calls. name is an
  // 80-WCHAR buffer, args contains the program, 0..4 integers and NULL.
  const s={argc:64,argv:72,env:80,mode:88,size:96,count:104,pos:112,code:120,
    driver:128,index:136,failed:144,owned:152,name:160,args:320,status:368,
    handle:376,attempts:384,original:392,current:448,disposition:504,delay:512,winError:520,
    multi:528,dest:536,text:544,total:552,bytes:560,sourceId:568,filePos:576};
  assert.ok(frame.size>=584);
  const arena=i=>arenaBase+i*8;
  const invalid='usage',failure='io',output='output',runner='runner';
  const wide=value=>{
    const name='wide:'+value;
    blobs.set(name,Buffer.from(value+'\0','utf16le'));
    return name;
  };
  const set=(off,value)=>{a.imm(A,value);a.store(SP,off,A);};
  const print=text=>{
    a.ripAddress(C,a.literal(text+'\n'));
    a.imported('printf');
  };
  const flush=()=>{a.imm(C,0);a.imported('fflush');};
  const equals=(index,option,miss,fold=false)=>{
    a.load(C,B,index*8);
    a.ripAddress(D,wide(option));
    a.imported(fold?'_wcsicmp':'wcscmp');
    a.test(A);
    a.jumpIf(cc.notEqual,miss);
  };
  function report(label,text,status) {
    a.mark(label);
    print(text);
    a.imm(A,status);
    a.jump('finish');
  }
  function close(){
    a.mov(C,DI);
    a.imported('CloseHandle');
    a.test(A);
    a.jumpIf(cc.equal,failure);
    set(s.handle,0);
  }
  // Each BY_HANDLE_FILE_INFORMATION is 52 bytes. Use the volume serial
  // and 64-bit file index plus the creation timestamp. The generated file
  // may have grown since creation, so never use its size as its identity.
  function recordId(where,bad){
    a.mov(C,DI);a.lea(D,SP,where);
    a.imported('GetFileInformationByHandle');
    a.test(A);a.jumpIf(cc.equal,bad);
  }
  function sameId(bad){
    for(const field of [28,44,48,4,8]){
      a.load32(A,SP,s.original+field);a.load32(R10,SP,s.current+field);
      a.cmp(A,R10);a.jumpIf(cc.notEqual,bad);
    }
  }
  // Address sources from argv, a validated destination, or an
  // internally formatted path. CREATE_NEW never overwrites an existing file.
  function open(kind) {
    const writing=kind==='named'||kind==='temp',temp=kind==='temp'||kind==='lock';
    if(temp) a.lea(C,SP,s.name);
    else if(writing)a.load(C,SP,s.dest);
    else {
      a.load(A,SP,s.index);
      a.mulI(A,8);
      a.add(A,B);
      a.load(C,A,0);
    }
    a.imm(D,writing?0x40000000:0x80000000);
    a.imm(R8,writing?0:1);
    a.imm(R9,0);
    set(32,writing?1:3);        // CREATE_NEW or OPEN_EXISTING
    set(40,128);
    set(48,0);
    a.imported('CreateFileW');
    a.cmpI(A,-1);
    a.jumpIf(cc.equal,writing?output:kind==='lock'?runner:failure);
    a.mov(DI,A);
    a.store(SP,s.handle,DI);
    if(kind==='temp'){
      set(s.owned,2);                         // fail closed if ID is unavailable
      recordId(s.original,runner);
      set(s.owned,1);
    }
    if(kind==='lock'){
      recordId(s.current,runner);
      sameId(runner);
    }
    a.mov(C,DI);
    a.imported('GetFileType');
    a.cmpI(A,1);               // FILE_TYPE_DISK
    a.jumpIf(cc.notEqual,failure);
  }
  function size(){
    a.mov(C,DI);
    a.lea(D,SP,s.size);
    a.imported('GetFileSizeEx');
    a.test(A);
    a.jumpIf(cc.equal,failure);
    a.load(R13,SP,s.size);
  }
  function transfer(writing,lock=false){
    a.mov(C,DI);
    if(writing){
      a.lea(D,R14,ctx.image);
      a.load(R8,R14,ctx.length);
    }else{
      a.mov(D,R12);
      a.mov(R8,R13);
    }
    a.lea(R9,SP,s.count);
    set(32,0);
    a.imported(writing?'WriteFile':'ReadFile');
    a.test(A);
    a.jumpIf(cc.equal,failure);
    if(!lock)close();
    a.load32(A,SP,s.count);
    if(writing){
      a.load(C,R14,ctx.length);
      a.cmp(A,C);
    }else a.cmp(A,R13);
    a.jumpIf(cc.notEqual,failure);
  }

  a.lea(R15,SP,-512*1024);
  for(const off of [s.driver,s.mode,s.failed,s.owned,s.handle,s.winError,s.multi,s.dest,s.text,s.total,s.bytes])set(off,0);
  set(s.index,2);
  a.lea(A,SP,s.mode);a.store(SP,32,A);
  a.lea(C,SP,s.argc);a.lea(D,SP,s.argv);a.lea(R8,SP,s.env);
  a.imm(R9,0);a.imported('__wgetmainargs');
  a.test(A);a.jumpIf(cc.notEqual,failure);
  a.load(B,SP,s.argv);
  a.load32(SI,SP,s.argc);
  a.cmpI(SI,2);a.jumpIf(cc.below,invalid);
  a.jumpIf(cc.notEqual,'options');
  equals(1,'--version','help-option');
  a.jump('version');
  a.mark('help-option');
  equals(1,'--help',invalid);
  a.jump('help');
  a.mark('options');
  equals(1,'explain','not-explain');
  a.cmpI(SI,3);a.jumpIf(cc.notEqual,invalid);
  for(const [code,message] of Object.entries(diagnostics)){
    const next=a.unique();
    equals(2,code,next,true);
    print(JSON.stringify({ok:true,code,message}).replaceAll('%','%%'));
    a.imm(A,0);a.jump('finish');
    a.mark(next);
  }
  a.jump('unknown');
  a.mark('not-explain');
  a.imm(C,1);a.imm(D,contextBytes);
  a.imported('calloc');a.test(A);a.jumpIf(cc.equal,failure);
  a.mov(R14,A);a.lea(R12,R14,inputBase);
  a.lea(A,SP,s.name);a.store(SP,s.args,A);
  for(let i=1;i<=5;i++)set(s.args+i*8,0);
  equals(1,'test','not-test');
  a.cmpI(SI,66);a.jumpIf(cc.above,invalid);
  set(s.driver,2);
  a.jump('test-start');
  a.mark('not-test');
  equals(1,'run-text','not-run-text');
  a.cmpI(SI,4);a.jumpIf(cc.notEqual,invalid);
  set(s.text,1);a.jump('run-ready');
  a.mark('not-run-text');
  equals(1,'check-many','not-check-many');
  set(s.multi,2);a.jump('many');
  a.mark('not-check-many');
  equals(1,'build-many','not-build-many');
  a.cmpI(SI,5);a.jumpIf(cc.below,invalid);
  equals(2,'--timed','many-untimed');
  a.cmpI(SI,6);a.jumpIf(cc.below,invalid);
  equals(3,'-o',invalid);set(s.multi,5);
  a.imm(A,1);a.store(R14,ctx.timed,A);
  a.load(A,B,32);a.jump('have-output');
  a.mark('many-untimed');
  equals(2,'-o',invalid);set(s.multi,4);
  a.load(A,B,24);a.jump('have-output');
  a.mark('not-build-many');
  equals(1,'run','check-build');
  a.cmpI(SI,7);a.jumpIf(cc.above,invalid);
  // _wspawnv joins argv strings. Permit only signed decimal tokens, so
  // neither spaces, quotes nor empty strings can change argument boundaries.
  for(let i=0;i<4;i++){
    const digits=a.unique(),next=a.unique();
    a.cmpI(SI,3+i);a.jumpIf(cc.belowEqual,'run-ready');
    a.load(C,B,(3+i)*8);a.store(SP,s.args+8*(i+1),C);
    a.mem([0x0f,0xb7],R8,C,0,false);
    a.cmpI(R8,45);a.jumpIf(cc.notEqual,digits);
    a.addI(C,2);
    a.mem([0x0f,0xb7],R8,C,0,false);
    a.mark(digits);
    a.subI(R8,48);a.cmpI(R8,9);a.jumpIf(cc.above,invalid);
    a.addI(C,2);
    a.mem([0x0f,0xb7],R8,C,0,false);
    a.test(R8);a.jumpIf(cc.notEqual,digits);
  }
  a.mark('run-ready');
  set(s.driver,1);a.jump('load');
  a.mark('check-build');
  a.cmpI(SI,3);a.jumpIf(cc.notEqual,'build');
  equals(1,'check',invalid);a.jump('load');
  a.mark('build');
  a.cmpI(SI,5);a.jumpIf(cc.below,invalid);
  a.cmpI(SI,6);a.jumpIf(cc.above,invalid);
  equals(1,'build',invalid);equals(3,'-o',invalid);
  a.cmpI(SI,6);a.jumpIf(cc.notEqual,'ext');
  equals(5,'--timed',invalid);
  a.imm(A,1);a.store(R14,ctx.timed,A);
  a.mark('ext');
  a.load(A,B,32);
  a.mark('have-output');
  a.store(SP,s.dest,A);a.mov(C,A);a.imported('wcslen');
  a.cmpI(A,5);a.jumpIf(cc.below,invalid);
  a.subI(A,4);a.mulI(A,2);
  a.load(C,SP,s.dest);a.add(C,A);a.ripAddress(D,wide('.exe'));
  a.imported('_wcsicmp');a.test(A);a.jumpIf(cc.notEqual,invalid);
  a.load(A,SP,s.multi);a.test(A);a.jumpIf(cc.equal,'load');

  // One bounded byte buffer, split by LF. Each file knows its start and
  // the number of bytes removed for its initial UTF-8 BOM. A private
  // 128-cell table follows all 1048577 possible line starts.
  a.mark('many');
  a.load(A,SP,s.multi);a.store(SP,s.index,A);
  a.mov(D,SI);a.sub(D,A);a.cmpI(D,1);a.jumpIf(cc.below,invalid);
  a.cmpI(D,64);a.jumpIf(cc.above,invalid);a.store(R14,arena(35),D);
  a.mark('unit');
  open('source');size();
  a.cmpI(R13,SOURCE_MAX);a.jumpIf(cc.above,'too-large');
  a.load(A,SP,s.bytes);a.add(A,R13);a.cmpI(A,SOURCE_MAX);a.jumpIf(cc.above,'too-large');
  a.store(SP,s.bytes,A);a.load(A,SP,s.total);
  a.lea(R12,R14,inputBase);a.add(R12,A);
  transfer(false);
  a.load(R10,SP,s.index);a.load(A,SP,s.multi);a.sub(R10,A);
  a.mulI(R10,16);a.add(R10,R14);
  a.load(A,SP,s.total);a.store(R10,arena(2169089),A);
  a.test(A);a.jumpIf(cc.equal,'unit-done'); // retain the first BOM for lex
  a.cmpI(R13,3);a.jumpIf(cc.below,'unit-done');
  a.mov(C,R12);
  for(const byte of [0xef,0xbb,0xbf]){
    a.loadByte(A,C);a.cmpI(A,byte);a.jumpIf(cc.notEqual,'unit-done');a.addI(C,1);
  }
  a.imm(A,3);a.store(R10,arena(2169090),A);
  a.mov(D,C);a.mov(C,R12);a.subI(R13,3);a.mov(R8,R13);a.imported('memmove');
  a.mark('unit-done');
  a.load(A,SP,s.total);a.add(A,R13);
  a.load(C,SP,s.index);a.addI(C,1);a.store(SP,s.index,C);
  a.cmp(C,SI);a.jumpIf(cc.aboveEqual,'joined');
  a.load(D,SP,s.bytes);a.addI(D,1);a.cmpI(D,SOURCE_MAX);a.jumpIf(cc.above,'too-large');
  a.store(SP,s.bytes,D);
  a.mov(C,R12);a.add(C,R13);a.imm(D,10);a.mem([0x88],D,C,0,false);
  a.addI(A,1);a.store(SP,s.total,A);a.jump('unit');
  a.mark('joined');
  a.mov(R13,A);a.lea(R12,R14,inputBase);a.jump('parse');

  a.mark('test-start');
  a.load(D,SP,s.index);a.subI(D,1);
  print('{"test":%I64d}');
  flush();
  a.mark('load');
  open('source');size();
  a.cmpI(R13,SOURCE_MAX);a.jumpIf(cc.above,'too-large');
  transfer(false);
  a.mark('parse');
  a.call('fn:parse_program');
  a.cmpI(A,0);a.jumpIf(cc.less,'diagnostic');
  a.load(A,R14,ctx.failed);a.test(A);a.jumpIf(cc.notEqual,failure);
  a.load(A,SP,s.driver);a.test(A);a.jumpIf(cc.notEqual,'local');
  a.load(A,SP,s.dest);a.test(A);a.jumpIf(cc.equal,'ok');
  open('named');transfer(true);a.jump('ok');

  a.mark('local');
  a.cmpI(A,1);a.jumpIf(cc.notEqual,'local-ready');
  a.load(C,R14,arena(34));a.load(D,SP,s.text);a.cmp(C,D);a.jumpIf(cc.notEqual,invalid);
  a.mark('local-ready');
  // Use a short ASCII relative path with an explicit directory component,
  // never a source filename. A collision is a safe S503, not an overwrite.
  a.imported('GetTickCount64');a.store(SP,32,A);
  a.imported('GetCurrentProcessId');a.mov(R9,A);
  a.lea(C,SP,s.name);a.imm(D,80);
  a.ripAddress(R8,wide('.\\gyeol-local-%08x-%016I64x.exe'));
  a.imported('_snwprintf');
  a.cmpI(A,79);a.jumpIf(cc.above,runner);
  a.cmpI(A,20);a.jumpIf(cc.below,runner);
  open('temp');transfer(true);
  // Re-open with read sharing only, verify length and every byte against
  // the in-memory PE. Keep this handle open while the child executes.
  open('lock');size();
  a.load(A,R14,ctx.length);a.cmp(A,R13);a.jumpIf(cc.notEqual,runner);
  a.cmpI(R13,MAX_IMAGE);a.jumpIf(cc.above,runner);
  transfer(false,true);
  a.mov(C,R12);a.lea(D,R14,ctx.image);a.mov(R8,R13);
  a.imported('memcmp');a.test(A);a.jumpIf(cc.notEqual,runner);
  // Quote exactly one Unicode argument for the Microsoft CRT. No shell.
  // At most 2*n + 3 UTF-16 units, well inside the verified image scratch
  // buffer. Double the last run of slashes and any run before a quote.
  a.load(A,SP,s.text);a.test(A);a.jumpIf(cc.equal,'spawn');
  a.load(R10,B,24);a.mov(R11,R12);a.store(SP,s.args+8,R12);
  const store16=reg=>{a.emit(0x66);a.mem([0x89],reg,R11,0,false);a.addI(R11,2);};
  a.imm(R9,34);store16(R9);
  a.mark('quote-group');a.imm(C,0);
  a.mark('quote-read');
  a.mem([0x0f,0xb7],D,R10,0,false);a.addI(R10,2);
  a.cmpI(D,92);a.jumpIf(cc.notEqual,'quote-expand');
  a.addI(C,1);a.jump('quote-read');
  a.mark('quote-expand');
  a.cmpI(D,34);a.jumpIf(cc.notEqual,'quote-zero');
  a.addI(C,1); // 2n+1 backslashes before an embedded quote
  a.add(C,C);a.subI(C,1);a.jump('quote-write');
  a.mark('quote-zero');a.test(D);a.jumpIf(cc.notEqual,'quote-write');a.add(C,C);
  a.mark('quote-write');a.imm(R8,92);
  a.test(C);a.jumpIf(cc.equal,'quote-char');
  a.mark('quote-slash');store16(R8);a.subI(C,1);a.jumpIf(cc.notEqual,'quote-slash');
  a.mark('quote-char');a.test(D);a.jumpIf(cc.equal,'quote-end');
  store16(D);a.jump('quote-group');
  a.mark('quote-end');store16(R9);store16(D);
  a.sub(R11,R12);a.cmpI(R11,65200);a.jumpIf(cc.above,invalid);
  a.mark('spawn');
  flush();
  a.imm(C,0);a.lea(D,SP,s.name);a.lea(R8,SP,s.args);
  a.imported('_wspawnv');      // _P_WAIT, fixed executable and argument vector
  a.cmpI(A,0);a.jumpIf(cc.equal,'finish');
  a.cmpI(A,2);a.jumpIf(cc.equal,'finish');
  a.jump(runner);

  a.mark('diagnostic');
  a.neg(A);a.imm(R10,1000);a.divide(R10);
  a.store(SP,s.code,D);a.store(SP,s.pos,A);
  a.load(C,SP,s.multi);a.test(C);a.jumpIf(cc.equal,'single-diagnostic');
  a.mov(C,A);a.call('fn:source_index');a.store(SP,s.sourceId,A);
  a.load(C,SP,s.pos);a.call('fn:local_offset');a.store(SP,s.filePos,A);
  a.load(C,SP,s.pos);a.call('fn:diagnostic_location');
  a.imm(R10,10000000);a.divide(R10);
  a.store(SP,32,A);a.store(SP,40,D);
  a.load(R9,SP,s.filePos);a.load(R8,SP,s.sourceId);a.load(D,SP,s.code);
  report('unit-failure','{"ok":false,"code":"S%I64d","fileIndex":%I64d,"offset":%I64d,"line":%I64d,"column":%I64d}',1);
  a.mark('single-diagnostic');
  a.mov(C,A);a.call('fn:diagnostic_location');
  a.imm(R10,10000000);a.divide(R10);
  a.store(SP,32,D);a.mov(R9,A);a.load(R8,SP,s.pos);a.load(D,SP,s.code);
  report('source-failure','{"ok":false,"code":"S%I64d","offset":%I64d,"line":%I64d,"column":%I64d}',1);
  for(const [name,code] of [[invalid,'S500'],[failure,'S501'],[output,'S503'],['unknown','S504'],
    [runner,'S505'],['too-large','S401']])report(name,JSON.stringify({ok:false,code}),1);
  report('version','0.2.0-preview.11',0);
  report('help',help,0);
  report('ok','{"ok":true}',0);

  a.mark('finish');
  a.store(SP,s.status,A);
  a.load(C,SP,s.handle);a.test(C);a.jumpIf(cc.equal,'closed');
  a.imported('CloseHandle');set(s.handle,0);
  a.mark('closed');
  a.load(A,SP,s.owned);a.test(A);a.jumpIf(cc.equal,'complete');
  // A child may already have exited while Windows still holds its image.
  // Back off only the cleanup operation. Never rerun the user's program.
  // Reopen for DELETE + FILE_READ_ATTRIBUTES without following reparse
  // points, compare the ID and mark that same handle for deletion. No
  // operation on a replacement path or any user-named output is allowed.
  a.cmpI(A,1);a.jumpIf(cc.notEqual,'unknown-owner');
  set(s.attempts,8);set(s.delay,12);set(s.disposition,1);
  a.mark('remove-temp');
  a.lea(C,SP,s.name);a.imm(D,0x10080);a.imm(R8,7);a.imm(R9,0);
  set(32,3);set(40,0x00200000);set(48,0);
  a.imported('CreateFileW');
  a.cmpI(A,-1);a.jumpIf(cc.equal,'cleanup-open-failed');
  a.mov(DI,A);
  recordId(s.current,'cleanup-handle-failed');
  sameId('different-file');
  a.mov(C,DI);a.imm(D,4); // FileDispositionInfo
  a.lea(R8,SP,s.disposition);a.imm(R9,4);
  a.imported('SetFileInformationByHandle');
  a.test(A);a.jumpIf(cc.equal,'cleanup-handle-failed');
  a.mov(C,DI);a.imported('CloseHandle');
  a.test(A);a.jumpIf(cc.notEqual,'removed');
  a.imported('GetLastError');a.store(SP,s.winError,A);
  a.jump('remove-error');
  a.mark('different-file');
  a.mov(C,DI);a.imported('CloseHandle');
  a.mark('unknown-owner');
  set(s.winError,0);a.jump('remove-error');
  a.mark('cleanup-handle-failed');
  a.imported('GetLastError');a.store(SP,s.winError,A);
  a.mov(C,DI);a.imported('CloseHandle');
  a.load(A,SP,s.winError);a.jump('cleanup-retry');
  a.mark('cleanup-open-failed');
  a.imported('GetLastError');a.store(SP,s.winError,A);
  a.cmpI(A,2);a.jumpIf(cc.equal,'removed'); // already absent
  a.mark('cleanup-retry');
  for(const code of [5,32,33,1224]){
    a.cmpI(A,code);a.jumpIf(cc.equal,'transient');
  }
  a.jump('remove-error');
  a.mark('transient');
  a.load(A,SP,s.attempts);a.subI(A,1);a.store(SP,s.attempts,A);
  a.jumpIf(cc.equal,'remove-error');
  a.load(C,SP,s.delay);a.mov(A,C);a.add(A,C);a.store(SP,s.delay,A);
  a.imported('Sleep');a.jump('remove-temp');
  a.mark('remove-error');
  a.lea(D,SP,s.name+4); // strip the fixed .\ prefix for valid JSON
  a.load(R8,SP,s.winError);
  print('{"ok":false,"code":"S506","temporary":"%ls","win32":%u}');
  set(s.status,1);
  a.mark('removed');set(s.owned,0);
  a.mark('complete');
  a.load(A,SP,s.driver);a.cmpI(A,2);a.jumpIf(cc.notEqual,'exit');
  a.load(D,SP,s.index);a.subI(D,1);a.load(R8,SP,s.status);
  print('{"test":%I64d,"exit":%I64d}');
  a.load(A,SP,s.status);a.test(A);a.jumpIf(cc.equal,'next-test');
  a.load(A,SP,s.failed);a.addI(A,1);a.store(SP,s.failed,A);
  a.mark('next-test');
  a.load(A,SP,s.index);a.addI(A,1);a.store(SP,s.index,A);
  a.cmp(A,SI);a.jumpIf(cc.aboveEqual,'summary');
  a.mov(C,R14);a.imm(D,0);a.imm(R8,contextBytes);a.imported('memset');
  a.jump('test-start');
  a.mark('summary');
  a.mov(D,SI);a.subI(D,2);a.load(R8,SP,s.failed);
  a.test(R8);a.jumpIf(cc.notEqual,'failed-tests');
  print('{"ok":true,"total":%I64d,"failed":%I64d}');
  set(s.status,0);a.jump('exit');
  a.mark('failed-tests');
  print('{"ok":false,"total":%I64d,"failed":%I64d}');
  set(s.status,1);
  a.mark('exit');
  a.load(C,SP,s.status);a.imported('exit');a.end(frame,false);
}
