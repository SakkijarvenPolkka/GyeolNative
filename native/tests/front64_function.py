"""A valid input that triggered S405 while testing token paging in P37.

Run separately from the compatibility tests. All programs must build and
execute. P37 returns a failing exit for this suite. Always run all commands
and preserve both diagnostics and any bad output left by a failed command.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from front64_cli import Suite,SUFFIX,write
from front64_oracle import HI, LO


class Boundary(Suite):
    def probe(self,count,many=False):
        if many:
            # Original two-file reproducer. Byte offsets are measured after BOM.
            first=(b'fn pair(a:i64,b:bool)->i64{if b{return a;}return 0;}\r\n'
                   b'fn pad()->unit{\n'+b'_=0;\n'*count+b'}\n')
            prefix='\ufeff// 결 🌱\r\n'.encode()
            line='fn main()->i64{let s="가🌱";return pair(9,'.encode()
            second=prefix+b'\n'*1048577+line+b' '*(70-len(line))+b'true);}\r\n'
            write(self.path/'pair.gy',first)
            write(self.path/'fixed.gy',second)
            commands=[['check-many','pair.gy','fixed.gy','--json'],
                      ['build-many','-o','app'+SUFFIX,'pair.gy','fixed.gy']]
        else:
            source=b'fn main(n:i64)->i64{\n'+b'_=0;\n'*count+b'return n;\n}\n'
            write(self.path/'main.gy',source)
            commands=[['check','main.gy','--json'],['inspect','main.gy','--symbols'],
                      ['build','main.gy','-o','app'+SUFFIX]]
        passed=True
        for cmd in commands:
            p,row=self.run(self.cc,*cmd)
            info=json.loads(p.stdout)
            row['status']=info
            row['written']=(self.path/('app'+SUFFIX)).exists()
            if info.get('ok') and 'functions' in info:
                a=info['functions'][0]['machine']['body']
                row['bodyBytes']=a['end']-a['start']
            passed &= (p.returncode==0 and not p.stderr and info.get('ok') is True
                       and row['written']==('-o' in cmd))
        assert passed,[(x['command'][1],x['exit'],x['status'].get('code'),x['written']) for x in self.rows]
        if many:
            self.program('app'+SUFFIX,[],[9])
        else:
            for n in (LO,1<<32,HI):
                self.program('app'+SUFFIX,[n],[n])

    def test(self):
        # P37 emits a two-byte xor per discard and an eight-byte return here.
        # Record the real size instead of relying on that implementation detail.
        for count in (32763,32764,32765,32768):
            self.group('discard-'+str(count),self.probe,count)
        self.group('token-bank',self.probe,65537,True)
        assert sha256(self.cc.read_bytes()).hexdigest()==self.log['compiler']
        self.log.update(complete=True,ok=all(v['ok'] for v in self.log['groups'].values()))
        self.save()
        return int(not self.log['ok'])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    opts=parser.parse_args()
    if not __debug__ or opts.out.exists():
        parser.error('enable Python assertions and choose a fresh output directory')
    opts.native=Path.cwd()
    opts.pages=True
    raise SystemExit(Boundary(opts).test())
