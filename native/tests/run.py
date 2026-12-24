"""Run the offline suite locally and print machine-readable results."""
from pathlib import Path
from time import perf_counter_ns
import argparse,json,subprocess,sys
ROOT=Path(__file__).resolve().parents[1]
WIN=sys.platform=='win32'

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    for opt,helptext in [('stable','f420e85 host compiler'),('previous','24849fc host compiler'),('pre-fix','e3df2bb host compiler'),
                         ('review','db9ebfc host compiler'),('peer','d94f2d6 host compiler'),
                         ('vocab','local o200k_base vocabulary')]:
        cli.add_argument('--'+opt,type=Path,help=helptext)
    args=cli.parse_args()
    if not (ROOT/'build'/('gyeol.exe' if WIN else 'gyeol-linux-x64')).is_file():
        cli.error('bootstrap the native compiler first')
    start=perf_counter_ns()
    counted={};verified=[];failed=[];skipped=[]
    def execute(name,script,*opts,category='current'):
        try:
            p=subprocess.run([sys.executable,'-I','-B','-S',ROOT/script,*opts],cwd=ROOT,
                             capture_output=True,timeout=300)
            if p.returncode or p.stderr:
                print(json.dumps(dict(suite=name,ok=False,exit=p.returncode,
                                      log=(p.stdout+p.stderr)[-2500:].decode('utf8','replace'))),flush=True)
                failed.append(name)
                return
            row=json.loads(p.stdout.splitlines()[-1])
            print(json.dumps(dict(suite=name,category=category,report=row)),flush=True)
            if category!='current' or name=='isolated':
                verified.append(name)
            else:
                count=row.get('passed',row.get('historyChecks'))
                if type(count)!=int or count<1: raise ValueError('expected a positive check count')
                counted[name]=count
        except (ValueError,OSError,subprocess.SubprocessError,IndexError) as e:
            failed.append(name)
            print(json.dumps(dict(suite=name,ok=False,error=str(e))),flush=True)
    if WIN:
        for name,command in [('gyeol-linux-x64',['rebuild','--target','linux-x64']),
                             ('gyeol-history.exe',['rebuild-history'])]:
            target=ROOT/'build'/name
            if not target.exists():
                subprocess.run([ROOT/'build/gyeol.exe',command[0],'-o',target,*command[1:]],
                               cwd=ROOT,check=True,stdout=subprocess.PIPE,timeout=60)
    tests=['targets','runtime_deps','isolated' if WIN else 'isolated_linux','spec','diagnostics','assist','review',
           'kernels','kernel_expr','pcm','contracts','exports','unified','contract_flow','scalar_contract','arithmetic','spec_mutations','services','binary','reproduction','builders','textindex','residency','scale','pages',
           'records','record_values','language16','scalar_arrays','floats','practical','ir','loops','state_layout','gir','frontend','origins','selfhost','bits','owners','lifetimes','modules','compact','query','transactions','packages']
    if WIN: tests.append('history')
    for name in tests: execute(name,'tests/'+name+'.py')
    execute('comparison-core','bootstrap/seed.py')
    vocab=['--vocab',args.vocab.resolve()] if args.vocab else []
    if not vocab: skipped.append('sourceTokenCounts')
    execute('tokens','bench/tokens.py',*vocab)
    execute('frontends','bench/frontends.py',*vocab)
    for name,path,script,opts in [('previous',args.previous,'tests/targets.py',['--previous']),
                                  ('stable',args.stable,'tests/targets.py',['--stable']),
                                  ('preFix',args.pre_fix,'tests/reproduction.py',[]),
                                  ('reviewBaseline',args.review,'tests/review.py',['--baseline'])]:
        if path: execute(name,script,*opts,path.resolve(),category='baseline')
        else: skipped.append(name)
    if args.peer: execute('replay','bench/replay.py','--peer',args.peer.resolve(),*vocab,category='replay')
    else: skipped.append('replay')
    print(json.dumps(dict(ok=not failed,host=sys.platform,checks=sum(counted.values()),suites=counted,
                          separate=verified,failed=failed,optionalSkipped=skipped,elapsedNs=perf_counter_ns()-start)))
    return int(bool(failed))

if __name__=='__main__': raise SystemExit(main())
