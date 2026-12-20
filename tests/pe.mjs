import assert from 'node:assert/strict';
import {prologue,epilogue} from '../win64/layout.mjs';
// Inspect the on-disk PE independently from the compiler's offset calculations.
export function inspectPacked(bytes,count,arity,timed,io=false){
  const u16=p=>bytes.readUInt16LE(p),u32=p=>bytes.readUInt32LE(p);
  const pe=u32(60),opt=pe+24,table=opt+u16(pe+20);
  assert.equal(bytes.toString('ascii',64,73),io?'GYEOL-S11':'GYEOL-S10');
  assert.equal(bytes.toString('ascii',pe,pe+4),'PE\0\0');
  assert.equal(u16(pe+4),0x8664);assert.equal(u16(opt),0x20b);
  assert.equal(u16(pe+6),7);assert.equal(u32(opt+32),4096);assert.equal(u32(opt+36),512);
  assert.equal(bytes.readBigUInt64LE(opt+72),2097152n);
  assert.equal(bytes.readBigUInt64LE(opt+80),4096n);
  const sections=Array.from({length:7},(_,i)=>{
    const p=table+40*i;
    return {name:bytes.toString('ascii',p,p+8).replace(/\0+$/,''),virtual:u32(p+8),rva:u32(p+12),size:u32(p+16),raw:u32(p+20),flags:u32(p+36)};
  });
  const [code,data,pdata,reloc,strings,arrays,work]=sections;
  assert.deepEqual(sections.map(s=>s.name),['.text','.rdata','.pdata','.reloc','.gstr','.garr','.gwork']);
  assert.deepEqual(sections.map(s=>s.flags),[0x60000020,0x40000040,0x40000040,0x42000040,0x40000040,0x40000040,0xc0000080]);
  let file=u32(opt+60),rva=4096;
  for(const s of sections){
    assert.equal(s.rva,rva);
    rva+=Math.ceil(s.virtual/4096)*4096;
    assert.equal(s.raw,s.size?file:0);
    assert.equal(s.size%512,0);
    file+=s.size;
  }
  assert.equal(file,bytes.length);assert.equal(rva,u32(opt+56));
  assert.equal(code.virtual,4194304);assert.ok(code.size<=code.virtual);
  assert.equal(code.size,u32(opt+4));
  assert.equal(u32(opt+8),bytes.length-code.raw-code.size);
  assert.equal(code.raw,1024);assert.equal(strings.size,16384);assert.equal(arrays.size,8192);
  assert.equal(work.size,0);assert.equal(work.virtual,16*1024*1024);
  assert.equal(u32(opt+12),work.virtual);
  assert.equal(u32(opt+136),pdata.rva);
  assert.equal(u32(opt+152),reloc.rva);
  const helpers=(arity===0?6:7)+(io?4:0), records=helpers+count;
  assert.equal(u32(opt+140),12*records);
  assert.ok(bytes.subarray(pdata.raw+12*records,pdata.raw+pdata.size).every(x=>x===0));
  assert.ok(bytes.includes(Buffer.from('QueryPerformanceCounter\0'))===timed);
  const user=[];
  let last=code.raw;
  for(let i=0;i<records;i++){
    const p=pdata.raw+12*i,entry=u32(p)-code.rva+code.raw,end=u32(p+4)-code.rva+code.raw;
    const desc=u32(p+8)-data.rva+data.raw;
    assert.ok(entry>=last&&entry<end&&end<=code.raw+code.size);
    assert.ok(desc>=data.raw&&desc+4<=data.raw+data.virtual);
    assert.equal(bytes[desc]&7,1);
    if(i>=helpers){
      assert.equal(entry%32,0);
      assert.ok(entry-last<32);
      assert.ok(bytes.subarray(last,entry).every(b=>b===0x90));
      assert.ok(bytes.subarray(entry,entry+prologue.length).equals(prologue));
      assert.ok(bytes.subarray(end-epilogue.length,end).equals(epilogue));
      assert.equal(bytes[desc+1],17);assert.equal(bytes[desc+2],9);
      assert.equal(bytes[desc+4],17);assert.equal(bytes[desc+5],1);
      assert.equal(u16(desc+6)*8,1056);
      const body=end-entry-prologue.length-epilogue.length;
      assert.ok(body>0&&body<=65536);
      user.push({entry,end,body});
    }
    last=end;
  }
  assert.equal(user.length,count);
  assert.ok(code.raw+code.size-last<512);
  assert.ok(bytes.subarray(last,code.raw+code.size).every(b=>b===0x90));
  return {user,rawCode:code.size,bytes:bytes.length};
}
