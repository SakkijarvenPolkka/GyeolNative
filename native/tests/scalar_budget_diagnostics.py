"""Check byte and instruction allowances for ordinary scalar arithmetic via the CLI."""
import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, dev_command

OUTPUTS = ('proof', 'build', 'object', 'header')
MODES = ('check', 'export', 'inspect', 'fix', *OUTPUTS)
TARGETS = ('linux-x64', 'windows-x64')


def difference(byte_limit=7, op_limit=3, poly=False):
    proof = 'proof:poly ' if poly else ''
    instructions = '' if op_limit is None else f'max_instructions:{op_limit} '
    return ('\ufeff// 결 · max_bytes max_instructions\r\n'
            f'@spec {{range0:-2 1 range1:4 6 {proof}result:sub(x0,x1)}}\r\n'
            f'@machine_contract {{{instructions}target:x86_64 max_bytes:{byte_limit}}}\r\n'
            'fn delta(x:i64,y:i64)->i64 {return x-y;}\r\n'
            'fn main()->i64 {return delta(-2,4);}\r\n').encode()


def unique(pairs):
    obj = dict(pairs)
    assert len(obj) == len(pairs), pairs
    return obj


class Suite:
    def __init__(self, compiler, work):
        self.compiler, self.work = compiler, work
        self.passed = 0
        self.executed = 0

    def run(self, source, target, mode, error=None):
        unit = self.work / 'unit.gy'
        unit.write_bytes(source)
        suffix = '.exe' if mode == 'build' and target == 'windows-x64' else '.out'
        out = self.work / (str(self.passed) + suffix)
        if mode in OUTPUTS:
            args = [mode, unit, '-o', out]
        elif mode == 'inspect':
            args = ['inspect', unit, '--symbols', '--json']
        else:
            args = ['check', *(['--export'] if mode == 'export' else []), unit, '--json']
            if mode == 'fix':
                args.append('--fix-suggestions')
        result = invoke(dev_command(self.compiler, *args, '--target', target), self.work, int(bool(error)))
        reply = json.loads(result.stdout, object_pairs_hook=unique)
        assert unit.read_bytes() == source
        assert out.exists() == (not error and mode in OUTPUTS), (mode, reply)
        if mode == 'fix' and error:
            assert reply['complete'] is False and reply['ok'] is False, reply
            reply, = reply['diagnostics']
        if error:
            assert reply['ok'] is False and reply['code'] == error, reply
        else:
            assert reply['ok'] is True, reply
        self.passed += 1
        if error or mode not in OUTPUTS:
            return reply
        if mode == 'proof':
            row, = json.loads(out.read_bytes(), object_pairs_hook=unique)['exports']
            return row
        return out

    def location(self, source, target, mode, field, actual, limit, row, start, name):
        reply = self.run(source, target, mode, 'S324')
        pos = source.index(field.encode() + b':')
        assert reply['offset'] == pos and reply['span'] == dict(start=pos, end=pos+len(field)), reply
        prefix = source[:pos].split(b'\n')
        assert (reply['line'], reply['column']) == (len(prefix), len(prefix[-1])+1), reply
        failure = reply['contractFailure']
        assert (failure['reason'], failure['actual'], failure['limit']) == (field, actual, limit), reply
        assert failure['instruction'] == name, (target, mode, field, limit, name, failure)
        window = list(bytes.fromhex(row['hex'])[start:start+8])
        assert failure['byteWindow'] == window and failure['opcodeByte'] == window[0], failure
        # Offsets refer to the selected object format. Compare within the corresponding export.
        if mode in ('export', 'proof', 'header', 'object'):
            assert failure['objectOffset'] == row['offset'] + start, failure

    def subtract(self, target, poly):
        source = difference(poly=poly)
        row = self.run(source, target, 'proof')
        p = row['proof']
        assert (p['bytes'], p['instructions'], p['maxBytes'], p['maxInstructions']) == (7, 3, 7, 3)
        assert row['arithmetic'] == ('polynomial' if poly else 'exhaustive')
        assert row['spec']['cases'] == (4 if poly else 12)
        assert row['spec']['result'] == 'sub(x0,x1)'
        for mode in ('check', 'export', 'inspect', 'build', 'object', 'header'):
            result = self.run(source, target, mode)
            if mode == 'inspect':
                fn, = [f for f in result['functions'] if f['name'] == 'delta']
                view = fn['machine']['proof']
                assert (view['bytes'], view['instructions'], view['checkedFields']) == (7, 3, 259)
            if mode == 'object':
                start = row['offset']
                assert result.read_bytes()[start:start+7] == bytes.fromhex(row['hex'])
            if mode == 'header':
                assert b'delta' in result.read_bytes()
            if mode == 'build':
                assert bytes.fromhex(row['hex']) in result.read_bytes()
                if target == host:
                    assert int(invoke([result], self.work).stdout) == -6
                    self.executed += 1

        # The two register operations cost three bytes each. RET costs one.
        for index, (start, end, name) in enumerate(((0, 3, 'sub r64'), (3, 6, 'mov r64'), (6, 7, 'ret'))):
            for mode in MODES:
                self.location(difference(7, index, poly), target, mode, 'max_instructions',
                              3, index, row, start, name)
                for budget in range(start, end):
                    self.location(difference(budget, 3, poly), target, mode, 'max_bytes',
                                  7, budget, row, start, name)

        # Bytes keep priority when both limits fail, even in reverse declaration order.
        self.location(difference(4, 0, poly), target, 'proof', 'max_bytes', 7, 4, row, 3, 'mov r64')
        for b, n in ((8, None), (2**63-1, 2**63-1)):
            alt = self.run(difference(b, n, poly), target, 'proof')
            assert alt['hex'] == row['hex'] and alt['spec'] == row['spec']
            assert alt['proof']['maxBytes'] == b
            if n is None:
                assert 'maxInstructions' not in alt['proof']
            else:
                assert alt['proof']['maxInstructions'] == n
        wrong = source.replace(b'return x-y;', b'return y-x;')
        bad = self.run(wrong, target, 'proof', 'S324')['contractFailure']
        assert (bad['reason'], bad['inputs'], bad['expected'], bad['actual']) == (
            'spec_mismatch', [-2, 4], -6, 6), bad

    def extrema(self, target):
        source = (root / 'examples/clamp_offset.gy').read_bytes()
        row = self.run(source, target, 'proof')
        assert (row['proof']['bytes'], row['proof']['instructions']) == (38, 8)
        widths = (10, 3, 4, 10, 3, 4, 3, 1)
        names = ('mov r64', 'cmp r64', 'cmovl r64', 'mov r64', 'cmp r64', 'cmovg r64', 'mov r64', 'ret')
        start = 0
        for index, (width, name) in enumerate(zip(widths, names)):
            changed = source.replace(b'max_instructions: 8', f'max_instructions: {index}'.encode())
            self.location(changed, target, 'proof', 'max_instructions', 8, index, row, start, name)
            for budget in range(start, start + width):
                changed = source.replace(b'max_bytes: 64', f'max_bytes: {budget}'.encode())
                self.location(changed, target, 'proof', 'max_bytes', 38, budget, row, start, name)
            start += width


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('tests require assertions')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    options = parser.parse_args()
    with TemporaryDirectory(prefix='scalar-budgets-') as temp:
        suite = Suite(options.compiler.resolve(strict=True), Path(temp))
        for target in TARGETS:
            for poly in (False, True):
                suite.subtract(target, poly)
            suite.extrema(target)
        print(json.dumps(dict(passed=suite.passed, host=host, executed=suite.executed)))
