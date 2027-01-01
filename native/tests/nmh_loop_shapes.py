"""No More Hardcoding. Derive observation obligations for a small fixture grammar.

This independent test model reads the straight-line assignments *before* compilation.
It cannot classify arbitrary user programs. Unknown syntax is a test construction
error. Only range guards at run time decide which groups actually execute.
"""
import ast
from collections import Counter
from dataclasses import dataclass
from random import Random


# Two scratch address registers plus R11 when it does not carry a stride.
# This is the common x86-64 leaf policy on the two hosted targets.
ADDRESS_REGISTERS = ('rcx', 'rdx', 'r11')
CONSTRUCTORS = {'to_f32', 'f32_from_bits'}
OBSERVATIONS = {'print', 'f32_bits'}


def labels(cases, seed):
    """An opaque symbol never supplies the reason for a packing decision."""
    if not cases or len(cases) != len(set(cases)):
        raise ValueError('missing or duplicate fixture')
    if seed is None:
        return {k: k for k in cases}
    order = list(range(len(cases)))
    Random(seed).shuffle(order)
    return {k: f'region_{i}' for k, i in zip(cases, order)}


def linear(node, counter='i', symbols=('s',)):
    """Integer affine form over the loop counter and immutable symbols.

    Components are counter, all preheader bindings, and the constant.
    Reject unknown or nonlinear indices. Dynamic equalities of unrelated
    symbols cannot establish that their two addresses share a cursor.
    """
    coordinates = (counter, *symbols)
    if len(coordinates) != len(set(coordinates)):
        raise ValueError('ambiguous coordinates')
    if isinstance(node, ast.Name) and node.id in coordinates:
        return tuple(int(n == node.id) for n in coordinates)+(0,)
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return (0,)*len(coordinates)+(node.value,)
    if isinstance(node, ast.BinOp):
        a, b = linear(node.left, counter, symbols), linear(node.right, counter, symbols)
        if isinstance(node.op, ast.Add):
            return tuple(x+y for x, y in zip(a, b))
        if isinstance(node.op, ast.Sub):
            return tuple(x-y for x, y in zip(a, b))
        if isinstance(node.op, ast.Mult):
            if not any(a[:-1]):
                return tuple(a[-1]*x for x in b)
            if not any(b[:-1]):
                return tuple(b[-1]*x for x in a)
    raise ValueError(('unclassified index', ast.dump(node)))


@dataclass(frozen=True)
class Requirements:
    addresses: frozenset
    operations: tuple
    fallback: str
    keep_narrow: bool

    @property
    def shifted(self):
        return any(any(coeff[1:-1]) for _, coeff in self.addresses)


def classify(body, *, widths, straight=True, mutable=(), available=ADDRESS_REGISTERS,
             counter='i', symbols=('s',)):
    if not available or not body.strip():
        raise ValueError('missing body or address registers')
    addresses, outputs, changes, variables = set(), [], set(mutable), set()
    ops = Counter()

    def address(node):
        if not isinstance(node, ast.Subscript) or not isinstance(node.value, ast.Name):
            raise ValueError(('expected vector access', ast.dump(node)))
        base = node.value.id
        if base not in widths or widths[base] not in (32, 64):
            raise ValueError(('unknown vector', base))
        addresses.add((base, linear(node.slice, counter, symbols)))

    def visit(node):
        if isinstance(node, ast.Subscript):
            address(node)
        elif isinstance(node, ast.Name):
            variables.add(node.id)
        elif isinstance(node, ast.Constant) and type(node.value) in (float, int):
            pass
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            visit(node.operand)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mult, ast.Div)):
            ops[type(node.op).__name__] += 1
            visit(node.left)
            visit(node.right)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            op = node.func.id
            if op not in CONSTRUCTORS | OBSERVATIONS or len(node.args) != 1 or node.keywords:
                raise ValueError(('unknown effect', op))
            ops[op] += 1
            visit(node.args[0])
        else:
            raise ValueError(('unclassified expression', ast.dump(node)))

    lets = set()
    for text in (s.strip() for s in body.split(';') if s.strip()):
        binding = text.startswith('let ')
        stmt, = ast.parse(text[4:] if binding else text).body
        if isinstance(stmt, ast.Assign):
            visit(stmt.value)
            target, = stmt.targets
            if isinstance(target, ast.Name):
                if binding and target.id not in lets and target.id not in variables:
                    lets.add(target.id)
                else:
                    changes.add(target.id)
            else:
                address(target)
                outputs.append(target)
        elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
            visit(stmt.value)
        else:
            raise ValueError(('unclassified effect', text))

    if not outputs:
        raise ValueError('no observable store')
    mixed = len({widths[base] for base, _ in addresses}) > 1
    reasons = []
    if not straight:
        reasons.append('conditional execution')
    if ops['print'] or len(outputs) != 1:
        reasons.append('observable effects')
    if mixed:
        reasons.append('mixed element widths')
    if any(coeff[0] != 1 for _, coeff in addresses):
        reasons.append('non-unit stride')
    if len(addresses) > len(available):
        reasons.append('address register pressure')
    if (changes | {counter}) & variables:
        reasons.append('loop-varying operand')
    if ops['Div']:
        reasons.append('possible arithmetic trap')
    return Requirements(frozenset(addresses), tuple(sorted(ops.elements())), ', '.join(reasons),
                        bool(ops['to_f32'] and (mixed or not straight)))


def obligations():
    """Check equivalence laws and boundary rejection without executing fixture text."""
    widths = {'u': 32, 'v': 32, 'z': 32}
    a = classify('z[i]=u[i]*v[1+i]+v[i+1];', widths=widths)
    b = classify('let local=v[i+1]; z[1*i]=u[i-0]*local+local;', widths=widths)
    assert a == b and not a.fallback and a.operations == ('Add', 'Mult')
    assert classify('z[i]=u[i]*v[1+i]+v[i];', widths=widths).fallback
    assert classify('z[i]=u[i]*v[1+i]+v[i];', widths=widths, available=(*ADDRESS_REGISTERS, 'extra')).fallback == ''
    assert classify('z[i]=to_f32(i);', widths=widths).fallback
    assert classify('z[i]=f32_from_bits(scale);', widths=widths).fallback == ''
    for malformed in ('z[u[i]]=v[i];', 'z[i]=unknown(u[i]);', 'z[i]=u[i*i];', 'let a=u[i];'):
        try:
            classify(malformed, widths=widths)
        except ValueError:
            continue
        raise AssertionError(('accepted unsupported fixture', malformed))
