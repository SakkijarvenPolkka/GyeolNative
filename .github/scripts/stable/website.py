"""Check the release links and run the interactive site's examples against a fresh installation."""
from hashlib import sha256
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit
import argparse
import json
import re
import subprocess
import sys


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.targets = set()

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag == 'a' and attr.get('href'):
            self.links.append(attr['href'])
        if 'id' in attr:
            assert attr['id'] not in self.targets, attr['id']
            self.targets.add(attr['id'])


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def inspect(root, page, version, assets):
    release = 'v' + version
    prefix = '/SakkijarvenPolkka/GyeolNative/'
    parsed = Links()
    parsed.feed(page)
    parsed.close()
    file_links = set()
    files = {'Gyeol-' + version + '-' + x + '.zip' for x in
             ('win64-offline', 'linux-x64-offline', 'src', 'tools', 'verifiers', 'kernels', 'bmp', 'verification')}
    files.update(['SHA256SUMS', 'verification.json'])
    anchors = 0
    for href in parsed.links:
        u = urlsplit(href)
        if href.startswith('#'):
            assert u.fragment in parsed.targets, href
            continue
        assert u.scheme == 'https', href
        if u.netloc != 'github.com' or not u.path.startswith(prefix):
            continue
        path = unquote(u.path[len(prefix):])
        if path.startswith(('blob/', 'tree/')):
            mode, tag, name = path.split('/', 2)
            assert tag == release and name and not u.query, href
            ref = (root / name).resolve(strict=True)
            assert ref.is_relative_to(root) and ref.is_file() == (mode == 'blob'), href
            if u.fragment:
                titles = re.findall(r'^#+\s+(.+)$', ref.read_text(encoding='utf-8'), re.M)
                names = {re.sub(r'[^\w -]', '', t.lower()).replace(' ', '-') for t in titles}
                assert unquote(u.fragment) in names, href
                anchors += 1
        elif path.startswith('releases/download/'):
            group, category, tag, name = path.split('/', 3)
            assert tag == release and name in files and not u.query and not u.fragment, href
            file_links.add(name)
        else:
            assert path in {'issues', 'releases', 'releases/tag/' + release}, href
    assert file_links == files and anchors and '/releases/tag/' + release + '"' in page
    assert version + '-rc.' not in page and '정식 출시 후보' not in page
    if assets:
        lines = (assets / 'SHA256SUMS').read_text(encoding='ascii').splitlines()
        index = {}
        for line in lines:
            pin, name = line.split('  ', 1)
            assert re.fullmatch('[0-9a-f]{64}', pin)
            assert re.fullmatch('[A-Za-z0-9_.-]+', name) and name not in index
            p = assets / name
            assert not p.is_symlink() and p.is_file() and digest(p) == pin, name
            index[name] = pin
        assert files - {'SHA256SUMS'} <= index.keys()
    return dict(links=len(parsed.links), anchors=anchors, downloads=sorted(files), assetsVerified=bool(assets))


def exercise(native, page, version):
    win = sys.platform == 'win32'
    ext = '.exe' if win else ''
    cc = native / 'build' / ('gyeol.exe' if win else 'gyeol-linux-x64')
    assert cc.is_file() and not cc.is_symlink()
    measured = dict(compiler=digest(cc), cases=[], host='windows-x64' if win else 'linux-x64')
    with TemporaryDirectory(prefix='site-') as temp:
        work = Path(temp).resolve()
        def run(args, exit=0):
            p = subprocess.run(list(map(str, args)), cwd=work, stdin=subprocess.DEVNULL,
                               capture_output=True, timeout=60)
            assert p.returncode == exit and not p.stderr, (args[1:], p.returncode, p.stdout[:320], p.stderr[:320])
            return p.stdout
        def dev(kind, src, dest, passed=True):
            assert not dest.exists()
            data = json.loads(run([cc, 'dev', kind, src, '-o', dest], int(not passed)))
            assert dest.is_file() == passed
            if passed:
                assert data == {'ok': True, 'certified': False, 'mode': 'development'}, data
            return data
        assert run([cc, '--version']).decode().strip() == version
        answer, = re.findall(r'<code>(fn main\(\)-&gt;i64 \{.*?\})</code>', page, re.S)
        (work / 'answer.gy').write_bytes(unescape(answer).encode())
        first = work / ('answer' + ext)
        dev('build', 'answer.gy', first)
        assert run([first]).splitlines() == [b'42']
        measured['answer'] = 42
        translator = work / ('translate' + ext)
        dev('build', native / 'examples/frontend.gy', translator)
        sample = (native / 'examples/contrast.txt').read_text(encoding='utf8')
        assert sample.count('let d = a - b;') == sample.count('return max(d,-d);') == 1
        cases = re.findall(r"^  '[^']+': \{ d: '([^']+)', r: '([^']+)', .+?reply: (.+?), why:", page, re.M)
        assert len(cases) == len(set(cases)) == 5
        for i, (body, result, reply) in enumerate(cases):
            program = sample.replace('let d = a - b;', f'let d = {body};')
            program = program.replace('return max(d,-d);', f'return {result};')
            assert re.fullmatch(r'[ a-z0-9()+,-]+', body + result)
            src, ir, proof = [work / (str(i) + end) for end in ('.txt', '.gir', '.json')]
            src.write_bytes(program.encode())
            run([translator, src.name, ir.name])
            bad = re.fullmatch(r"fail\('(\d+),(\d+)', (-?\d+), (-?\d+)\)", reply)
            report = dev('proof', ir, proof, not bad)
            if bad:
                a, b, expected, actual = map(int, bad.groups())
                error = report['contractFailure']
                assert report['code'] == 'S324' and error['reason'] == 'spec_mismatch', report
                assert error['inputs'] == [a, b] and abs(a - b) == error['expected'] == expected
                assert error['actual'] == actual != expected
                measured['cases'].append(dict(body=body, result=result, counterexample=[a, b, expected, actual]))
            else:
                assert json.loads(reply[1:-1]) == report
                symbol, = json.loads(proof.read_bytes())['exports']
                assert symbol['spec']['cases'] == 256**2
                measured['cases'].append(dict(body=body, result=result, checks=symbol['spec']['cases']))
        assert sum('counterexample' in k for k in measured['cases']) == 3
        hexwords = re.findall(r'<span>([0-9a-f]{2})</span>', page.split('<div class="bytes">')[1].split('<div class="cols limit"')[0])
        body = bytes.fromhex(''.join(hexwords))
        assert body and len(body) == 11
        code = (native / 'examples/affine.gy').read_bytes()
        assert code.count(b'max_bytes: 32') == 1
        source = work / 'affine.gy'
        source.write_bytes(code.replace(b'max_bytes: 32', b'max_bytes: 11'))
        data = work / 'affine.json'
        obj = work / 'affine.o'
        dev('proof', source, data)
        dev('object', source, obj)
        symbol, = json.loads(data.read_bytes())['exports']
        assert symbol['proof']['bytes'] == len(body) and symbol['proof']['instructions'] == 4, symbol
        assert obj.read_bytes().count(body) == 1
        source.write_bytes(code.replace(b'max_bytes: 32', b'max_bytes: 10'))
        err = dev('proof', source, work / 'rejected.json', False)
        assert err['code'] == 'S324' and err['contractFailure']['reason'] == 'max_bytes', err
        measured['affine'] = dict(body=body.hex(), accepted=len(body), rejected=len(body)-1)
        assert measured['compiler'] == digest(cc)
    return measured


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[3])
    cli.add_argument('--native', type=Path, help='path to the native directory from the installed kit')
    cli.add_argument('--assets', type=Path, help='path to downloaded release files')
    args = cli.parse_args()
    if not __debug__:
        raise SystemExit('Assertions required')
    root = args.root.resolve(strict=True)
    page = (root / 'docs/index.html').read_text(encoding='utf8')
    version = json.loads((root / 'native/docs/language.json').read_bytes())['version']
    data = dict(version=version, static=inspect(root, page, version, args.assets))
    if args.native:
        data['commands'] = exercise(args.native.resolve(strict=True), page, version)
    print(json.dumps(data, sort_keys=True))


if __name__ == '__main__':
    main()
