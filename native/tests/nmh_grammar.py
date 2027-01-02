"""Closed-i64-v2 test grammar. No compiler, fixture or project I/O.

Build intent first. Interpret that intent with checked Python integers. Lower
it separately to prefix formulas, direct Gyeol and a second implementation.
No output of the tool under test participates in generation or selection.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from hashlib import sha256
from itertools import product
import json
import operator
from random import Random

SYMBOL = {'add': '+', 'sub': '-', 'mul': '*', 'band': '&', 'bor': '|', 'bxor': '^'}
APPLY = {'add': operator.add, 'sub': operator.sub, 'mul': operator.mul,
         'band': operator.and_, 'bor': operator.or_, 'bxor': operator.xor}
RING = ('add', 'sub', 'mul')
WORDS = ('band', 'bor', 'bxor')
LANES = ('grammar', 'byte-budget', 'dead-term', 'zero-literals', 'folded-data', 'equal-roles')


@dataclass(frozen=True)
class Datum:
    name: str
    values: tuple[int, ...]
    index: int | None

    @property
    def value(self):
        return self.values[0 if self.index is None else self.index]

    def reference(self):
        return self.name if self.index is None else f'{self.name}[{self.index}]'

    def declaration(self):
        value = self.value if self.index is None else list(self.values)
        return f'const {self.name} = {value};'


@dataclass(frozen=True)
class Literal:
    value: int


@dataclass(frozen=True)
class Binary:
    op: str
    left: Expr
    right: Expr


# int = argument slot, str = direct child forwarding all arguments in order.
Expr = int | str | Literal | Datum | Binary


def evaluate(node: Expr, point, calls):
    if isinstance(node, int):
        return point[node]
    if isinstance(node, str):
        return calls[node]
    if isinstance(node, Binary):
        a = evaluate(node.left, point, calls)
        b = evaluate(node.right, point, calls)
        value = APPLY[node.op](a, b)
        if not -(1 << 63) <= value < (1 << 63):
            raise OverflowError((node, point))
        return value
    return node.value


def formula(node: Expr, children):
    if isinstance(node, int):
        return f'x{node}', 1
    if isinstance(node, str):
        return children[node]
    if isinstance(node, Binary):
        a, n = formula(node.left, children)
        b, m = formula(node.right, children)
        return f'{node.op}({a},{b})', n + m + 1
    return str(node.value), 1


def policy_expression(node: Expr):
    """Retain every external origin independently of its approved value."""
    if isinstance(node, int):
        return f'x{node}'
    if isinstance(node, str):
        return f'call({node})'
    if isinstance(node, Datum):
        if node.index is None:
            return f'const({node.name})'
        return f'table({node.name},{node.index})'
    if isinstance(node, Binary):
        return f'{node.op}({policy_expression(node.left)},{policy_expression(node.right)})'
    return str(node.value)


def alternate(node: Expr, distribute=True):
    """Distribute over sums/differences in the polynomial subgrammar.
    For words, preserve grouping and commute only commutative operators.
    """
    if not isinstance(node, Binary):
        return node
    a, b = alternate(node.left, False), alternate(node.right, False)
    if distribute and node.op == 'mul' and isinstance(a, Binary) and a.op in ('add', 'sub'):
        return Binary(a.op, Binary('mul', b, a.left), Binary('mul', a.right, b))
    if node.op == 'sub':
        return Binary(node.op, a, b)
    return Binary(node.op, b, a)


def budget(terms, lane):
    # Precommitted bounds for both implementations, before any compilation.
    return dict(maxBytes=1 if lane == 'byte-budget' else min(256, 12 * (terms + 1)),
                maxInstructions=min(64, 4 * (terms + 1)),
                maxBranches=0, maxRodataBytes=0, branchless=True,
                maxLiterals=0 if lane == 'zero-literals' else min(16, 2 + terms // 2))


@dataclass(frozen=True)
class Project:
    lane: str
    name: str
    ranges: tuple[tuple[int, int], ...]
    constants: tuple[Datum, ...]
    functions: tuple[tuple[str, Expr], ...]
    revision: int = 1

    def points(self):
        return product(*(range(low, high + 1) for low, high in self.ranges))

    def values(self, point):
        calls = {}
        for name, tree in self.functions:
            calls[name] = evaluate(tree, point, calls)
        return calls

    def policy(self):
        children, rows = {}, []
        for name, tree in self.functions:
            result, terms = formula(tree, children)
            rows.append(dict(name=name, ranges=[list(b) for b in self.ranges],
                             calls=list(children)[-1:], result=policy_expression(tree), budget=budget(terms, self.lane),
                             proof='exhaustive', nmh='data'))
            children[name] = result, terms
        data = [dict(name=d.name, kind='scalar' if d.index is None else 'table',
                     values=list(d.values)) for d in self.constants]
        intent = dict(schema='gyeol.project', version=2, revision=self.revision,
                      profile='closed-i64-v2', project=self.name,
                      targets=['linux-x64', 'windows-x64'], constants=data, functions=rows,
                      nmh=dict(mode='data', suite='grammar-v1', holdoutFamilies=2))
        return (json.dumps(intent, sort_keys=True, indent=2) + '\n').encode('ascii')

    def source(self, style='direct'):
        controls = self.controls()
        if style not in ('direct', 'alternate') and style not in controls:
            raise ValueError(style)
        lines = [d.declaration() for d in self.constants]
        axes = ' '.join(f'range{i}:{lo} {hi}' for i, (lo, hi) in enumerate(self.ranges))
        variant = style == 'alternate'
        stem = ('arg' if variant else 'v') + self.name[-6:]
        params = [f'{stem}_{i}' for i in range(len(self.ranges))]
        signature = ','.join(p + ':i64' for p in params)
        specs = json.loads(self.policy())['functions']
        equations = {}
        for (name, tree), spec in zip(self.functions, specs, strict=True):
            equations[name] = formula(tree, equations)
            b = spec['budget']
            if style == 'contract' and name == 'main':
                b['maxBytes'] -= 1
            nmh = '' if style == 'omit-nmh' and name == 'main' else 'nmh:data '
            lines.extend([
                '@spec { ' + axes + ' proof:exhaustive ' + nmh + 'result:' + equations[name][0] + ' }',
                '@machine_contract { target:x86_64 max_bytes:%d max_instructions:%d '
                'max_branches:0 max_literals:%d max_rodata_bytes:0 branchless:true }' %
                (b['maxBytes'], b['maxInstructions'], b['maxLiterals']),
                f'fn {name}({signature})->i64 {{',
            ])

            def emit(node):
                if isinstance(node, int):
                    return params[node]
                if isinstance(node, str):
                    call = node + '(' + ','.join(params) + ')'
                    if style == 'masked-call' and node == self.functions[0][0]:
                        return f'(({call} * 0) + {emit(dict(self.functions)[node])})'
                    return call
                if isinstance(node, Literal):
                    return str(node.value)
                if isinstance(node, Datum):
                    ref = node.reference()
                    if style == 'swap-roles':
                        return self.constants[1-self.constants.index(node)].reference()
                    if style == 'wrong-cell' and node.index is not None:
                        return f'{node.name}[{1-node.index}]'
                    if node == self.constants[0]:
                        if style == 'unbound':
                            return str(node.value)
                        if style == 'wrong-slope':
                            return f'(({ref} + {ref}) - {node.value})'
                    return ref
                expr = f'({emit(node.left)} {SYMBOL[node.op]} {emit(node.right)})'
                if not variant:
                    return expr
                local = 'step' + str(len(lines))
                lines.append(f'    let {local}:i64 = {expr};')
                return local

            answer = emit(alternate(tree) if variant else tree)
            if name == 'main':
                if style == 'wrong':
                    answer = f'({answer} + 1)'
                if style == 'dead-term':
                    lines.append(f'    let inactive = {params[0]} * 0;')
                    answer = f'({answer} + inactive)'
            lines.extend([f'    return {answer};', '}'])
        return ('\n'.join(lines) + '\n').encode('ascii')

    def controls(self):
        tests = {'wrong': 'spec_mismatch', 'contract': 'budget_mismatch', 'omit-nmh': 'nmh_required'}
        if self.constants:
            tests.update({'unbound': 'inactive_constant', 'wrong-slope': 'dependency_mismatch'})
        if len(self.functions) > 1:
            tests['masked-call'] = 'inactive_call'
        if self.lane == 'equal-roles':
            tests.update({'swap-roles': 'dependency_mismatch', 'wrong-cell': 'dependency_mismatch'})
        if self.lane == 'dead-term':
            tests['dead-term'] = 'dead_evidence'
        return tests


def generate(seed: bytes, index: int, lane='grammar'):
    """One independent trial. A four-case cycle spans arities, words and calls."""
    if len(seed) != 32 or type(index) is not int or index < 0 or lane not in LANES:
        raise ValueError('invalid trial identity')
    key = sha256(b'gyeol.nmh.grammar/2\0' + seed + str(index).encode('ascii')).digest()
    rng = Random(key)
    # The slot balances coverage only. All operands, names, tree shapes,
    # ranges and data are drawn independently of the compiler and examples.
    arity = 1 + index % 4
    if lane == 'zero-literals':
        arity = max(2, arity)
    # Every nondegenerate consecutive interval contains both low bits.
    # A read-once tree of these operators therefore has a witness for each
    # argument, even for negative-only domains. Keep the largest product
    # inside signed i64, including the distributed form.
    lows = [rng.randint(-64, 61) for _ in range(arity)]
    axes = tuple((lo, lo + rng.randint(1, 3)) for lo in lows)
    labels = list(range(arity))
    rng.shuffle(labels)
    word = (index + index // 4) % 2 == 1 or lane == 'folded-data'
    nested = (index // 2 + index // 8) % 2 == 1 and lane not in ('zero-literals', 'folded-data')
    prefix = key[:6].hex()

    def grow(slots, top=True):
        if len(slots) == 1:
            return slots[0]
        cut = rng.randrange(1, len(slots))
        choices = WORDS if word else ('add', 'sub')
        if not top:
            choices = WORDS + RING if word else RING
        return Binary(rng.choice(choices), grow(slots[:cut], False), grow(slots[cut:], False))

    core = grow(labels)
    if arity == 1:
        op = 'bxor' if word else rng.choice(('add', 'sub'))
        core = Binary(op, core, Literal(rng.randrange(2, 10)))
    primary = Project(lane, 'trial' + prefix, axes, (), (('main', core),))
    if lane == 'zero-literals':
        return (primary,)

    # Draw distinct operands in the ordinary lanes. The equal-roles
    # lane binds a scalar and a specific table cell independently.
    pool = rng.sample(range(10, 1024), 16)

    def datum(label, table):
        if table:
            cells = tuple(pool.pop() for _ in range(rng.randint(2, 5)))
            return Datum(label + prefix, cells, rng.randrange(len(cells)))
        return Datum(label + prefix, (pool.pop(),), None)

    if lane == 'equal-roles':
        fixed = Datum('A' + prefix, (pool.pop(),), None)
        charge = Datum('B' + prefix, (fixed.value, fixed.value), rng.randrange(2))
        def rate(datum, revision):
            expression = Binary('add', Binary('mul', core, datum), charge)
            return replace(primary, constants=(datum, charge), functions=(('main', expression),), revision=revision)
        return rate(fixed, 1), rate(replace(fixed, values=(pool.pop(),)), 2)

    first = datum('A', rng.choice((False, True)))
    second = datum('B', first.index is None)
    # Each additional node has one earlier child. Keep that context in the
    # approved formula so the v1 verifier can prove the exact direct edge.
    depth = rng.randint(1, 2) if nested else 0
    extras = (second, datum('C', rng.choice((False, True))))[:depth]
    tails = [rng.choice(('add', 'sub')) for _ in extras]
    outer = rng.choice(('bxor', 'add', 'sub')) if word else 'mul'
    folded_op = rng.choice(('add', 'sub'))

    def build(d, revision):
        expr = Binary(outer, core, d)
        data = (d,)
        functions = (('main', expr),)
        if lane == 'folded-data':
            data = (d, second)
            functions = (('main', Binary(folded_op, core, Binary('mul', d, second))),)
        elif nested:
            data = (d, *extras)
            chain = []
            for k, (tail, quantity) in enumerate(zip(tails, extras, strict=True)):
                name = f'compute{k}_{prefix}'
                chain.append((name, expr))
                expr = Binary(tail, name, quantity)
            functions = (*chain, ('main', expr))
        return replace(primary, constants=data, functions=functions, revision=revision)

    if lane == 'byte-budget':
        return (build(first, 1),)
    changed = list(first.values)
    changed[0 if first.index is None else first.index] = pool.pop()
    return build(first, 1), build(replace(first, values=tuple(changed)), 2)
