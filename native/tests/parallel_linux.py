"""Linux CLI byte, contract, failure and concurrency checks for --jobs.

Use a separate pre-change compiler with --reference. With --faults, rebuild
isolated test-only variants and verify that workers really ran. --cache adds
the incremental interface checks when the two changes have been combined.
"""
import argparse
from itertools import permutations
from pathlib import Path
import os
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from parallel_faults import build as fault_compilers
from variants import cc, root


PROGRAM = """fn twice(n:i64)->i64 { return n * 2; }
fn sub(n:i64)->i64 { return n - 3; }
fn triple(n:i64)->i64 { return n * 3; }
fn another(n:i64)->i64 { return triple(twice(n)) + sub(n); }
fn main(n:i64)->i64 { return another(n)+twice(n); }
"""
CONTRACT = """fn double_word(n:i64)->i64 { return n*2; }
@spec { range0: 0 7 result: add(x0,1) }
@machine_contract {
    target: x86_64 max_bytes: 32 max_stack: 0 max_branches: 0
}
fn next_word(n:i64)->i64 { return n+1; }
fn main(n:i64)->i64 { return next_word(double_word(n)); }
"""
ARITHMETIC = """fn main(n:i64)->i64 { return mix(next(n),n+1)+half(n); }
fn mix(a:i64,b:i64)->i64 { return a*13-b*3; }
fn next(x:i64)->i64 { return x+1; }
fn half(n:i64)->i64 { return n/2; }
"""
ARRAY = """fn twice(n:i64)->i64 { return n * 2; }
fn arr(n:i64)->i64 { let cells:[i64;4] = [8,2,5,9]; return cells[n]; }
fn main(n:i64)->i64 { return arr(n)+twice(n); }
"""
RECURSIVE = """fn twice(n:i64)->i64 { return n * 2; }
fn sum(n:i64,acc:i64)->i64 { if n <= 0 { return acc; } return sum(n-1,acc+twice(n)); }
fn main(n:i64)->i64 { return sum(n,0); }
"""


def retry_fixture():
    # A closed scalar leaf is inexpensive as a call, but its repeated
    # inline expansion crosses the former 128 KiB threshold.
    # Compute the result independently modulo 2**64.
    rounds = 1100
    expr = 'z'
    for i in range(6):
        expr = f'(({expr}*{17+2*i}) ^ {73+i})'
    source = 'fn step(z:i64)->i64 {return ' + expr + ';}\n'
    source += 'fn main(x:i64)->i64 {var t=x;\n' + 't=step(t);\n' * rounds + 'return t;}\n'
    value = 3
    for _ in range(rounds):
        for i in range(6):
            value = ((value * (17+2*i)) ^ (73+i)) % (1 << 64)
    if value >= 1 << 63:
        value -= 1 << 64
    return source.encode(), str(value).encode()


def inputs():
    retry, answer = retry_fixture()
    updated = CONTRACT.replace('n*2', 'n*3')
    first, last = PROGRAM.split('fn another', 1)
    head = ('\ufeff// 문자열\r\n' + first.replace('\n', '\r\n')).encode()
    return {
        'test.gy': PROGRAM.encode(),
        'retry.gy': retry,
        'retry.expected': answer,
        'edited.gy': PROGRAM.replace('n - 3', 'n - 4').encode(),
        'single.gy': b'fn main()->i64 { return 41; }\n',
        'contract.gy': CONTRACT.encode(),
        'proof-edit.gy': updated.encode(),
        'proof-wrong.gy': updated.replace('return n+1;', 'return n+2;').encode(),
        'wrong.gy': CONTRACT.replace('return n+1;', 'return n+2;').encode(),
        'arith.gy': ARITHMETIC.encode(),
        'array.gy': ARRAY.encode(),
        'rec.gy': RECURSIVE.encode(),
        'first.gy': head,
        'first-edit.gy': head.replace(b'n - 3', b'n - 4'),
        'last.gy': ('\ufefffn another' + last).encode(),
        'bad.gy': '\ufeff// 오류\r\nfn main()->i64 { return "str"; }\r\n'.encode(),
        'affine.gy': (root / 'examples/affine.gy').read_bytes(),
    }


BASIC = r'''set -eu
ulimit -c 0
mkdir products
./cc --help >usage.txt
grep -F 'build [--jobs N]' usage.txt
grep -F 'build-many [--jobs N]' usage.txt
tr -d '\000' <usage.txt >clean-usage
cmp usage.txt clean-usage
echo 'PASS Linux help'
run() {
    "$@" >stdout
    grep -q '"ok":true' stdout
}
reject() {
    if "$@" >error; then echo "unexpected success: $*" >&2; exit 1; else test "$?" = 1; fi
    grep -q '"ok":false' error
}
same() {
    cmp "$1" "$2"
    cmp reference-log stdout
}
for n in '' 0 -1 +1 2.0 4x 9223372036854775808 18446744073709551617; do
    reject ./cc dev build --jobs "$n" test.gy -o unexpected
    grep -q '"code":"S500"' error
    test ! -e unexpected
done
reject ./cc dev build --jobs 2 --jobs 3 test.gy -o unexpected
grep -q '"code":"S500"' error
test ! -e unexpected
echo 'PASS invalid job requests'
for target in linux-x64 windows-x64; do
    for unit in test single arith array rec affine contract retry; do
        file=products/"$target.$unit"
        run ./old dev build "$unit.gy" -o "$file.base" --target "$target"
        cp stdout reference-log
        run ./cc dev build "$unit.gy" -o "$file.default" --target "$target"
        if test "$unit" = retry; then
            # The prior compiler retried the oversized inline expansion
            # using a smaller call sequence. Compare current serial and
            # parallel binaries, then check both programs independently.
            cmp reference-log stdout
            test "$(wc -c <"$file.default")" -gt 131072
        else
            same "$file.base" "$file.default"
        fi
        for n in 1 2 4; do
            run ./cc dev build --jobs "$n" "$unit.gy" -o "$file.$n" --target "$target"
            same "$file.default" "$file.$n"
        done
        echo "PASS full $unit $target"
    done
    file=products/"$target.many"
    run ./old dev build-many -o "$file.base" first.gy last.gy --target "$target"
    cp stdout reference-log
    for n in 1 2 4; do
        run ./cc dev build-many --jobs "$n" -o "$file.$n" first.gy last.gy --target "$target"
        same "$file.base" "$file.$n"
    done
    run ./old dev build-many --timed -o "$file.tbase" first.gy last.gy --target "$target"
    cp stdout reference-log
    run ./cc dev build-many --jobs 4 --timed -o "$file.t4" first.gy last.gy --target "$target"
    same "$file.tbase" "$file.t4"
    echo "PASS ordered timed and ordinary multi-unit $target"
    for cmd in object proof header; do
        file=products/"$target.$cmd"
        run ./old dev "$cmd" contract.gy -o "$file.base" --target "$target"
        cp stdout reference-log
        run ./cc dev "$cmd" contract.gy -o "$file.current" --target "$target"
        same "$file.base" "$file.current"
    done
    echo "PASS independent artifacts $target"
done
run ./old dev check contract.gy --json
cp stdout reference-log
run ./cc dev check contract.gy --json
cmp reference-log stdout
reject ./old dev proof wrong.gy -o unexpected
test ! -e unexpected
cp error wrong-proof
reject ./cc dev proof wrong.gy -o unexpected
test ! -e unexpected
cmp wrong-proof error
grep -q S324 error
for unit in bad wrong; do
    reject ./old dev build "$unit.gy" -o unexpected
    test ! -e unexpected
    cp error "$unit.error"
    for n in 1 2 4; do
        reject ./cc dev build --jobs "$n" "$unit.gy" -o unexpected
        cmp "$unit.error" error
        test ! -e unexpected
    done
    echo "PASS rejected $unit"
done
reject ./old dev build-many -o unexpected first.gy bad.gy
cp error multi-error
for n in 1 2 4; do
    reject ./cc dev build-many --jobs "$n" -o unexpected first.gy bad.gy
    cmp multi-error error
    test ! -e unexpected
done
echo 'PASS source diagnostics and invalid proof'
for n in 1 2 4; do
    test "$(products/linux-x64.test."$n" 5)" = 42
    test "$(products/linux-x64.many."$n" 5)" = 42
    test "$(products/linux-x64.single."$n")" = 41
    test "$(products/linux-x64.arith."$n" 3)" = 41
    test "$(products/linux-x64.array."$n" 3)" = 15
    test "$(products/linux-x64.rec."$n" 3)" = 12
    test "$(products/linux-x64.affine."$n")" = 41
    test "$(products/linux-x64.contract."$n" 3)" = 7
    test "$(products/linux-x64.retry."$n" 3)" = "$(cat retry.expected)"
done
test "$(products/linux-x64.retry.base 3)" = "$(cat retry.expected)"
echo 'PASS execution'
base=products/linux-x64.test.base
./cc dev build --jobs 2 test.gy -o out-a >a-log & a=$!
./cc dev build --jobs 2 test.gy -o out-b >b-log & b=$!
wait "$a"
wait "$b"
cmp "$base" out-a
cmp "$base" out-b
mkdir race
./cc dev build --jobs 2 test.gy -o race/same >a-race & a=$!
./cc dev build --jobs 2 test.gy -o race/same >b-race & b=$!
x=0
y=0
wait "$a" || x=$?
wait "$b" || y=$?
test "$((x+y))" = 1
cat a-race b-race | grep -q S503
cmp "$base" race/same
test "$(ls -A race)" = same
ln -s out-a existing
reject ./cc dev build --jobs 2 test.gy -o existing
grep -q S503 error
test -L existing
cmp out-a "$base"
echo 'PASS concurrent and exclusive publication'

# One ordinary host and three job counts at the same address-space limits.
for n in 1 2 4; do
    if (ulimit -v 49152 && exec ./cc dev build --jobs "$n" test.gy -o vm-denied) >vm-error; then
        echo "unexpected success under 48 MiB RLIMIT_AS"; exit 1
    else
        test "$?" = 1
    fi
    grep -q '"code":"S501"' vm-error
    test ! -e vm-denied
    (ulimit -v 77824 && exec ./cc dev build --jobs "$n" test.gy -o "vm-ok-$n") >vm-log
    cmp "$base" "vm-ok-$n"
    test "$(./vm-ok-"$n" 5)" = 42
done
echo 'PASS 48 MiB rejected and 76 MiB successful for jobs 1/2/4'
'''

FAULT = r'''
for bad in fail empty short signal postsignal launch late wrongrow nomem spurious wrongextent; do
    run "./$bad" dev build --jobs 1 test.gy -o "$bad-ok"
    cmp "$base" "$bad-ok"
    reject "./$bad" dev build --jobs 4 test.gy -o unexpected
    grep -q '"code":"S501"' error
    test ! -e unexpected
    case "$bad" in
        launch) grep -q 'cannot start all parallel workers' error ;;
        nomem) grep -q 'cannot allocate parallel build storage' error ;;
        *) grep -q 'parallel worker failed before linking' error ;;
    esac
    echo "PASS faulty $bad"
done
run ./fail dev build --jobs 4 single.gy -o unpartitioned
cmp products/linux-x64.single.base unpartitioned
for n in 2 4 5 9223372036854775807; do
    ./reorder dev build --jobs "$n" test.gy -o "order$n" >stdout 2>"trace$n"
    cmp "$base" "order$n"
    order=$(cat "trace$n")
    echo "ORDER $n $order"
    case "$n" in
        2) test "$order" = 2121 ;;
        4) echo "$order" | grep -Eq '^((234|243|324|342|423|432)1){2}$' ;;
        *) echo "$order" | grep -Eq 'MAXIMUM_ORDER' ;;
    esac
done
./reorder dev build --jobs 4 contract.gy -o order-leaf >stdout 2>trace-leaf
cmp products/linux-x64.contract.base order-leaf
grep -Eq '^(231|321)$' trace-leaf
echo 'PASS checked leaf replay and phase order'

# The limits probe redirects only the kernel path names to these
# private fixtures. The parser, scheduler and worker code are intact.
mkdir -p quotas/pool/group
printf '0::/pool/group\n' >membership
limit_case() {
    ./limits dev build --jobs 4 test.gy -o "limits-$1" >stdout 2>limit-ranks
    cmp "$base" "limits-$1"
    case "$2" in
        1) test ! -s limit-ranks ;;
        2) test "$(cat limit-ranks)" = 2121 ;;
        4) grep -Eq '^((234|243|324|342|423|432)1){2}$' limit-ranks ;;
        *) exit 1 ;;
    esac
    echo "PASS quota $1 ($2)"
}
limit_case absent 4
printf '250000 100000\n' >quotas/pool/cpu.max
printf 'max 100000\n' >quotas/pool/group/cpu.max
limit_case parent-cpu 2
printf '50000 100000\n' >quotas/pool/group/cpu.max
limit_case fractional 1
printf 'max 100000\n' >quotas/pool/cpu.max
printf '400000 100000\n' >quotas/pool/group/cpu.max
printf '12\n' >quotas/pids.max
printf '10\n' >quotas/pids.current
limit_case pids 2
printf '13\n' >quotas/pids.current
limit_case exhausted 1
printf 'max\n' >quotas/pids.max
printf '16777216\n' >quotas/pool/memory.max
limit_case missing-counter 1
printf '16777215\n' >quotas/pool/memory.current
limit_case memory 1
printf '9223372036854775807\n' >quotas/pool/memory.max
limit_case signed-max 4
printf '9223372036854775808\n' >quotas/pool/memory.max
limit_case overflow 1
printf 'max\n' >quotas/pool/memory.max
printf '1 0\n' >quotas/pool/group/cpu.max
limit_case invalid-period 1
printf '4:legacy:/unused\n0::/pool/group\n' >membership
printf '200000 100000\n' >quotas/pool/group/cpu.max
limit_case hybrid 2
# A non-descendant component cannot expose a file outside the hierarchy.
printf '0::/..\n' >membership
printf '100000 100000\n' >cpu.max
limit_case outside 4

./reorder dev build --jobs 2 retry.gy -o order-retry >stdout 2>trace-retry
cmp products/linux-x64.retry.default order-retry
grep -Eq '^2121$' trace-retry
echo 'PASS both worker phases preserve the expanded inline body'
mkdir interrupted
run ./procfd dev build --jobs 2 test.gy -o proc-output
cmp "$base" proc-output
reject ./procfd dev build --jobs 2 test.gy -o proc-output
grep -q S503 error
cmp "$base" proc-output
reject ./unsupported dev build --jobs 2 test.gy -o interrupted/unsupported
grep -q 'output filesystem lacks anonymous temporary files' error
test -z "$(ls -A interrupted)"
echo 'PASS unprivileged link fallback and unsupported filesystem'
if ./partial dev build --jobs 2 test.gy -o interrupted/file >partial-log 2>&1; then exit 1; fi
test ! -e interrupted/file
test -z "$(ls -A interrupted)"
echo 'PASS interrupted publication'
if cancelled=$(./cancel dev build --jobs 4 test.gy -o interrupted/cancelled 2>trap-log); then exit 1; fi
test "$cancelled" = P
test -z "$(ls -A interrupted)"
echo 'PASS no worker survives a cancelled coordinator'

force_stop() {
    probe="$1"
    dir="$2"
    old="$3"
    input="$4"
    shift 4
    mkdir "$dir"
    if test "$old" = yes; then printf prior >"$dir/image"; fi
    "./$probe" dev build --jobs 4 "$input" -o "$dir/image" "$@" >"$dir.log" 2>"$dir.err" &
    compiler_pid=$!
    delay=0
    while ! test -s "$dir.log"; do
        kill -0 "$compiler_pid"
        delay=$((delay+1))
        test "$delay" -le 1000
        sleep .01
    done
    test "$(cat "$dir.log")" = P
    if test "$old" = yes; then test "$(cat "$dir/image")" = prior
    else test ! -e "$dir/image"
    fi
    kill -KILL "$compiler_pid"
    status=0
    wait "$compiler_pid" || status=$?
    test "$status" = 137
    if test "$old" = yes; then
        test "$(ls -A "$dir")" = image
        test "$(cat "$dir/image")" = prior
    else
        test -z "$(ls -A "$dir")"
    fi
    test "$(cat "$dir.log")" = P
    echo "PASS SIGKILL $dir status=$status"
}
for victim in halt haltwrite; do
    for old_destination in no yes; do
        force_stop "$victim" "$victim-$old_destination" "$old_destination" test.gy
    done
done
if (ulimit -f 8 && ./cc dev build --jobs 2 test.gy -o interrupted/cutoff) >cutoff-log 2>&1; then exit 1; fi
test -z "$(ls -A interrupted)"
echo 'PASS no visible image at file-size limit'
# Include the separator in the measured parent prefix. Check publication
# with and without an already allocated membership buffer.
part=$(printf '%0199d' 0)
for width in 511 512 513 4094; do
    name=''
    while test $(( ${#name} + 200 )) -le "$width"; do name="$name$part/"; done
    last=$((width-${#name}-1))
    name="$name$(printf "%0${last}d" 0)/"
    test "${#name}" = "$width"
    mkdir -p "$name"
    for jobs in 1 4; do
        image="$name$jobs"
        run ./cc dev build --jobs "$jobs" test.gy -o "$image"
        cmp "$base" "$image"
        (cd -P "$name"; test "$(./"$jobs" 5)" = 42)
        reject ./cc dev build --jobs "$jobs" test.gy -o "$image"
        grep -q S503 error
        cmp "$base" "$image"
    done
    if test "$width" = 4094; then
        reject ./cc dev build --jobs 4 test.gy -o "${name}zz"
        grep -q S503 error
        (cd -P "$name"; test ! -e zz)
    fi
    echo "PASS parent length $width physical path and competing writer"
done
'''

CACHE = r'''
cp test.gy initial.gy
run ./cc dev build --jobs 1 test.gy -o cold1 --incremental state1
test -s state1
cmp "$base" cold1
run ./cc dev build --jobs 4 test.gy -o cold4 --incremental state4
test -s state4
cmp "$base" cold4
cmp state1 state4
cp stdout cold-log
for n in 1 2 4; do
    run ./cc dev build --jobs "$n" test.gy -o "warm$n" --incremental state1
    cmp "$base" "warm$n"
    cmp state1 state4
    grep -q '"cache":"hit"' stdout
done
echo 'PASS cache-independent output and cross-count reuse'
cp edited.gy test.gy
run ./old dev build test.gy -o editbase
run ./cc dev build --jobs 1 test.gy -o edit1 --incremental state1
cp stdout serial-edit-log
run ./cc dev build --jobs 4 test.gy -o edit4 --incremental state4
cmp edit1 editbase
cmp edit4 editbase
cmp state1 state4
cat serial-edit-log stdout
cmp serial-edit-log stdout
grep -q '"reusedBodies":2' stdout
test "$(./edit4 5)" = 41
run ./cc dev build --jobs 2 test.gy -o edit2 --incremental state4
cmp edit2 editbase
grep -q '"cache":"hit"' stdout
cp wrong.gy test.gy
reject ./cc dev build --jobs 4 test.gy -o unexpected --incremental state4
grep -q S324 error
test ! -e unexpected
cmp state1 state4
cp initial.gy test.gy
echo 'PASS cached edit and failed contract'
cp contract.gy live.gy
for n in 1 4; do
    run ./cc dev build --jobs "$n" live.gy -o "p$n" --incremental "proof$n"
    cat stdout
    cmp proof1 "proof$n"
done
cp proof-edit.gy live.gy
run ./old dev build live.gy -o new-p
for n in 1 4; do
    run ./cc dev build --jobs "$n" live.gy -o "p-edit$n" --incremental "proof$n"
    cp stdout "p-log$n"
    cat stdout
    cmp "p-edit$n" new-p
    test "$(./p-edit"$n" 2)" = 7
done
cmp proof1 proof4
cmp p-log1 p-log4
grep -q '"reusedProofs":1' p-log1
cp proof-wrong.gy live.gy
reject ./old dev build live.gy -o unexpected
cp error invalid-contract
for n in 1 4; do
    reject ./cc dev build --jobs "$n" live.gy -o unexpected --incremental "proof$n"
    cmp invalid-contract error
    test ! -e unexpected
done
cmp proof1 proof4
echo 'PASS reuse proof then reject changed implementation'
mkdir cache-race
./cc dev build --jobs 2 test.gy -o cache-race/one --incremental cache-race/shared >cache-log1 & q1=$!
./cc dev build --jobs 2 test.gy -o cache-race/two --incremental cache-race/shared >cache-log2 & q2=$!
wait "$q1"
wait "$q2"
cat cache-log1 cache-log2
cmp "$base" cache-race/one
cmp "$base" cache-race/two
run ./cc dev build --jobs 1 test.gy -o cache-hit --incremental cache-race/shared
grep -q '"cache":"hit"' stdout
cmp "$base" cache-hit
test "$(ls -A cache-race | wc -l)" = 3
echo 'PASS simultaneous incremental publication'
cp cache-race/shared saved-state
mkdir cutoff-cache
if (ulimit -f 8 && ./cc dev build --jobs 4 test.gy -o cutoff-cache/hit --incremental cache-race/shared) >cut-log 2>&1; then exit 1; fi
cmp cache-race/shared saved-state
test -z "$(ls -A cutoff-cache)"
if (ulimit -f 8 && ./cc dev build --jobs 4 edited.gy -o cutoff-cache/cold --incremental cutoff-cache/new) >cold-cut-log 2>&1; then exit 1; fi
test -z "$(ls -A cutoff-cache)"
reject ./cc dev build --jobs 4 test.gy -o cache-hit --incremental cache-race/shared
grep -q 'S503' error
cmp "$base" cache-hit
cmp saved-state cache-race/shared
echo 'PASS interrupted or competing cached executable publication'
run ./old dev build-many --timed -o grouped-ref first.gy last.gy --target windows-x64
for n in 1 4; do
    run ./cc dev build-many --jobs "$n" --timed -o "grouped$n" first.gy last.gy --target windows-x64 --incremental "units$n"
    cmp "grouped$n" grouped-ref
done
cmp units1 units4
run ./cc dev build-many --jobs 2 --timed -o grouped-hit first.gy last.gy --target windows-x64 --incremental units1
grep -q '"cache":"hit"' stdout
cmp grouped-hit grouped-ref
cp first.gy first-original
cp first-edit.gy first.gy
run ./old dev build-many --timed -o grouped-edit-ref first.gy last.gy --target windows-x64
for n in 1 4; do
    run ./cc dev build-many --jobs "$n" --timed -o "grouped-edit$n" first.gy last.gy --target windows-x64 --incremental "units$n"
    cmp "grouped-edit$n" grouped-edit-ref
    cp stdout "grouped-log$n"
done
cmp grouped-log1 grouped-log4
cmp units1 units4
reject ./old dev build-many --timed -o unexpected first.gy bad.gy --target windows-x64
cp error grouped-diagnostic
reject ./cc dev build-many --jobs 4 --timed -o unexpected first.gy bad.gy --target windows-x64 --incremental units4
cmp error grouped-diagnostic
test ! -e unexpected
cmp units1 units4
cp first-original first.gy
echo 'PASS cached multi-unit PE, timed edit and exact rejection'

'''

CACHE_FAULT = r'''
mkdir interrupted-cache
for failing in fail launch empty short signal postsignal late nomem spurious; do
    run "./$failing" dev build --jobs 1 test.gy -o "$failing-cache-ok" --incremental interrupted-cache/state
    cmp "$base" "$failing-cache-ok"
    cp interrupted-cache/state previous-state
    cp edited.gy test.gy
    reject "./$failing" dev build --jobs 4 test.gy -o interrupted-cache/program --incremental interrupted-cache/state
    grep -q '"code":"S501"' error
    cmp previous-state interrupted-cache/state
    test "$(ls -A interrupted-cache)" = state
    cp initial.gy test.gy
    run "./$failing" dev build --jobs 4 test.gy -o "$failing-hit" --incremental interrupted-cache/state
    grep -q '"cache":"hit"' stdout
    cmp "$base" "$failing-hit"
done
./reorder dev build --jobs 4 test.gy -o cache-order --incremental cache-order-state >stdout 2>cache-trace
cmp "$base" cache-order
grep -Eq '^(234|243|324|342|423|432)1$' cache-trace
echo 'PASS worker failure preserves prior snapshots and warm hits'

for victim in halt haltwrite; do
    cp test.gy trigger.gy
    run "./$victim" dev build --jobs 1 trigger.gy -o "$victim-control" --incremental "$victim-state"
    cmp "$base" "$victim-control"
    cp "$victim-state" "$victim-clean"
    if test "$victim" = halt; then cp edited.gy trigger.gy; fi
    for old_destination in no yes; do
        force_stop "$victim" "$victim-ic-$old_destination" "$old_destination" trigger.gy --incremental "$victim-state"
        cmp "$victim-clean" "$victim-state"
    done
done
'''


def suite(faults=False, cache=False, available_cpus=None):
    script = BASIC
    if faults:
        # The small input has five functions. On wider machines a request
        # above four must exercise all five, still ending each round at 1.
        if available_cpus is None:
            available_cpus = len(os.sched_getaffinity(0))
        count = min(available_cpus, PROGRAM.count('fn '))
        assert 4 <= count <= 5
        orders = (''.join(map(str, p)) for p in permutations(range(2, count+1)))
        pattern = '^((%s)1){2}$' % '|'.join(orders)
        script += FAULT.replace('MAXIMUM_ORDER', pattern)
    if cache:
        script += CACHE
        if faults:
            script += CACHE_FAULT
    return script + "echo 'PASS all requested groups'\n"


def run(compiler, reference, faults=False, cache=False):
    if not sys.platform.startswith('linux'):
        raise SystemExit('Use a Linux x64 host for the native worker tests.')
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        for name, value in inputs().items():
            (work / name).write_bytes(value)
        for name, binary in (('cc', compiler), ('old', reference)):
            shutil.copy(binary, work / name)
        if faults:
            if len(os.sched_getaffinity(0)) < 4:
                raise SystemExit('The completion-order test requires four allowed CPUs.')
            fault_compilers(compiler, work)
        result = subprocess.run(['sh', '-eu'], cwd=work, input=suite(faults, cache),
                                text=True, capture_output=True, timeout=360)
        print(result.stdout, end='')
        if result.returncode:
            raise SystemExit(f'Linux CLI suite exited {result.returncode}\n{result.stderr}')
        assert re.search(r'^PASS all requested groups$', result.stdout, re.M)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--compiler', type=Path, default=cc)
    p.add_argument('--reference', type=Path, required=True)
    p.add_argument('--faults', action='store_true')
    p.add_argument('--cache', action='store_true')
    args = p.parse_args()
    run(args.compiler.resolve(), args.reference.resolve(), args.faults, args.cache)
