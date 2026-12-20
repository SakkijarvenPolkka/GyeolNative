import { fail } from './diagnostic.mjs';
import { parse } from './syntax.mjs';

function requireType(actual, expected, span, role) {
  if (actual !== expected) {
    fail('E305', role + ' expects ' + expected + ', got ' + actual + '.', span,
      expected === 'bool' ? 'Use an explicit comparison such as x != 0.' : 'There are no implicit conversions.');
  }
}

class FunctionCheck {
  constructor(fn, functions) {
    this.fn = fn;
    this.functions = functions;
    this.scopes = [new Map()];
    this.locals = [];
  }
  lookup(name) {
    for (let i = this.scopes.length - 1; i >= 0; i--) {
      const symbol = this.scopes[i].get(name);
      if (symbol) return symbol;
    }
    return null;
  }
  declare(node) {
    const previous = this.lookup(node.name);
    if (previous) {
      fail('E302', 'Duplicate binding "' + node.name + '".', node.nameSpan,
        'The active binding starts on line ' + previous.nameSpan.start.line + '. Choose a different name.');
    }
    if (this.locals.length >= 128) fail('E403', 'At most 128 bindings per function.', node.nameSpan);
    node.slot = this.locals.length;
    this.locals.push(node);
    this.scopes.at(-1).set(node.name, node);
  }
  resolve(name, span) {
    const node = this.lookup(name);
    if (!node) fail('E303', 'Unknown binding "' + name + '".', span,
      'Declare the name in this block or an enclosing block before use.');
    return node;
  }
  expression(e, depth = 0) {
    if (depth > 128) fail('E402', 'Expression tree exceeds 128 levels.', e.span);
    const visit = part => this.expression(part, depth + 1);
    switch (e.kind) {
      case 'int': return e.type = 'i64';
      case 'bool': return e.type = 'bool';
      case 'group': return e.type = visit(e.value);
      case 'ref': {
        const local = this.resolve(e.name, e.span);
        e.slot = local.slot;
        return e.type = local.type;
      }
      case 'unary': {
        const type = e.op === '!' ? 'bool' : 'i64';
        requireType(visit(e.value), type, e.value.span, 'Operand of ' + e.op);
        return e.type = type;
      }
      case 'binary': {
        const logic = ['&&', '||'].includes(e.op);
        const equality = ['==', '!='].includes(e.op);
        const arithmetic = ['+', '-', '*', '/', '%'].includes(e.op);
        const left = visit(e.left);
        const expected = equality ? left : logic ? 'bool' : 'i64';
        requireType(left, expected, e.left.span, 'Left operand of ' + e.op);
        requireType(visit(e.right), expected, e.right.span, 'Right operand of ' + e.op);
        return e.type = arithmetic ? 'i64' : 'bool';
      }
      case 'call': {
        const target = this.functions.get(e.name);
        if (!target) fail('E306', 'Unknown function "' + e.name + '".', e.nameSpan);
        if (e.args.length !== target.params.length) {
          fail('E307', e.name + ' expects ' + target.params.length + ' argument(s), got ' +
               e.args.length + '.', e.span);
        }
        e.args.forEach((arg, i) => requireType(visit(arg), target.params[i].type, arg.span,
          'Argument ' + (i + 1) + ' to ' + e.name));
        return e.type = target.result;
      }
      default: throw new Error('Unknown expression kind: ' + e.kind);
    }
  }
  block(block) {
    this.scopes.push(new Map());
    let returned = false;
    for (const stmt of block.items) {
      if (returned) fail('E310', 'Unreachable statement after return.', stmt.span);
      switch (stmt.kind) {
        case 'var': case 'let':
          requireType(this.expression(stmt.value), stmt.type, stmt.value.span, 'Initializer for ' + stmt.name);
          this.declare(stmt);
          break;
        case 'assign': {
          const binding = this.resolve(stmt.name, stmt.nameSpan);
          if (binding.kind !== 'var') {
            fail('E304', 'Cannot assign to immutable "' + stmt.name + '".', stmt.nameSpan,
              'Use var for mutable locals. Parameters are read-only.');
          }
          stmt.slot = binding.slot;
          requireType(this.expression(stmt.value), binding.type, stmt.value.span, 'Assignment to ' + stmt.name);
          break;
        }
        case 'if': case 'while': {
          requireType(this.expression(stmt.test), 'bool', stmt.test.span, stmt.kind + ' condition');
          const thenReturns = this.block(stmt.body);
          const elseReturns = stmt.other ? this.block(stmt.other) : false;
          returned = thenReturns && elseReturns;
          break;
        }
        case 'return':
          requireType(this.expression(stmt.value), this.fn.result, stmt.value.span, 'Return from ' + this.fn.name);
          returned = true;
          break;
        default: throw new Error('Unknown statement kind: ' + stmt.kind);
      }
    }
    this.scopes.pop();
    return returned;
  }
  run() {
    this.fn.params.forEach(p => this.declare(p));
    if (!this.block(this.fn.body)) {
      fail('E309', 'Function "' + this.fn.name + '" may end without returning a value.', this.fn.nameSpan,
        'Return a value on every path. A loop may run zero times.');
    }
    this.fn.localCount = this.locals.length;
  }
}

export function check(source) {
  const tree = parse(source);
  const functions = new Map();
  for (const fn of tree.functions) {
    if (functions.has(fn.name)) fail('E301', 'Duplicate function "' + fn.name + '".', fn.nameSpan);
    if (fn.params.length > 4) fail('E404', 'Functions accept up to four parameters.', fn.params[4].span);
    functions.set(fn.name, fn);
  }
  const main = functions.get('main');
  if (!main) fail('E308', 'Missing entry function main.', {start: tree.span.end, end: tree.span.end},
    'Add fn main() -> i64 { return 0; }');
  if (main.result !== 'i64' || main.params.some(p => p.type !== 'i64')) {
    fail('E308', 'main must accept only i64 parameters and return i64.', main.nameSpan);
  }
  for (const fn of tree.functions) new FunctionCheck(fn, functions).run();
  return tree;
}
