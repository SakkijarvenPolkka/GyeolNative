"""Input model for the independent incremental differential test.

The generator has no compiler, filesystem mutation or cache code. One move
edits one logical feature, including its consumers. All randomness is local.
"""
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from random import Random
import re

SEED = 39012026
MOVES = ('body', 'signature', 'const', 'layout', 'inline', 'spec',
         'add-function', 'delete-function', 'rename-function', 'order-function',
         'add-file', 'delete-file', 'rename-file', 'order-file', 'recursion')
SUITES = ('small', 'medium', 'compiler')


@dataclass
class Input:
    edit: str
    files: dict
    argument: int = 0
    output: tuple = ()
    error: str = ''
    witness: tuple = ()


def digest(data):
    return sha256(data).hexdigest()


def replace_one(data, old, new):
    if data.count(old) != 1:
        raise ValueError(f'Expected one source anchor {old[:64]!r}')
    return data.replace(old, new)


def other(rng, old, low, high):
    value = rng.randint(low, high)
    while value == old:
        value = rng.randint(low, high)
    return value


def swap(rng, seq):
    a, b = rng.sample(range(len(seq)), 2)
    seq[a], seq[b] = seq[b], seq[a]


def schedule(rng, kinds):
    """Shuffle in blocks. Keep add, use and removal in causal order."""
    while True:
        items = list(kinds)
        rng.shuffle(items)
        for family in ('file', 'function'):
            order = [name+'-'+family for name in ('add', 'rename', 'order', 'delete')]
            slots = sorted(items.index(name) for name in order)
            if rng.getrandbits(1):
                order[1], order[2] = order[2], order[1]
            for pos, move in zip(slots, order):
                items[pos] = move
        yield from items


def contract(limit, bias, wrong=''):
    expectation = bias + int(wrong == 'contract')
    actual = bias + int(wrong == 'machine')
    return (f'@spec {{range0:0 {limit} result:add(x0,{expectation})}}\n'
            '@machine_contract {target:x86_64 max_bytes:48 max_stack:0 max_branches:0}\n'
            f'fn g12_cert(x:i64)->i64{{return x+{actual};}}\n')


class Program:
    kinds = MOVES + ('effects', 'depth', 'machine')

    def __init__(self, rng, medium):
        self.rng = rng
        self.rates = [7, 11]
        self.amount = 3
        self.offsets = [0, 8, 16]
        self.gain = 9
        self.limit = 31
        self.bias = 5
        self.trace = False
        self.chain = 2
        self.factor = 19
        self.cycle = 0
        self.extra = None
        self.title = 'g12_rate'
        self.order = ['rate', 'sum', 'cycle', 'path', 'trace', 'charge']
        self.buckets = [[(rng.randint(1, 50), rng.randint(2, 999)) for _ in range(24)]
                        for _ in range(8 if medium else 0)]
        self.units = {'root': 'ledger.gy'}
        self.units.update((f'band{i}', f'band{i}.gy') for i in range(len(self.buckets)))
        self.paths = list(self.units)
        self.side = 0

    def edit(self, move, index):
        r = self.rng
        if move == 'body':
            if self.buckets and r.randrange(4):
                group = r.choice(self.buckets)
                at = r.randrange(len(group))
                pivot, old = group[at]
                group[at] = (pivot, other(r, old, 2, 999))
            else:
                self.factor = other(r, self.factor, 10, 999)
        elif move == 'signature':
            self.rates = r.sample(range(3, 48), other(r, len(self.rates), 0, 3))
        elif move == 'const':
            self.amount = other(r, self.amount, 1, 31)
        elif move == 'layout':
            swap(r, self.offsets)
        elif move == 'inline':
            self.gain = other(r, self.gain, 2, 93)
        elif move == 'spec':
            self.limit = other(r, self.limit, 16, 255)
        elif move == 'machine':
            self.bias = other(r, self.bias, 1, 96)
        elif move == 'effects':
            self.trace = not self.trace
        elif move == 'depth':
            self.chain = other(r, self.chain, 1, 6)
        elif move == 'recursion':
            self.cycle = other(r, self.cycle, 0, 2)
        elif move == 'add-function':
            self.extra = r.randint(2, 501)
        elif move == 'delete-function':
            self.extra = None
        elif move == 'rename-function':
            self.title = f'g12_tariff_{index}_{r.randrange(1024)}'
        elif move == 'order-function':
            swap(r, self.order)
        elif move == 'add-file':
            self.side = r.randint(1, 300)
            self.paths.append('side')
            self.units['side'] = f'part{index}.gy'
        elif move == 'delete-file':
            self.paths.remove('side')
            del self.units['side']
            self.side = 0
        elif move == 'rename-file':
            self.units[r.choice(self.paths)] = f'moved{index}_{r.randrange(1024)}.gy'
        elif move == 'order-file':
            swap(r, self.paths)
        else:
            raise ValueError(move)

    def render(self, move, index, wrong=''):
        x = 1 + (5*index+2) % 9
        units = {}
        imports = ''.join(f'import {key};\n' for key in sorted(self.units) if key != 'root')
        a, b, c = self.offsets
        if wrong=='layout':
            b = a
        prefix = (imports + '// 결 🌱\n' + f'const PRICE_UNIT = {self.amount};\n'
                  f'struct Ledger {{ a:i64 @offset({a}), b:i64 @offset({b}), c:i64 @offset({c}) }}\n'
                  + contract(self.limit, self.bias, wrong)
                  + f'fn g12_scale(x:i64)->i64{{return x*{self.gain}+7;}}\n'
                  + 'fn g12_client(x:i64)->i64{return g12_scale(x)+4;}\n')
        params = ''.join(f',p{i}:i64' for i in range(len(self.rates)))
        total = ''.join(f'+p{i}*{i+2}' for i in range(len(self.rates)))
        args = ''.join(f',{v}' for v in self.rates)
        if wrong=='arity':
            args = '' if self.rates else ',17'
        trace = 'print(x);' if self.trace else ''
        descent = ('n+1', '1+g12_down(n-1)', '1+g12_peer(n-1)')[self.cycle]
        definitions = {
            'rate': f'fn {self.title}(x:i64{params})->i64{{return x{total};}}\n',
            'sum': 'fn g12_bill(v:Ledger)->i64{return 3*v.a+5*v.b+v.c;}\n',
            'cycle': ('fn g12_peer(n:i64)->i64{if n<1{return 1;}return 1+g12_down(n-1);}\n'
                      f'fn g12_down(n:i64)->i64{{if n<1{{return 1;}}return {descent};}}\n'),
            'path': ''.join(f'fn g12_level{i}(x:i64)->i64{{return g12_level{i-1}(x)+1;}}\n'
                            for i in range(1, self.chain+1)),
            'trace': f'fn g12_note(x:i64)->i64{{{trace}return x;}}\n',
            'charge': (f'fn g12_charge(x:i64)->i64{{if x<5{{return x+{self.factor};}}'
                       f'return x-{self.factor};}}\n')
        }
        base = prefix + 'fn g12_level0(x:i64)->i64{return x;}\n'
        if wrong=='missing':
            definitions['charge'] = ''
        base += ''.join(definitions[key] for key in self.order)
        base += 'fn g12_stable(x:i64)->i64{return x*11+13;}\n'
        expressions = [f'{self.title}(x{args})', 'g12_bill(Ledger(x+PRICE_UNIT,3,9))',
                       'g12_client(x)', 'g12_cert(x)', 'g12_down(x)', f'g12_level{self.chain}(x)',
                       'g12_charge(x)', 'g12_note(x)', 'g12_stable(x)']
        expected = (x + sum((i+2)*v for i,v in enumerate(self.rates)) +
                    3*(x+self.amount)+24 + x*self.gain+11 + x+self.bias +
                    x+1 + x+self.chain + x+(self.factor if x<5 else -self.factor) +
                    x + x*11+13)
        if self.extra is not None:
            base += f'fn g12_more(x:i64)->i64{{return x*{self.extra};}}\n'
            expressions.append('g12_more(x)')
            expected += x*self.extra
        if self.side:
            units['side'] = f'module side;\nfn value(x:i64)->i64{{return x+{self.side};}}\n'
            expressions.append('side.value(x)')
            expected += x+self.side
        for group, bucket in enumerate(self.buckets):
            name = f'band{group}'
            body = f'module {name};\n'
            steps = []
            for j, (pivot, weight) in enumerate(bucket):
                body += (f'fn item{j}(v:i64)->i64{{\n if v<{pivot}{{return v+{weight};}}\n'
                         f' return 2*v-{weight};\n}}\n')
                steps.append(f' s=s+item{j}(v);\n')
                v = x+self.amount
                expected += v+weight if v<pivot else 2*v-weight
            units[name] = body+'fn collect(v:i64)->i64{\n var s=0;\n'+''.join(steps)+' return s;\n}\n'
            expressions.append(f'{name}.collect(x+PRICE_UNIT)')
        body = ''.join(f' acc=acc+{e};\n' for e in expressions)
        units['root'] = base+'fn main(x:i64)->i64{\n var acc=0;\n'+body+' return acc;\n}\n'
        files = {self.units[key]:units[key].encode() for key in self.paths}
        out = (x,expected) if self.trace else (expected,)
        error = {'contract':'S324','machine':'S324','arity':'S307','missing':'S306','layout':'S330','':''}[wrong]
        counterexample = (0,self.bias+int(wrong=='contract'),self.bias+int(wrong=='machine'))
        return Input(move,files,x,out,error,counterexample if error=='S324' else ())


def compiler_files(native):
    """Only copy declared project inputs into the fresh test directory."""
    root = Path(native).resolve(strict=True)
    manifests = ('platform/sources.txt','platform/inputs.txt','seed/sources.txt')
    names = set(manifests) | {'host/history.gya'}
    for name in manifests:
        names.update((root/name).read_text(encoding='ascii').splitlines())
    inputs = {}
    for name in sorted(names):
        if not re.fullmatch(r'(?:src|host|platform|seed)/[a-zA-Z0-9_-]+\.(?:txt|gya?)',name):
            raise ValueError(f'unexpected manifest entry {name!r}')
        path = (root/name).resolve(strict=True)
        if not path.is_relative_to(root):
            raise ValueError(name)
        inputs[name] = path.read_bytes()
    return inputs


class Compiler:
    """Render edits over a private copy of the actual compiler, never its issuer."""
    kinds = MOVES
    DIGIT = b'fn digit(c: i64) -> bool {\n    return c >= 48 && c <= 57;\n}\n'
    WORD = (b'fn word_byte(c: i64) -> bool {\n'
            b'    return (c >= 65 && c <= 90) || (c >= 97 && c <= 122) || digit(c) || c == 95;\n}\n')
    SIG = 'fn inline_capacity()->i64 { return (W_IR_INLINE-INLINE_HEADER)/INLINE_WIDTH; }'
    STRUCT = b'struct SourceLocation { line:i64, column:i64 }'

    def __init__(self, rng, native):
        self.rng = rng
        self.original = compiler_files(native)
        self.manifest = self.original['platform/sources.txt'].decode('ascii').splitlines()
        self.stem = 'src/inline.gy'
        self.optional = None
        self.threshold = 52
        self.form = 0
        self.arguments = 0
        self.offset = 0
        self.policy = True
        self.limit = 24
        self.bias = 6
        self.reverse = self.recursive = self.helper = False
        self.name = 'inline_capacity'
        self.callers = [key for key in self.manifest if b'inline_capacity(' in self.original[key]]
        assert 'src/inline.gy' in self.callers and len(self.callers)>1

    def edit(self, move, index):
        r = self.rng
        if move == 'body':
            self.form = other(r,self.form,0,3)
        elif move == 'signature':
            self.arguments = other(r,self.arguments,0,2)
        elif move == 'const':
            self.threshold = other(r,self.threshold,48,58)
        elif move == 'layout':
            self.offset = 8-self.offset
        elif move == 'inline':
            self.policy = not self.policy
        elif move == 'spec':
            self.limit = other(r,self.limit,16,255)
        elif move == 'add-function':
            self.helper = True
        elif move == 'delete-function':
            self.helper = False
        elif move == 'rename-function':
            self.name = f'g12_capacity_{index}_{r.randrange(4096)}'
        elif move == 'order-function':
            self.reverse = not self.reverse
        elif move == 'add-file':
            self.optional = f'src/g12_lower_{index}_{r.randrange(4096)}.gy'
        elif move == 'delete-file':
            self.optional = None
        elif move == 'rename-file':
            self.stem = f'src/g12_inline_{index}_{r.randrange(4096)}.gy'
        elif move == 'order-file':
            # Keep the prescribed platform prefix and shuffle real compiler units.
            pool = ('inline','allocator','diagnostics','floating','origins','spelling','utilities')
            first,second = r.sample(pool,2)
            a,b = [self.manifest.index('src/'+name+'.gy') for name in (first,second)]
            self.manifest[a],self.manifest[b] = self.manifest[b],self.manifest[a]
        elif move == 'recursion':
            self.recursive = not self.recursive
        else:
            raise ValueError(move)

    def render(self, move, index, wrong=''):
        files = self.original.copy()
        listing = [self.stem if k=='src/inline.gy' else k for k in self.manifest]
        lower,upper = 'c>=48','c<=57'
        if self.optional:
            listing.append(self.optional)
            files[self.optional] = b'fn g12_lower(c:i64)->bool{return c>=48;}\n'
            lower = 'g12_lower(c)'
        files['platform/sources.txt'] = ('\n'.join(listing)+'\n').encode()
        prefix = f'const G12_SEAM = {self.threshold};\n'
        if self.helper:
            prefix += 'fn g12_upper(c:i64)->bool{return c<=57;}\n'
            upper = 'g12_upper(c)'
        # All versions classify exactly the decimal characters. Recursion is
        # bounded by the span of this range and never runs on invalid input.
        branches = (f'if c<G12_SEAM{{return {lower};}}return {upper};',
                    f'if c>=G12_SEAM{{return {upper};}}return {lower};',
                    f'return (c<G12_SEAM && {lower}) || (c>=G12_SEAM && {upper});',
                    f'if c==G12_SEAM{{return {upper};}}if c>G12_SEAM{{return {upper};}}return {lower};')
        recursive = 'if c>48 && c<=57{return digit(c-1);}' if self.recursive else ''
        fn = ('fn digit(c:i64)->bool{'+recursive+branches[self.form]+'}\n').encode()
        ordered = self.WORD+fn if self.reverse else fn+self.WORD
        text = replace_one(files['src/source.gy'],self.DIGIT+self.WORD,prefix.encode()+ordered)
        layout = (f'struct SourceLocation {{ line:i64 @offset({self.offset}), '
                  f'column:i64 @offset({8-self.offset}) }}').encode()
        files['src/source.gy'] = replace_one(text,self.STRUCT,layout)
        params = ('','header:i64','header:i64,width:i64')[self.arguments]
        args = ('','INLINE_HEADER','INLINE_HEADER,INLINE_WIDTH')[self.arguments]
        header = 'header' if self.arguments else 'INLINE_HEADER'
        width = 'width' if self.arguments==2 else 'INLINE_WIDTH'
        sig = f'fn {self.name}({params})->i64{{return (W_IR_INLINE-{header})/{width};}}'
        for key in self.callers:
            text = files[key].decode()
            if key=='src/inline.gy':
                text = replace_one(text,self.SIG,'__g12_capacity_definition__')
                policy = 'fn inline_policy()->bool { return true; }'
                if not self.policy:
                    text = replace_one(text,policy,policy.replace('true','false'))
            text = text.replace('inline_capacity()',f'{self.name}({args})')
            if key=='src/inline.gy':
                text = replace_one(text,'__g12_capacity_definition__',sig)
            files[key] = text.encode()
        files['src/inline.gy'] += ('\n'+contract(self.limit,self.bias,wrong)).encode()
        if self.stem!='src/inline.gy':
            files[self.stem] = files.pop('src/inline.gy')
        return Input(move,files,error='S324' if wrong else '',
                     witness=(0,self.bias+int(wrong=='contract'),self.bias+int(wrong=='machine')) if wrong else ())


def edits(suite, seed, count, native):
    """Yield the initial state and count successful edits, plus separate controls."""
    rng = Random((seed<<8) + SUITES.index(suite))
    model = Compiler(rng,native) if suite=='compiler' else Program(rng,suite=='medium')
    if suite=='compiler':
        yield Input('original',model.original.copy())
    yield model.render('initial',0)
    yield model.render('warm',0)
    negatives = ('contract','machine')
    if suite!='compiler':
        negatives += ('arity','layout','missing')
    for wrong in negatives:
        yield model.render('reject-'+wrong,0,wrong)
        yield model.render('recover',0)
    order = schedule(rng,model.kinds)
    for index in range(1,count+1):
        move = next(order)
        model.edit(move,index)
        yield model.render(move,index)
        if index%64==0 or index==count:
            yield model.render('warm',index)
            wrong = ('machine','contract')[(index//64)%2]
            yield model.render('reject-'+wrong,index,wrong)
            yield model.render('recover',index)
