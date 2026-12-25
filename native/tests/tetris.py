"""Check the rules of the terminal game, then play it on a pseudoterminal."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, root, host, invoke

folder = root/'examples/tetris'
checks = 0

# The stubs replace a platform file. Every assertion runs inside Gyeol.
rules = '''
@unsafe fn clock_ms()->i64 {return 0;}
@unsafe fn read_key(wait:i64)->i64 {return KEY_QUIT;}

fn piece(kind:i64,turn:i64,x:i64,y:i64)->Game {
    return Game(kind,turn,x,y,NO_PIECE,false,1,2,3,0,7,0,0,false);
}

fn main()->i64 {
    let board=bytes(ROWS*WIDTH);
    // Four cells per rotation, and four turns return to the start.
    for k in 0..7 {
        for t in 0..4 {
            var n=0;
            for i in 0..16 {if filled(k,t,i&3,i>>2) {n=n+1;}}
            assert(n==4);
            var g=piece(k,t,3,8);
            for i in 0..4 {g=rotated(board,g,1);}
            assert(g.turn==t && g.x==3 && g.y==8);
            g=rotated(board,rotated(board,g,1),3);
            assert(g.turn==t && g.x==3 && g.y==8);
        }
    }
    // Walls stop a move. The upright I kicks away from each wall.
    assert(shifted(board,piece(1,0,-1,5),-1,0).x==-1);
    assert(shifted(board,piece(1,0,7,5),1,0).x==7);
    let left=rotated(board,piece(0,1,-2,8),1);
    assert(left.turn==2 && left.x==0 && left.y==8);
    let right=rotated(board,piece(0,1,7,8),1);
    assert(right.turn==2 && right.x==6 && right.y==8);
    // A floor kick lifts a flat I by two rows.
    let up=rotated(board,piece(0,0,3,20),1);
    assert(up.turn==1 && up.x==4 && up.y==18);

    // Every bag of seven holds each piece once.
    var g=started(board,1234);
    vec order:i64;
    vec_push(order,g.kind);vec_push(order,g.next1);vec_push(order,g.next2);
    for i in 0..67 {vec_push(order,g.next3);g=drawn(g);}
    for b in 0..10 {
        var seen=0;
        for i in 0..7 {seen=seen|(1<<order[b*7+i]);}
        assert(seen==127);
    }

    // Fill four rows except one column and drop an upright I into it.
    // A marker above them must come down by exactly four rows.
    for y in 18..22 {for x in 0..9 {board[y*WIDTH+x]=3;}}
    board[17*WIDTH]=5;
    var tall=piece(0,1,7,2);
    tall.lines=9;
    tall=landed(board,tall);
    assert(tall.y==18);
    let after=locked(board,tall);
    assert(after.score==800 && after.lines==13 && level(after)==2);
    assert(after.kind==1 && after.next1==2 && !after.over);
    for i in 0..ROWS*WIDTH {assert((board[i]==5)==(i==21*WIDTH));}
    for i in 0..ROWS*WIDTH {assert(board[i]==0 || i==21*WIDTH);}
    // Separated full rows collapse around the row between them.
    for x in 0..10 {board[19*WIDTH+x]=1;board[21*WIDTH+x]=1;}
    board[20*WIDTH+4]=6;
    assert(sweep(board)==2 && board[21*WIDTH+4]==6);
    assert(sweep(board)==0);

    // Hold works once per piece, and a full column ends the game.
    g=started(board,5);
    let first=g.kind;
    let kept=swapped(board,g);
    assert(kept.hold==first && kept.kind==g.next1 && kept.held);
    assert(swapped(board,kept).kind==kept.kind);
    var free=kept;
    free.held=false;
    assert(swapped(board,free).kind==first);
    for y in 1..22 {board[y*WIDTH+4]=1;}
    assert(entered(board,g,2).over);
    var fast=g;
    fast.lines=5000;
    assert(fall_ms(fast)==17 && fall_ms(g)==800);
    return 42;
}
'''


def check(ok, detail):
    global checks
    assert ok, detail
    checks += 1


def build(target, sources, output):
    invoke([cc,'build-many','-o',output,*sources,'--target',target],output.parent)
    check(output.is_file(), target)
    return output


def play(program):
    """Drop pieces until the game ends, then restart, pause and quit."""
    import fcntl, os, pty, select, struct, subprocess, termios
    main, side = pty.openpty()
    fcntl.ioctl(side, termios.TIOCSWINSZ, struct.pack('4H',24,80,0,0))
    before = termios.tcgetattr(side)
    child = subprocess.Popen([program],stdin=side,stdout=side,stderr=side)
    output = b''

    def until(pattern, keys=b'', limit=10):
        """Repeat keys until new output matches the pattern."""
        nonlocal output
        start, end = len(output), time.monotonic()+limit
        while True:
            if keys: os.write(main, keys)
            if select.select([main],[],[],.02)[0]: output += os.read(main,65536)
            found = re.search(pattern, output[start:])
            if found: return found
            assert time.monotonic() < end, (pattern,output[-300:])

    try:
        until('종료'.encode())
        check(not termios.tcgetattr(side)[3] & (termios.ECHO|termios.ICANON|termios.ISIG),'raw mode')
        # Moves alone must not score. Repeated hard drops must end the game.
        os.write(main,b'\x1b[D\x1b[C\x1b[A\x1bOB')
        until(rb'\x1b\[9;3H1\x1b')
        until('게임 끝'.encode(),b' ')
        os.write(main,b'r')
        until(rb'\x1b\[2J(?s:.*)\x1b\[9;3H0\x1b')
        os.write(main,b'p')
        until('일시정지'.encode()+rb'\x1b')
        os.write(main,b'\x03')
        until('점수 '.encode()+rb'0\r?\n')
        check(child.wait(5) == 0, 'exit status')
        check(output.count(b'\x1b[?1049h') == output.count(b'\x1b[?1049l') == 1, 'screen')
        check(termios.tcgetattr(side) == before, 'terminal mode')
    finally:
        if child.poll() is None: child.kill()
        child.wait()
        os.close(main)
        os.close(side)


def run(work):
    game = folder/'tetris.gy'
    images = {}
    for target in ('linux-x64','windows-x64'):
        suffix = '.exe' if target.startswith('windows') else ''
        binding = folder/f'tetris-{target.split("-")[0]}.gy'
        images[target] = build(target,[game,binding],work/f'game-{target}{suffix}')
    source = work/'rules.gy'
    source.write_text(rules,'utf8',newline='\n')
    program = build(host,[game,source],work/('rules.exe' if host.startswith('windows') else 'rules'))
    check(invoke([program],work).stdout.strip() == b'42', 'rules')
    # Redirected input is an ordinary error and leaves stdout empty.
    refused = invoke([images[host]],work,2)
    check(not refused.stdout and b'run this game' in refused.stderr, refused)
    if host == 'linux-x64': play(images[host])


if __name__ == '__main__':
    with TemporaryDirectory(prefix='tetris-',dir=root/'build') as d:
        run(Path(d))
    print(json.dumps(dict(host=host, passed=checks)))
