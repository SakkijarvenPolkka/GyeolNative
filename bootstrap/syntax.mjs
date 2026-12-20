import { fail, range } from './diagnostic.mjs';

const keywords = new Set('fn let var if else while return true false i64 bool'.split(' '));
const pairs = new Set(['->', '==', '!=', '<=', '>=', '&&', '||']);
const precedence = new Map([
  ['||', 1], ['&&', 2], ['==', 3], ['!=', 3],
  ['<', 4], ['<=', 4], ['>', 4], ['>=', 4],
  ['+', 5], ['-', 5], ['*', 6], ['/', 6], ['%', 6],
]);
const maxDepth = 128;

function tokenize(source) {
  const tokens = [];
  let offset = 0, line = 1, base = 0;
  const point = () => ({ offset, line, column: offset - base + 1 });
  while (offset < source.length) {
    const c = source[offset];
    if (c === ' ' || c === '\t') { offset++; continue; }
    if (c === '\n' || c === '\r') {
      offset += c === '\r' && source[offset + 1] === '\n' ? 2 : 1;
      line++;
      base = offset;
      continue;
    }
    const pair = source.slice(offset, offset + 2);
    if (pair === '//') {
      while (offset < source.length && !'\r\n'.includes(source[offset])) offset++;
      continue;
    }
    const start = point();
    let kind;
    if (/[A-Za-z_]/.test(c)) {
      offset++;
      while (offset < source.length && /[A-Za-z_0-9]/.test(source[offset])) offset++;
      const name = source.slice(start.offset, offset);
      if (name.length > 128) fail('E102', 'Identifier exceeds 128 characters.', {start, end: point()});
      kind = keywords.has(name) ? name : 'name';
    } else if (/[0-9]/.test(c)) {
      offset++;
      while (offset < source.length && /[0-9]/.test(source[offset])) offset++;
      if (offset < source.length && /[A-Za-z_]/.test(source[offset])) {
        while (offset < source.length && /[A-Za-z_0-9]/.test(source[offset])) offset++;
        fail('E103', 'Invalid decimal integer.', {start, end: point()}, 'Use digits 0-9 only.');
      }
      kind = 'number';
    } else if (pairs.has(pair)) {
      kind = pair;
      offset += 2;
    } else if ('(){}:;,=+-*/%!<>'.includes(c)) {
      kind = c;
      offset++;
    } else {
      const ch = String.fromCodePoint(source.codePointAt(offset));
      offset += ch.length;
      fail('E101', 'Unexpected character ' + JSON.stringify(ch) + '.', {start, end: point()},
           'Use ASCII identifiers. UTF-8 comments begin with //.');
    }
    const span = {start, end: point()};
    if (tokens.length >= 100000) fail('E401', 'Source exceeds 100000 tokens.', span);
    tokens.push({ kind, text: source.slice(start.offset, offset), span });
  }
  tokens.push({kind: 'eof', text: '', span: {start: point(), end: point()}});
  return tokens;
}

class Parser {
  constructor(source) {
    this.tokens = tokenize(source);
    this.index = 0;
  }
  peek() { return this.tokens[this.index]; }
  is(kind) { return this.peek().kind === kind; }
  take() { return this.tokens[this.index++]; }
  accept(kind) { return this.is(kind) ? this.take() : null; }
  expect(kind) {
    const token = this.peek();
    if (this.is(kind)) return this.take();
    const found = this.is('eof') ? 'end of file' : JSON.stringify(token.text.slice(0, 32));
    const wanted = kind === 'name' ? 'an identifier' : JSON.stringify(kind);
    fail('E201', 'Expected ' + wanted + ', found ' + found + '.', token.span,
      kind === ';' ? 'End declarations, assignments and returns with ;' : null);
  }
  guard(depth) {
    if (depth > maxDepth) fail('E402', 'Nesting exceeds 128 levels.', this.peek().span,
      'Split this expression or block into smaller parts.');
  }
  type() {
    if (this.is('i64') || this.is('bool')) return this.take().text;
    fail('E202', 'Expected type i64 or bool.', this.peek().span);
  }
  list(parseItem) {
    const items = [];
    this.expect('(');
    if (!this.is(')')) {
      do { items.push(parseItem()); } while (this.accept(','));
    }
    this.expect(')');
    return items;
  }
  program() {
    const functions = [];
    while (!this.is('eof')) {
      const first = this.expect('fn');
      const name = this.expect('name');
      const params = this.list(() => {
        const id = this.expect('name');
        this.expect(':');
        const type = this.type();
        return { name: id.text, nameSpan: id.span, type, span: range(id, this.tokens[this.index - 1]) };
      });
      this.expect('->');
      const result = this.type();
      const body = this.block(0);
      functions.push({kind: 'fn', name: name.text, nameSpan: name.span, params, result, body,
                      span: range(first, body)});
    }
    return {kind: 'program', functions, span: range(this.tokens[0], this.peek())};
  }
  block(depth) {
    this.guard(depth);
    const open = this.expect('{');
    const items = [];
    while (!this.is('}') && !this.is('eof')) items.push(this.statement(depth));
    const close = this.expect('}');
    return {kind: 'block', items, span: range(open, close)};
  }
  statement(depth) {
    const first = this.peek();
    const kind = first.kind;
    if (this.accept('if') || this.accept('while')) {
      const test = this.expression();
      const body = this.block(depth + 1);
      const other = kind === 'if' && this.accept('else') ? this.block(depth + 1) : null;
      return {kind, test, body, other, span: range(first, other ?? body)};
    }
    if (this.accept('return')) {
      const value = this.expression();
      return {kind, value, span: range(first, this.expect(';'))};
    }
    if (this.accept('let') || this.accept('var')) {
      const name = this.expect('name');
      this.expect(':');
      const type = this.type();
      this.expect('=');
      const value = this.expression();
      return {kind, name: name.text, nameSpan: name.span, type, value,
              span: range(first, this.expect(';'))};
    }
    if (this.accept('name')) {
      this.expect('=');
      const value = this.expression();
      return {kind: 'assign', name: first.text, nameSpan: first.span, value,
              span: range(first, this.expect(';'))};
    }
    fail('E203', 'Expected a declaration, assignment, if, while or return.', first.span);
  }
  expression(min = 1, depth = 0) {
    this.guard(depth);
    let left = this.primary(depth);
    // A long left-associative chain also creates deep trees for subsequent passes.
    let chain = 0;
    while ((precedence.get(this.peek().kind) ?? 0) >= min) {
      this.guard(depth + ++chain);
      const op = this.take();
      const right = this.expression(precedence.get(op.kind) + 1, depth + 1);
      left = {kind: 'binary', op: op.text, opSpan: op.span, left, right, span: range(left, right)};
    }
    return left;
  }
  primary(depth) {
    const token = this.peek();
    if (this.accept('(')) {
      const value = this.expression(1, depth + 1);
      const close = this.expect(')');
      return {kind: 'group', value, span: range(token, close)};
    }
    if (this.is('-') && this.tokens[this.index + 1].kind === 'number') {
      this.take();
      return this.integer(this.take(), token);
    }
    if (this.accept('-') || this.accept('!')) {
      const value = this.expression(7, depth + 1);
      return {kind: 'unary', op: token.text, opSpan: token.span, value, span: range(token, value)};
    }
    if (this.accept('number')) return this.integer(token);
    if (this.accept('true') || this.accept('false')) {
      return {kind: 'bool', value: token.text === 'true', span: token.span};
    }
    if (this.accept('name')) {
      if (!this.is('(')) return {kind: 'ref', name: token.text, span: token.span};
      const args = this.list(() => this.expression(1, depth + 1));
      return {kind: 'call', name: token.text, nameSpan: token.span, args,
              span: range(token, this.tokens[this.index - 1])};
    }
    fail('E204', 'Expected an expression.', token.span);
  }
  integer(token, sign = null) {
    const digits = token.text.replace(/^0+(?=\d)/, '');
    const span = range(sign ?? token, token);
    if (digits.length > 19 || BigInt(digits) > (sign ? 1n << 63n : (1n << 63n) - 1n)) {
      fail('E104', 'Integer is outside the signed 64-bit range.', span);
    }
    return {kind: 'int', value: (sign && digits !== '0' ? '-' : '') + digits, span};
  }
}

export function parse(source) {
  return new Parser(source).program();
}
