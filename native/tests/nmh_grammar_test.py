"""Test the test generator, including the text actually submitted to Gyeol."""
import ast
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nmh_grammar import LANES, generate


def read_expression(expr, names, calls):
    """Independent reader for just the generated expression subset."""
    if isinstance(expr, ast.Name):
        return names[expr.id]
    if isinstance(expr, ast.Constant) and type(expr.value) is int:
        return expr.value
    if isinstance(expr, ast.Subscript):
        return names[expr.value.id][expr.slice.value]
    if isinstance(expr, ast.Call):
        if expr.func.id == 'call':
            return calls[expr.args[0].id][1]
        if expr.func.id == 'const':
            return names[expr.args[0].id]
        if expr.func.id == 'table':
            return names[expr.args[0].id][expr.args[1].value]
        args = [read_expression(a, names, calls) for a in expr.args]
        op = expr.func.id
        if op in calls:
            point, value = calls[op]
            if tuple(args) != point:
                raise ValueError('argument permutation')
            return value
        a, b = args
    elif isinstance(expr, ast.BinOp):
        a = read_expression(expr.left, names, calls)
        b = read_expression(expr.right, names, calls)
        op = {ast.Add: 'add', ast.Sub: 'sub', ast.Mult: 'mul',
              ast.BitAnd: 'band', ast.BitOr: 'bor', ast.BitXor: 'bxor'}[type(expr.op)]
    else:
        raise ValueError(ast.dump(expr))
    if op == 'add':
        return a + b
    if op == 'sub':
        return a - b
    if op == 'mul':
        return a * b
    if op == 'bxor':
        return a ^ b
    if op == 'band':
        return a & b
    if op == 'bor':
        return a | b
    raise ValueError(op)


def expression(text):
    return ast.parse(text.strip(), mode='eval').body


def read_program(raw):
    declarations, functions = {}, {}
    for line in raw.decode('ascii').splitlines():
        line = line.strip()
        if line.startswith('const '):
            key, data = line[6:-1].split(' = ')
            declarations[key] = ast.literal_eval(data)
        elif line.startswith('fn '):
            signature = re.fullmatch(r'fn (\w+)\(([^)]*)\)->i64 \{', line)
            fn, params = signature.groups()
            body = []
            functions[fn] = ([p.split(':')[0] for p in params.split(',')], body)
        elif line.startswith('let '):
            name, expr = line[4:-1].split(' = ')
            body.append((name.split(':')[0], expression(expr)))
        elif line.startswith('return '):
            body.append(('return', expression(line[7:-1])))
        elif line != '}' and not line.startswith('@'):
            raise ValueError(line)

    def calculate(point, changes=None):
        calls = {}
        for name, (params, steps) in functions.items():
            values = {**declarations, **(changes or {}), **dict(zip(params, point, strict=True))}
            for target, node in steps:
                values[target] = read_expression(node, values, calls)
            calls[name] = point, values['return']
        return {key: pair[1] for key, pair in calls.items()}

    return calculate


class Grammar(unittest.TestCase):
    def test_semantics(self):
        for lane in LANES:
            for index in range(16):
                with self.subTest(lane=lane, index=index):
                    seed = sha256(f'public-unit-{index}'.encode()).digest()
                    projects = generate(seed, index, lane)
                    self.assertEqual(projects, generate(seed, index, lane))
                    first = projects[0]
                    inputs = list(first.points())
                    outputs = []
                    for project in projects:
                        program = read_program(project.source())
                        alternative = read_program(project.source('alternate'))
                        policy = json.loads(project.policy())
                        formulas = {f['name']: expression(f['result']) for f in policy['functions']}
                        declared = {item['name']: item['values'][0] if item['kind']=='scalar' else item['values']
                                    for item in policy['constants']}
                        raw = re.findall(r'result:([^ }]+)', project.source().decode())
                        self.assertEqual(len(raw), len(formulas))
                        expanded = [expression(f) for f in raw]
                        rows = {}
                        for point in inputs:
                            args = {f'x{k}': v for k, v in enumerate(point)}
                            values = project.values(point)
                            self.assertEqual(program(point), values)
                            self.assertEqual(alternative(point), values)
                            calls = {}
                            for fn, expr in formulas.items():
                                calls[fn] = point, read_expression(expr, {**args, **declared}, calls)
                            self.assertEqual({key: item[1] for key, item in calls.items()}, values)
                            self.assertEqual([read_expression(v, args, {}) for v in expanded], list(values.values()))
                            rows[point] = values
                        for name in formulas:
                            for k in range(len(first.ranges)):
                                # Find an actual witness, varying only this axis.
                                outcomes = {}
                                for args, row in rows.items():
                                    outcomes.setdefault(args[:k] + args[k+1:], set()).add(row[name])
                                self.assertTrue(any(len(v) > 1 for v in outcomes.values()))
                        outputs.append([row['main'] for row in rows.values()])
                    for label in first.controls():
                        changed = read_program(first.source(label))
                        self.assertEqual([changed(x)['main'] for x in inputs],
                                         [v + (label == 'wrong') for v in outputs[0]])
                    if lane == 'byte-budget':
                        self.assertEqual(policy['functions'][0]['budget']['maxBytes'], 1)
                    elif first.constants:
                        self.assertNotEqual(outputs[0], outputs[1])
                        data = projects[1].constants[0]
                        change = {data.name: data.value if data.index is None else data.values}
                        for label in ('direct', 'alternate', 'unbound', 'wrong-slope'):
                            body = read_program(first.source(label))
                            actual = [body(x, change)['main'] for x in inputs]
                            self.assertEqual(actual == outputs[1], label in ('direct', 'alternate'))
                    else:
                        self.assertEqual(policy['functions'][0]['budget']['maxLiterals'], 0)

    def test_diversity(self):
        arities, shapes, ops, data, calls = set(), set(), set(), set(), set()
        for index in range(128):
            first, revised = generate(sha256(str(index).encode()).digest(), index)
            self.assertNotEqual(first.policy(), revised.policy())
            self.assertNotEqual(first.source(), first.source('alternate'))
            self.assertNotEqual(first, generate(bytes(32), index)[0])
            functions = json.loads(first.policy())['functions']
            result = re.findall(r'result:([^ }]+)', first.source().decode())[-1]
            self.assertEqual(len(functions), len(first.functions))
            arities.add(len(first.ranges))
            calls.add(len(functions))
            ops.update(re.findall(r'([a-z]+)\(', result))
            shapes.add(re.sub(r'[0-9]+', '#', result))
            data.update(d.index is None for d in first.constants)
        self.assertEqual(arities, {1, 2, 3, 4})
        self.assertEqual(calls, {1, 2, 3})
        self.assertEqual(data, {True, False})
        self.assertEqual(ops, {'add', 'sub', 'mul', 'bxor', 'band', 'bor'})
        self.assertGreater(len(shapes), len(arities) * len(ops))

    def test_invalid_trial(self):
        with self.assertRaises(ValueError):
            generate(b'', 0)
        with self.assertRaises(ValueError):
            generate(bytes(32), -1)
        with self.assertRaises(ValueError):
            generate(bytes(32), 0, 'unknown')


if __name__ == '__main__':
    unittest.main()
