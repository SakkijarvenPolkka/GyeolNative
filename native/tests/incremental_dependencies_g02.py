"""Differential dependency tests for the public incremental build commands.

From native/ run with Python 3.10+ and a fresh output directory:
  python -I -B -S tests/incremental_dependencies_g02.py --compiler build/gyeol.exe \
      --baseline build/p38.exe --out build/deps

Only the candidate gets --incremental, always paired with its own ordinary
build. An optional earlier compiler checks ordinary builds independently.
The source programs, graph, answers and positions below do not depend on
the compiler's cache format or its implementation of invalidation.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys


WINDOWS = sys.platform == 'win32'
HOST = 'windows-x64' if WINDOWS else 'linux-x64'
BOM = b'\xef\xbb\xbf'


class Mismatch(AssertionError):
    pass


def require(ok, *context):
    if not ok:
        raise Mismatch(*context)


def digest(raw):
    return sha256(raw).hexdigest()


def equal_bytes(want, got, case):
    if want != got:
        i = next((i for i, (x, y) in enumerate(zip(want, got)) if x != y),
                 min(len(want), len(got)))
        raise Mismatch(case, 'first different byte', i, digest(want), digest(got))


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), 'duplicate JSON key', pairs)
    return result


def position(data, start):
    # Raw file offset includes a leading BOM. The first displayed column
    # starts after it. A CRLF is a single break even in a mixed file.
    lines = re.split(br'\r\n|\r|\n', data[:start].removeprefix(BOM))
    return len(lines), 1 + len(lines[-1])


def diagnostic(units, number, code, token, *, delta=0, size=None, **fields):
    raw = units[number-1]
    require(raw.count(token) == 1, code, token)
    pos = raw.index(token) + delta
    line, column = position(raw, pos)
    end = pos + (len(token) if size is None else size)
    return dict(ok=False, code=code, fileIndex=number, line=line, column=column,
                offset=pos, span=dict(start=pos, end=end), **fields)


def check_diagnostic(want, actual):
    require(actual.get('ok') is False and actual.get('message'), actual)
    for key, value in want.items():
        require(key in actual and type(actual[key]) is type(value) and actual[key] == value,
                'diagnostic', key, value, actual)


def impact(graph, roots):
    """Reach ancestors from the independently specified user call sites."""
    seen = set(roots)
    require(seen <= graph.keys(), seen, graph)
    while True:
        more = {fn for fn, calls in graph.items() if seen.intersection(calls)}
        if more <= seen:
            return seen
        seen.update(more)


def depths(graph):
    # The depth fixtures use ordinary non-tail calls. No cycle has a
    # finite maximum. The changed cycle is tested as a guard transition.
    incoming = {n: set() for n in graph}
    for source, children in graph.items():
        for child in children:
            incoming[child].add(source)
    heights = {}
    while len(heights) < len(graph):
        progress = False
        for node in graph.keys() - heights.keys():
            parents = incoming[node]
            if all(name in heights for name in parents):
                heights[node] = 1 + max((heights[name] for name in parents), default=0)
                progress = True
        if not progress:
            return None
    return heights


def qualified(row):
    return (row['module'] + '.' if row['module'] else '') + row['name']


def names(rows):
    return sorted(qualified(row) for row in rows)


def interval(data, bounds):
    a, b = bounds['start'], bounds['end']
    require(0 <= a < b <= len(data), bounds, len(data))
    return data[a:b]


def check_definition(row, raw):
    # The successful fixtures have no braces in comments or strings and
    # only the optional stable ID before fn. Scan physical bytes directly.
    symbol = re.escape(row['name'].encode())
    head, = re.finditer(br'(?:@id\("[^"]*"\) )?fn '+symbol+br'\(', raw)
    opening = raw.index(b'{', head.end())
    depth = 0
    for pos in range(opening, len(raw)):
        depth += (raw[pos] == 123) - (raw[pos] == 125)
        if depth == 0:
            require(row['span'] == dict(start=head.start(), end=pos+1)
                    and row['body'] == dict(start=opening, end=pos+1),
                    'physical declaration span', row['name'], row['span'], row['body'])
            return
    raise Mismatch('unterminated fixture declaration', row['name'])


def check_symbols(info, graph, units, image):
    rows = info['functions']
    require(names(rows) == sorted(graph), 'functions', names(rows), sorted(graph))
    bodies = {}
    for n, row in enumerate(rows):
        name = qualified(row)
        require(row['index'] == n and 1 <= row['fileIndex'] <= len(units), name, row)
        raw = units[row['fileIndex']-1]
        check_definition(row, raw)
        if row['module']:
            require(b'module '+row['module'].encode()+b';' in raw, name, raw)
        called = []
        for edge in row['calls']:
            require(0 <= edge['target'] < len(rows), name, edge)
            other = rows[edge['target']]
            require(interval(raw, edge['span']) == other['name'].encode(), name, edge)
            if other['module'] and other['module'] != row['module']:
                before = raw[:edge['span']['start']]
                require(before.endswith(other['module'].encode()+b'.'), 'module binding', name, edge)
            called.append(qualified(other))
        require(sorted(called) == sorted(graph[name]), name, called, graph[name])
        bodies[name] = interval(image, row['machine']['body'])
    return bodies


def check_query(reply, graph, watch):
    require(qualified(reply['symbol']) == watch, 'query symbol', reply['symbol'])
    direct = sorted(fn for fn, edges in graph.items() if watch in edges)
    for field, expected in [('dependencies', sorted(set(graph[watch]))),
                            ('callers', direct), ('impact', sorted(impact(graph, [watch])))]:
        actual = names(reply[field])
        require(actual == expected, watch, field, actual, expected)


def check_stats(stats, state, count, dirty, reuse):
    require(stats['cache'] == state, 'cache state', state, stats)
    for key in ('invalidated', 'reusedBodies', 'reusedProofs'):
        require(type(stats[key]) is int and 0 <= stats[key] <= count, key, stats)
    require(stats['reusedProofs'] == 0, stats)
    if dirty is not None:
        require(stats['invalidated'] == len(dirty), 'invalidation count', sorted(dirty), stats)
    require(stats['reusedBodies'] + stats['invalidated'] <= count, 'reused dirty body', stats)
    if reuse is not None:
        require(stats['reusedBodies'] == reuse, 'reuse count', reuse, stats)


class Series:
    def __init__(self, session, name):
        self.session = session
        self.cwd = session.out / name
        self.cwd.mkdir()
        self.cache = self.cwd / 'local.gic'
        self.last = None
        self.number = 0
        self.label = 'inputs'

    def control(self, name, check, *args):
        # Mutants here are in-memory observations. Never modify the compiler,
        # a real image on disk, or a live cache to manufacture a negative.
        try:
            check(*args)
        except Mismatch:
            self.row['rejected'].append(name)
            return
        raise Mismatch('accepted negative control', name)

    def invoke(self, exe, *args):
        p = subprocess.run([exe, *args], cwd=self.cwd, capture_output=True, input=b'',
                           timeout=30, creationflags=getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0))
        self.session.calls += 1
        with (self.cwd/'commands.jsonl').open('a', encoding='utf-8') as log:
            log.write(json.dumps(dict(step=self.label, command=[exe.name, *args],
                                      rc=p.returncode, stdout=p.stdout.decode('utf-8'),
                                      stderr=p.stderr.decode('utf-8'))) + '\n')
        return p

    def cli(self, exe, args, expected=None):
        p = self.invoke(exe, *args)
        require(p.returncode == int(expected is not None) and not p.stderr,
                args, p.returncode, p.stdout[:600], p.stderr)
        reply = json.loads(p.stdout, object_pairs_hook=unique)
        if expected is not None:
            check_diagnostic(expected, reply)
        else:
            require(reply.get('ok') is True, args, reply)
        return reply, p.stdout

    def run(self, exe, values):
        results = []
        for arg, expected in values.items():
            p = self.invoke(exe, str(arg))
            if isinstance(expected, str):
                require(p.returncode == 2 and p.stdout == b'' and
                        p.stderr.startswith(expected.encode() + b' '),
                        arg, expected, p.returncode, p.stdout, p.stderr)
            else:
                require(p.returncode == 0 and not p.stderr and
                        p.stdout == (str(expected) + ('\r\n' if WINDOWS else '\n')).encode(),
                        arg, expected, p.returncode, p.stdout, p.stderr)
            results.append((p.returncode, p.stdout, p.stderr))
        return results

    def snapshot(self):
        return digest(self.cache.read_bytes()) if self.cache.exists() else None

    def build(self, files, units, values, error):
        """Check the module, then compare cache-off, optional peer, and cache-on."""
        cc = self.session.compiler
        many = len(files) > 1
        target = self.session.target
        before = self.snapshot()
        self.row['cacheBefore'] = before
        check = ['check-many' if many else 'check', *files, '--json', '--target', target]
        _, checked = self.cli(cc, check, error)
        modes = [('full', cc)]
        if self.session.baseline:
            modes.append(('baseline', self.session.baseline))
        modes.append(('incremental', cc))
        for mode, exe in modes:
            dest = self.cwd/(f'{self.number:02d}-{mode}' + ('.exe' if target == 'windows-x64' else ''))
            require(not dest.exists(), dest)
            args = (['build-many', '-o', dest.name, *files] if many else
                    ['build', *files, '-o', dest.name])
            args.extend(['--target', target])
            if mode == 'incremental':
                args.extend(['--incremental', self.cache.name])
            reply, raw = self.cli(exe, args, error)
            require(all((self.cwd/f).read_bytes() == v for f, v in zip(files, units)),
                    'input changed', mode)
            if mode != 'incremental' or error is not None:
                require(self.snapshot() == before, mode, 'unexpected cache change')
            if error is not None:
                require(not dest.exists(), 'artifact after error', dest)
                equal_bytes(checked, raw, mode)
                self.row[mode] = reply
                continue
            image = dest.read_bytes()
            require(image.startswith(b'MZ' if target == 'windows-x64' else b'\x7fELF'), dest)
            self.row[mode] = digest(image)
            if mode != 'incremental':
                require(reply == {'ok': True}, reply)
            if mode == 'full':
                reference = image
            else:
                equal_bytes(reference, image, mode)
            if target == HOST:
                observed = self.run(dest, values)
                if mode == 'full':
                    expected = observed
                else:
                    require(observed == expected, 'execution differs', dest)
        self.row['cacheAfter'] = self.snapshot()
        if error is not None:
            wrong = dict(reply, span=dict(reply['span'], end=reply['span']['end']+1))
            self.control('wrong UTF-8 endpoint', check_diagnostic, error, wrong)
            return None
        return reference, reply['incremental']

    def step(self, label, units, *, graph=None, watch=None, values=None, error=None,
             changed=(), reuse=None, same=(), different=(), plans=(), max_depth=None,
             layout=None, equal_image=None):
        self.label = label
        self.number += 1
        units = tuple(u.encode() if isinstance(u, str) else u for u in units)
        files = [f'unit{i}.gy' for i in range(1, len(units)+1)]
        for name, raw in zip(files, units):
            path = self.cwd/name
            if not path.exists() or path.read_bytes() != raw:
                path.write_bytes(raw)
        self.row = dict(series=self.cwd.name, step=label, number=self.number, rejected=[],
                        sources=list(map(digest, units)), expected=error or values)
        pair = self.build(files, units, values, error)
        if error is not None:
            self.session.record(self.row)
            return
        image, stats = pair
        old = self.last
        hit = old is not None and units == old['units']
        heights = depths(graph)
        if max_depth is not None:
            require(heights and max(heights.values()) == max_depth, max_depth, heights)
        if hit:
            marked, reuse = set(), 0
            equal_bytes(old['image'], image, 'restored image')
            require(self.row['cacheBefore'] == self.row['cacheAfter'], 'modified cache on hit')
        else:
            require(self.row['cacheAfter'] and self.row['cacheAfter'] != self.row['cacheBefore'],
                    'missing update')
            if old is None or changed == '*':
                # A declaration edit conservatively invalidates the entire module.
                marked = set(graph)
            elif changed is None:
                # A BOM changes source identity and physical spans. The public
                # CLI does not prescribe a function count for this edit.
                marked = None
            else:
                require(changed and heights and old['heights'], 'missing edit model', label)
                deeper = {k for k, n in heights.items() if old['heights'][k] != n}
                marked = impact(graph, set(changed) | deeper)
                self.row['changedDepth'] = sorted(deeper)
        self.row.update(stats=stats, expectedDirty=sorted(marked) if marked is not None else None, focus=watch,
                        expectedImpact=sorted(impact(graph, [watch])))
        state = 'hit' if hit else 'written'
        check_stats(stats, state, len(graph), marked, reuse)
        if marked and old:
            self.control('missed invalidation', check_stats,
                         dict(stats, invalidated=len(marked)-1), state, len(graph), marked, reuse)
        cc = self.session.compiler
        info, _ = self.cli(cc, ['inspect', *files, '--symbols', '--json',
                                '--target', self.session.target])
        require(info['target'] == self.session.target, info['target'])
        bodies = check_symbols(info, graph, units, image)
        query, _ = self.cli(cc, ['query', *files, '--function', watch])
        check_query(query, graph, watch)
        if old and old['watch'] == watch and names(old['query']['impact']) != names(query['impact']):
            self.control('stale graph from previous build', check_query, old['query'], graph, watch)
        if len(query['impact']) > 1:
            stale = dict(query, impact=[r for r in query['impact'] if qualified(r) != 'main'])
            self.control('lost transitive caller', check_query, stale, graph, watch)
        machines = {qualified(f): f['machine'] for f in info['functions']}
        for name, group, field, expected in plans:
            actual = machines[name][group][field]
            require(actual == expected, name, group, field, actual, expected)
        if layout is not None:
            record, = info['structs']
            actual = (record['payloadBytes'], record['alignmentBytes'],
                      [f['offsetBytes'] for f in record['fields']])
            require(actual == layout, actual, layout)
        self.row['plans'] = plans
        if old:
            delta = {name for name, body in bodies.items() if body != old['bodies'][name]}
            self.row['bodyDelta'] = sorted(delta)
            require(set(different) <= delta and set(same) <= bodies.keys() - delta,
                    'unexpected machine body change', sorted(delta), same, different)
            if equal_image is not None:
                require((old['image'] == image) == equal_image, 'image relation', equal_image)
            if old['image'] != image:
                self.control('stale whole image', equal_bytes, image, old['image'], label)
            for name in different:
                before = old['bodies'][name]
                if len(before) == len(bodies[name]):
                    span = machines[name]['body']
                    mixed = image[:span['start']] + before + image[span['end']:]
                    self.control('stale body '+name, equal_bytes, image, mixed, label)
        self.last = dict(units=units, image=image, bodies=bodies, heights=heights,
                         watch=watch, query=query)
        self.session.record(self.row)


def source(t):
    # Different modules export equally named leaves. Move one call between
    # providers while keeping paths, byte count and the other caller fixed.
    def edit(label, provider, oak, elm, changed=(), **evidence):
        graph = {'main': ('router.batch', 'reserve'), 'reserve': (),
                 'router.batch': ('router.route', 'router.both'),
                 'router.route': (provider+'.tune',),
                 'router.both': ('oak.tune', 'elm.tune'), 'oak.tune': (), 'elm.tune': ()}
        units = ['import router;fn main(x:i64)->i64{return router.batch(x)+reserve(x);}'
                 'fn reserve(x:i64)->i64{return x*7+9;}',
                 'module router;import oak;import elm;'
                 'fn batch(x:i64)->i64{return route(x)+both(x);}'
                 'fn route(x:i64)->i64{return '+provider+'.tune(x)*3;}'
                 'fn both(x:i64)->i64{return oak.tune(x)*5+elm.tune(x);}',
                 f'module oak;fn tune(x:i64)->i64{{return x+{oak};}}',
                 f'module elm;fn tune(x:i64)->i64{{return x+{elm};}}']
        chosen = oak if provider == 'oak' else elm
        t.step(label, units, graph=graph, watch='oak.tune', changed=changed,
               values={x: 16*x + 3*chosen + 5*oak + elm + 9 for x in (-9, 11)},
               plans=[('router.route', 'ir', 'inlinedCalls', 1),
                      ('router.both', 'ir', 'inlinedCalls', 2)], **evidence)

    edit('cold', 'oak', 1, 9)
    edit('hit', 'oak', 1, 9)
    edit('rewire same width', 'elm', 1, 9, ('router.route',), reuse=3,
         same=('router.both', 'reserve'), different=('router.route',))
    edit('former provider still reaches both', 'elm', 4, 9, ('oak.tune',), reuse=2,
         same=('router.route', 'reserve'), different=('router.both', 'oak.tune'))
    edit('both providers', 'elm', 6, 8, ('oak.tune', 'elm.tune'), reuse=1,
         same=('reserve',), different=('router.route', 'router.both'))
    edit('restore edge and leaves', 'oak', 1, 9, ('router.route', 'oak.tune', 'elm.tune'),
         reuse=1, same=('reserve',), different=('router.route', 'router.both'))


def signature(t):
    graph = {'main': ('wrap', 'other'), 'wrap': ('use',), 'use': ('take',),
             'take': (), 'other': ()}
    def units(kind, arg, result='13'):
        return [b'fn main(x:i64)->i64{return wrap(x)+other(x);}'
                b'fn wrap(x:i64)->i64{return use(x)*2;}fn other(x:i64)->i64{return x-1;}',
                ('\ufeff// 결\r\nfn use(x:i64)->i64{let t="🌱";return take(x,'+arg+');}').encode(),
                ('@id("hub") fn take(x:i64,k:'+kind+')->i64{return x+'+result+';}').encode()]

    def good(label, kind, arg, expression='13', **expect):
        plus = int(arg if expression == 'k' else expression)
        t.step(label, units(kind, arg, expression), graph=graph,
               watch='take', values={x: 3*x+2*plus-1 for x in (-2, 12)}, **expect)

    good('bool', 'bool', 'true')
    for kind, arg, actual in [('i64', 'true', 'bool'), ('bool', '17', 'i64')]:
        bad = units(kind, arg)
        t.step('mismatched '+arg, bad, error=diagnostic(
            bad, 2, 'S305', arg.encode(), symbol='take', argIndex=2, expected=kind, actual=actual))
        if kind == 'i64':
            good('restore after mismatch', 'bool', 'true')
            good('repair call', 'i64', '17', changed='*')
    good('use new argument', 'i64', '17', 'k', changed=('take',), same=('other',))
    good('restore declaration', 'bool', 'true', changed='*')


def constant(t):
    # Exercise both inline constants and the separate integer table payload.
    graph = {'main': ('bill', 'spare'), 'bill': ('base', 'slot'), 'base': (),
             'slot': (), 'spare': ()}
    def units(bias, weight):
        return [b'fn main(x:i64)->i64{return bill(x)+spare(x);}'
                b'fn spare(x:i64)->i64{return x*3;}',
                b'fn bill(x:i64)->i64{return base(x)+slot(x);}'
                b'fn base(x:i64)->i64{return Bias+x;}fn slot(x:i64)->i64{return Rates[x%3];}',
                (f'\ufeff// 🌱\r\nconst Bias={bias};const Rates=[11,{weight},19];').encode()]

    for i, (bias, weight) in enumerate([(7, 4), (2**32+7, 4), (2**32+7, 8),
                                         (-2**63, 8), (2**63-1, 8)]):
        answers = {}
        for x in (1, 2):
            total = bias + 4*x + [11, weight, 19][x]
            answers[x] = (total + 2**63) % 2**64 - 2**63
        t.step(f'constant {bias} weight {weight}', units(bias, weight), graph=graph,
               watch='slot' if i == 2 else 'base', values=answers, changed='*',
               same=('spare',), equal_image=False)
    bad = units(2**63, 8)
    t.step('signed literal overflow', bad, error=diagnostic(bad, 3, 'S104', str(2**63).encode()))
    t.step('overflow recovery', units(7, 4), graph=graph, watch='base',
           values={1: 15, 2: 34}, changed='*')


def layout(t):
    graph = {'main': ('bill', 'spare'), 'bill': ('offset', 'width'), 'offset': (),
             'width': (), 'spare': ()}
    def units(off):
        return [b'fn main(x:i64)->i64{return bill(x)+spare(x);}fn spare(x:i64)->i64{return x*3;}',
                b'fn bill(x:i64)->i64{return offset(x)+width(x);}'
                b'fn offset(x:i64)->i64{return x+Off;}fn width(x:i64)->i64{return Size+x;}'
                b'const Off=offsetof(Packet,amount);const Size=sizeof(Packet);',
                (f'struct Packet @layout {{tag:u8,amount:u32 @offset({off}),stamp:i64}}').encode()]

    # Offsets 8 and 12 fit the very same envelope. A size-only key is stale.
    for off in (8, 12, 2**32+12, 2**32+16, 8):
        stamp = ((off+4+7)//8)*8
        t.step('offset '+str(off), units(off), graph=graph, watch='offset', changed='*',
               values={x: 5*x+off+stamp+8 for x in (0, 13)}, same=('spare',),
               layout=(stamp+8, 8, [0, off, stamp]), equal_image=False)
        if off == 12:
            bad = units(13)
            t.step('unaligned field', bad, error=diagnostic(bad, 3, 'S330', b'13'))

def effect(t):
    text_edits(t, False)


def local_effect(t):
    text_edits(t, True)


def text_edits(t, anchored):
    # In the first program the first allocation enables frame storage
    # globally. In the second a separate loop keeps it enabled. Changes
    # to the glyph then affect just the nested walk and its callers.
    graph = {'main': ('relay', 'mark'), 'mark': (), 'relay': ('bridge',),
             'bridge': ('glyph',), 'glyph': ()}
    loop = ('var total=0;for i in 0..n{let s=relay(i);total=total+byte_len(s);}')
    mark = 'fn mark(n:i64)->i64{return n*5;}'
    if anchored:
        graph.update(main=('walk', 'mark', 'keep'), walk=('relay',), keep=())
        caller = ('fn main(n:i64)->i64{return walk(n)+mark(n)+keep(1);}'+mark+
                  'fn keep(n:i64)->i64{var k=0;for j in 0..n{let s=str_concat("ab","c");'
                  'k=k+byte_len(s);}return k;}fn walk(n:i64)->i64{'+loop+'return total;}')
    else:
        caller = 'fn main(n:i64)->i64{'+loop+'return total+mark(n);}'+mark

    prior = False
    for label, alloc, tail in [('literal', False, 'abc'), ('same value allocated', True, 'abc'),
                               ('different UTF-8 width', True, '🌱'), ('literal again', False, '🌱')]:
        text = '결'+tail
        expr = f'str_concat("결","{tail}")' if alloc else f'"{text}"'
        units = [caller,
                 'fn relay(n:i64)->str{return bridge(n);}fn bridge(n:i64)->str{return glyph(n);}',
                 'fn glyph(n:i64)->str{return '+expr+';}']
        global_change = not anchored and prior != alloc
        plans = [('walk' if anchored else 'main', 'lifetimes', 'textLoops', int(alloc))]
        if anchored:
            plans.append(('keep', 'lifetimes', 'textLoops', 1))
        t.step(label, units, graph=graph, watch='glyph', changed='*' if global_change else ('glyph',),
               same=() if global_change else ('mark',), different=('main', 'mark') if global_change else (),
               values={n: n*(len(text.encode())+5)+(3 if anchored else 0) for n in (0, 1025)},
               plans=plans, equal_image=False)
        prior = alloc


def depth(t):
    # The same definitions straddle 255, 256 and 257 active frames. Replacing
    # one edge changes the longest paths to unedited callees. Their *other*
    # callers must participate too. A guard switch concerns the entire image.
    chain = [f'level{i}' for i in range(1, 254)]
    for target, extra, height, guard_change in [('tip', 0, 255, False), ('via', 2, 256, False),
                                                ('hop', 5, 257, True), ('via', 2, 256, True),
                                                ('tip', 0, 255, False)]:
        graph = {'main': (chain[0], 'hop', 'spare'), 'hop': ('via',), 'via': ('tip',),
                 'tip': (), 'spare': ()}
        source = ['fn main(x:i64)->i64{return level1(x)+hop(x)+spare(x);}',
                  'fn hop(x:i64)->i64{return via(x)+3;}fn via(x:i64)->i64{return tip(x)+2;}',
                  'fn tip(x:i64)->i64{return x*2;}fn spare(x:i64)->i64{return x*3+1;}']
        for fn, child in zip(chain, chain[1:]+[target]):
            graph[fn] = (child,)
            source.append(f'fn {fn}(x:i64)->i64{{return {child}(x)+1;}}')
        t.step(f'{height} frames', ['\n'.join(source)], graph=graph, watch='tip',
               values={x: 7*x+len(chain)+extra+6 for x in (-3, 11)}, max_depth=height,
               changed='*' if guard_change else (chain[-1],), equal_image=False)


def cycle(t):
    entry = ('fn main(x:i64)->i64{return begin(x)+spare(x);}'
             'fn spare(x:i64)->i64{return x*3+1;}'
             'fn begin(x:i64)->i64{if x<1{return 1;}return end(x-1)+1;}')
    for label, recursive in [('straight', False), ('back edge', True), ('cut edge', False)]:
        graph = {'main': ('begin', 'spare'), 'spare': (), 'begin': ('end',),
                 'end': ('begin',) if recursive else ()}
        code = entry+'fn end(x:i64)->i64{if x<1{return 2;}return '+(
            'begin(x-1)+2;}' if recursive else 'x+2;}')
        answers = {0: 2, 5: 25 if recursive else 23, 1000000: 'R004' if recursive else 4000003}
        t.step(label, [code], graph=graph, watch='begin', changed='*', values=answers,
               equal_image=False)


def inlining(t):
    graph = {'main': ('wrap', 'spare'), 'wrap': ('left', 'right'), 'left': ('shifted',),
             'right': ('shifted',), 'shifted': (), 'spare': ()}
    prefix = ('fn main(x:i64)->i64{return wrap(x)+spare(x);}'
              'fn spare(x:i64)->i64{return x*7;}fn wrap(x:i64)->i64{return left(x)+right(x);}'
              'fn left(x:i64)->i64{return shifted(x)*2;}fn right(x:i64)->i64{return shifted(x)+11;}'
              'fn shifted(x:i64)->i64{return ')
    for expr in ('x+2', 'x+6', '21/x', 'x+2'):
        code = prefix+expr+';}'
        pure = '/' not in expr
        if pure:
            values = {x: 10*x+3*int(expr[2:])+11 for x in (0, 3)}
        else:
            line, col = position(code.encode(), code.index('/'))
            values = {0: f'R001 {line}:{col}', 3: 53}
        t.step(expr, [code], graph=graph, watch='shifted', values=values, changed=('shifted',),
               same=('spare',), different=('left', 'right', 'shifted'), equal_image=False,
               plans=[(fn, 'ir', 'inlinedCalls', int(pure)) for fn in ('left', 'right')])


def positions(t):
    entry = b'fn main(x:i64)->i64{return relay(x);}'
    relay = b'fn relay(x:i64)->i64{return score(x)+1;}'
    graph = {'main': ('relay',), 'relay': ('score',), 'score': ()}
    body = 'fn score(n:i64)->i64{let label="결🌱";assert(n>0);return n;}'.encode()

    def valid(label, prefix, text=body, **options):
        raw = prefix + text
        line, col = position(raw, raw.index(b'assert'))
        t.step(label, [entry, relay, raw], graph=graph, watch='score',
               values={3: 4, 0: f'R008 3:{line}:{col}'}, **options)

    valid('original position', b'')
    valid('UTF-8 BOM only', BOM, changed=None, equal_image=True)
    prefix = BOM + '// 🌱\r\n// 결\r'.encode()
    valid('CRLF then CR', prefix, changed='*', equal_image=False)
    wide = body.replace('결🌱'.encode(), '결🌱결'.encode())
    valid('byte column only', prefix, wide, changed=('score',), equal_image=False)
    for label, malformed, code, token, delta, size in [
            ('unexpected scalar', '🌱'.encode(), 'S101', '🌱'.encode(), 0, 4),
            ('bad third byte', b'\xe2\x82Z', 'S105', b'\xe2\x82Z', 2, 1),
            ('surrogate', b'\xed\xa0\x80', 'S105', b'\xed\xa0\x80', 1, 1)]:
        # The flower in the prefix is deliberately repeated in the first error.
        raw = prefix + wide.replace(b'return n;', b'return ' + malformed + b';')
        units = [entry, relay, raw]
        marker = b'return '+token
        t.step(label, units, error=diagnostic(units, 3, code, marker,
                                             delta=len(b'return ')+delta, size=size))
    # A truncated scalar ends inside the middle file. The following file
    # must not supply the missing bytes or shift the physical error offset.
    bad = relay + b'\r\n// ' + b'\xf0\x90\x80'
    units = [entry, bad, prefix+wide]
    t.step('middle file EOF', units, error=diagnostic(units, 2, 'S105', b'\xf0\x90\x80', size=1))
    valid('hit after invalid bytes', prefix, wide)
    for ending in (b'\n', b'\r\n'):
        mapped = (BOM + b'//%gy1 1' + ending + b'//% 3 8 7 101 109' + ending +
                  b'fn score(n:i64)->i64{' + ending + b'if n>0{return n;}' + ending +
                  '// 🌱 } 결'.encode() + ending + b'} // }')
        units = [entry, relay, mapped]
        t.step('mapped missing return '+repr(ending), units, error=diagnostic(
            units, 3, 'S309', b'score', symbol='score', expected='i64',
            origin=dict(file=7, start=101, end=109), insertAt=mapped.index(b'} //')))
    valid('restore original', b'', changed='*', equal_image=False)


def origin(t):
    raw = 'fn ratio(x:i64)->i64{let s="결🌱";return 35/x;}'.encode()
    a = raw.index(b'/')
    before = b'fn main(x:i64)->i64{return relay(x);}fn relay(x:i64)->i64{return ratio(x)+1;}'
    graph = {'main': ('relay',), 'relay': ('ratio',), 'ratio': ()}
    for file, start in [(9, 1), (9, 2**32+1), (2**32+9, 2**32+1), (9, 1)]:
        end = start+7
        mapping = f'//%gy1 1\r\n//% {a} {a+1} {file} {start} {end}\r\n'.encode()
        t.step(f'map {file}/{start}', [before, BOM+mapping+raw], graph=graph, watch='ratio',
               values={5: 8, 0: f'R001 {file+1000}:{start}:{end}'}, changed='*', equal_image=False)


SUITES = (source, signature, constant, layout, effect, local_effect, depth, cycle, inlining, positions, origin)


class Session:
    def __init__(self, options):
        self.out = options.out.resolve()
        self.compiler = options.compiler.resolve(strict=True)
        self.baseline = options.baseline.resolve(strict=True) if options.baseline else None
        self.target = options.target
        self.calls = 0
        self.records = []

    def record(self, row):
        with (self.out/'steps.jsonl').open('a', encoding='utf-8') as out:
            out.write(json.dumps(row) + '\n')
        self.records.append(row)

    def test(self, selected):
        self.out.mkdir(parents=True)
        for suite in SUITES:
            if selected and suite.__name__ not in selected:
                continue
            series = Series(self, suite.__name__)
            try:
                suite(series)
            except Exception:
                print('Failure in', suite.__name__, series.label, file=sys.stderr)
                raise
        states = Counter(r['stats']['cache'] if 'stats' in r else 'diagnostic' for r in self.records)
        report = dict(compiler=digest(self.compiler.read_bytes()), host=HOST, target=self.target,
                      baseline=digest(self.baseline.read_bytes()) if self.baseline else None,
                      executed=self.target == HOST, calls=self.calls, cases=len(self.records),
                      states=states, rejected=Counter(k for r in self.records for k in r['rejected']))
        (self.out/'result.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
        print(json.dumps(report))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', required=True, type=Path)
    parser.add_argument('--baseline', type=Path)
    parser.add_argument('--target', choices=['linux-x64', 'windows-x64'], default=HOST)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--only', nargs='+', choices=[fn.__name__ for fn in SUITES])
    options = parser.parse_args()
    Session(options).test(options.only)


if __name__ == '__main__':
    main()
