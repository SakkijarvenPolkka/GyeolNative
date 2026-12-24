"""Convert a checked Preview 28/29 program into fresh canonical .gy files.

Run with -I -B -S. Both compilers inspect source only. No program is run.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


TOKEN = re.compile(r"""//[^\r\n]*|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|"""
                   r"""[A-Za-z_]\w*|0[xX][a-fA-F0-9]+|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|"""
                   r""">>>|>>|<<|->|\.\.|&&|\|\||[+*/%!=<>-]=|\S""", re.ASCII)
UPDATES = {'+=', '-=', '*=', '/=', '%='}
CONTINUE = UPDATES | set('=+-*/%|^&<>,.:!~') | {
    '&&', '||', '>=', '<=', '==', '!=', '<<', '>>', '>>>', '..'}


def replace(text, edits):
    pieces = []
    start = 0
    for a, b, new in sorted(edits, key=lambda row: row[:2]):
        if a < start or b < a:
            raise ValueError('overlapping edits')
        pieces.extend([text[start:a], new])
        start = b
    return ''.join(pieces) + text[start:]


class Tokens:
    """Keep valid source trivia and never recognize syntax inside a literal."""
    def __init__(self, text):
        self.text = text
        self.m = [m for m in TOKEN.finditer(text) if not m[0].startswith('//')]
        self.t = [m[0] for m in self.m]
        self.end = {}
        self.edits = []
        stack = []
        for i, token in enumerate(self.t):
            if token in '([{':
                stack.append(i)
            if token in ')]}':
                self.end[stack.pop()] = i
        if stack:
            raise ValueError('unexpected open delimiter in declaration')

    def part(self, i, j):
        return self.text[self.m[i].start():self.m[j-1].end()]

    def change(self, i, value):
        self.edits.append((*self.m[i].span(), value))

    def after(self, i, value):
        at = self.m[i].end()
        self.edits.append((at, at, value))

    def result(self):
        return replace(self.text, self.edits)

    def outer(self, i, j):
        while i < j:
            yield i
            i = self.end.get(i, i) + 1


def spelling(source, declared):
    s = Tokens(source)
    t = s.t
    for i, x in enumerate(t):
        if x.startswith('0X'):
            s.change(i, '0x' + x[2:])
        if x in declared or (i and t[i-1] == '.') or t[i+1:i+2] != ['(']:
            continue
        if x not in ('vec_get', 'map_get', 'vec_set', 'map_put'):
            continue
        stop = s.end[i+1]
        commas = [p for p in s.outer(i+2, stop) if t[p] == ',']
        s.change(i, '')
        s.change(i+1, '')
        s.change(commas[0], '[')
        if len(commas) == 2:
            s.change(commas[1], '] = ')
            s.change(stop, '')
        else:
            s.change(stop, ']')
    return s.result()


def parameters(s, left, fields=None):
    t = s.t
    i, stop = left + 1, s.end[left]
    owners = {}
    while i < stop:
        names = [i]
        while t[i+1] == ',':
            i += 2
            names.append(i)
        first = i + 2
        i = next((k for k in s.outer(first, stop) if t[k] == ','), stop)
        ty = s.part(first, i)
        kind = first + int(t[first] == 'mut')
        for n in names:
            if n != names[-1]:
                if fields and '@' in t[first:i]:
                    s.after(n, f':{t[first]} @offset({fields[t[n]]})')
                else:
                    s.after(n, ':' + ty)
            if t[kind] in ('vec', 'map'):
                owners[t[n]] = (t[kind], t[i-2])
        if fields and '@' in t[first:i] and len(names) > 1:
            s.change(i-2, str(fields[t[names[-1]]]))
        if i + 1 == stop:
            s.change(i, '')
        i += 1
    return owners


def contracts(header):
    # Ranges formerly accepted alongside resources belong to a scalar
    # spec. Move complete fields, including signs, never edited endpoints.
    s = Tokens(header)
    t = s.t
    blocks = {}
    for i, token in enumerate(t):
        if token == '@' and t[i+1] in ('spec', 'machine_contract'):
            blocks[t[i+1]] = (i, s.end[i+2])
    if not blocks:
        return header
    ranges, parts = [], {}
    scalar = 'spec' in blocks and 'result' in t[slice(*blocks['spec'])]
    for name, (a, b) in blocks.items():
        outer = list(s.outer(a+3, b))
        starts = [i for i in outer if t[i+1] == ':']
        changes = []
        for i, j in zip(starts, starts[1:] + [b]):
            if scalar and name == 'machine_contract' and re.fullmatch(r'range[0-3]', t[i]):
                ranges.append(s.part(i, j - int(t[j-1] == ',')))
                changes.append((s.m[i].start(), s.m[j-1].end(), ''))
            else:
                changes.extend((*s.m[p].span(), ' ') for p in outer if i <= p < j and t[p] == ',')
        left = s.m[a].start()
        parts[name] = replace(s.part(a, b+1), [(i-left, j-left, x) for i, j, x in changes])
    if ranges:
        part = Tokens(parts['spec'])
        part.after(2, ' ' + ' '.join(ranges) + ' ')
        parts['spec'] = part.result()
    if len(parts) == 2:
        first, second = blocks.values()
        middle = header[s.m[first[1]].end():s.m[second[0]].start()]
        text = parts['spec'] + (middle or ' ') + parts['machine_contract']
    else:
        text = next(iter(parts.values()))
    return header[:s.m[min(blocks.values())[0]].start()] + text + header[s.m[max(blocks.values())[1]].end():]


def branch_blocks(text):
    s = Tokens(text)
    t = s.t
    ends = {}
    for i in reversed(range(len(t)-2)):
        if t[i] != 'if':
            continue
        last = s.end[t.index('{', i+1)]
        if t[last+1:last+2] == ['else']:
            if t[last+2] == 'if':
                s.after(last+1, ' {')
                last = ends[last+2]
                s.after(last, ' }')
            else:
                last = s.end[last+2]
        ends[i] = last
    return s.result()


def body(source, result, owners, used):
    s = Tokens(source)
    t = s.t
    if t[0] == '=':
        s.change(0, '{ return ')
        s.after(len(t)-1, ' }' if t[-1] == ';' else '; }')
        return s.result()
    if t[1] == 'machine' and t[2] == 'x86_64':
        return source
    if t[1] in ('simd', 'kernel') and t[2] in ('u16x8', 'u32'):
        s.change(1, 'kernel')
        return s.result()

    def statement(i, j, env, tail):
        if i >= j:
            return
        h = t[i]
        if h in ('vec', 'map') and i+1 < j and t[i+1].isidentifier():
            kind = 'i64'
            if j == i+2:
                s.after(j-1, ':i64' if h == 'vec' else ':i64,i64')
            elif h == 'map':
                if ',' not in t[i:j]:
                    s.after(j-1, ',i64')
                else:
                    kind = t[i+4]
            env[t[i+1]] = h, kind
        if h in ('let', 'var', 'builder') and i+1 < j:
            env.pop(t[i+1], None)
        eq = next((k for k in s.outer(i, j) if t[k] in UPDATES), None)
        if eq is not None:
            kind, elem = env.get(h, ('', ''))
            if eq == i+1 and kind == 'vec':
                s.change(i, 'vec_push(' + h)
                s.change(eq, ',')
            else:
                prior = s.part(i, eq)
                if t[i+1] == '[':
                    close = s.end[i+1]
                    key = s.part(i+2, close)
                    if close != i+3:
                        # Bind side effects once. All names in the input
                        # are reserved, including later and outer bindings.
                        serial = len(used)
                        key = f'index{serial}'
                        while key in used:
                            serial += 1
                            key = f'index{serial}'
                        used.add(key)
                        value = s.part(i+2, close)
                        s.edits.append((s.m[i].start(), s.m[close].end(),
                                        f'let {key} = {value}; {h}[{key}]'))
                        prior = f'{h}[{key}]' + (s.part(close+1, eq) if close+1 < eq else '')
                    if kind == 'map' and close+1 == eq:
                        zero = '0.0' if elem == 'f64' else '0'
                        prior = f'map_get_or({h},{key},{zero})'
                s.change(eq, '= ' + prior + ' ' + t[eq][0] + ' (')
            s.after(j-1, ')')
        elif tail and result != 'unit' and h not in ('return', 'let', 'var', 'builder', 'map', 'vec') and '=' not in t[i:j]:
            s.change(i, 'return ' + h)
        if t[j] != ';':
            s.after(j-1, ';')

    def walk(a, b, env, outer=False):
        i = a
        j = a
        while j < b:
            if t[j] == '{':
                end = s.end[j]
                walk(j+1, end, env.copy())
                i = j = end+1
                continue
            j = s.end.get(j, j)
            if t[j] == ';':
                statement(i, j, env, False)
                i = j+1
            elif j+1 < b and t[j] not in CONTINUE and t[j+1] not in CONTINUE | {'{', ';', '[', '('}:
                gap = source[s.m[j].end():s.m[j+1].start()]
                if '\n' in gap or '\r' in gap:
                    statement(i, j+1, env, False)
                    i = j+1
            j += 1
        statement(i, b, env, outer)

    walk(1, len(t)-1, owners, True)
    return branch_blocks(s.result())


def convert(source, index, meta, declared, used):
    # inspect spans are physical UTF-8 bytes. Apply outer edits to those
    # bytes, without turning character offsets into byte offsets.
    edits = []
    for row in meta['structs'] + meta['functions']:
        if row['fileIndex'] != index:
            continue
        a, b = row['span']['start'], row['span']['end']
        if 'fields' in row:
            group = Tokens(source[a:b].decode())
            parameters(group, group.t.index('{'), {f['name']: f['offsetBytes'] for f in row['fields']})
            output = group.result()
        else:
            mid = row['body']['start']
            head = Tokens(source[a:mid].decode())
            pos = head.t.index('fn') + 2
            owners = parameters(head, pos)
            close = head.end[pos]
            if '->' not in head.t[close+1:]:
                head.after(close, '->' + row['result'])
            content = source[mid:b].decode()
            output = contracts(head.result()) + body(content, row['result'], owners, used)
        edits.append((a, b, output.encode()))
    segs, last = [], 0
    for a, b, data in sorted(edits):
        if not last <= a < b <= len(source):
            raise ValueError('invalid declaration span')
        segs.extend([source[last:a], data])
        last = b
    return spelling(b''.join(segs + [source[last:]]).decode(), declared).encode()


def inspect(compiler, paths):
    run = subprocess.run([compiler, 'inspect', *paths, '--json'], capture_output=True)
    if run.returncode:
        raise ValueError(f'{compiler.name} rejected the source. ' +
                         (run.stdout or run.stderr).decode('utf8', 'replace')[:1500])
    info = json.loads(run.stdout)
    if not info.get('ok') or info.get('schema') != 1:
        raise ValueError('unexpected inspect schema')
    return info


def interface(info):
    functions = [(f['fileIndex'], f['module'], f['name'], f['parameters'], f['result'],
                  f.get('id'), f.get('intent'), bool(f['machine']['proof'])) for f in info['functions']]
    records = [(r['fileIndex'], r['name'], r['fields']) for r in info['structs']]
    return functions, records


def migrate(previous, compiler, paths, dest):
    paths = [p.resolve(strict=True) for p in paths]
    if not paths or any(p.suffix != '.gy' for p in paths):
        raise ValueError('provide .gy source files in compilation order')
    # Preserve the relative layout when two linked units share a basename.
    # A fresh root and resolved relative paths prevent output aliasing.
    parent = Path(os.path.commonpath([p.parent for p in paths]))
    names = [p.relative_to(parent) for p in paths]
    if len({str(n).casefold() for n in names}) != len(names):
        raise ValueError('duplicate input or case-insensitive path collision')
    if dest.exists() or dest.is_symlink():
        raise ValueError('choose a new output directory')
    data = [p.read_bytes() for p in paths]
    if any(raw.startswith(b'//%gy1') for raw in data):
        raise ValueError('regenerate sources that contain a source map')
    with TemporaryDirectory(dir=dest.parent) as temp:
        units = [Path(temp)/name for name in names]
        for path, raw in zip(units, data):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        old = inspect(previous, units)
        declared = {f['name'] for f in old['functions']}
        used = set(declared)
        for raw in data:
            used.update(re.findall(r'[A-Za-z_]\w*', raw.decode(), re.ASCII))
        out = [convert(raw, i, old, declared, used.copy()) for i, raw in enumerate(data, 1)]
        for path, raw in zip(units, out):
            path.write_bytes(raw)
        new = inspect(compiler, units)
        if interface(old) != interface(new):
            raise ValueError('the program interface, contract presence or field layout changed')
    dest.mkdir()
    for name, raw in zip(names, out):
        (dest/name).parent.mkdir(parents=True, exist_ok=True)
        with (dest/name).open('xb') as f:
            f.write(raw)
    return dict(ok=True, files=len(names), functions=len(new['functions']), directory=str(dest))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--previous', type=Path, required=True, help='trusted 28 or 29 compiler')
    native = Path(__file__).resolve().parents[1]
    default = native/'build'/('gyeol.exe' if sys.platform == 'win32' else 'gyeol-linux-x64')
    parser.add_argument('--compiler', type=Path, default=default)
    parser.add_argument('-o', type=Path, required=True, help='new output directory')
    parser.add_argument('files', type=Path, nargs='+')
    args = parser.parse_args()
    try:
        print(json.dumps(migrate(args.previous.resolve(), args.compiler.resolve(), args.files, args.o)))
    except (OSError, ValueError, IndexError, KeyError) as e:
        parser.error(str(e))


if __name__ == '__main__':
    main()
