// Offsets count UTF-16 code units. Lines and columns start at 1. End is exclusive.
export class Diagnostic extends Error {
  constructor(code, message, span = null, hint = null) {
    super(message);
    this.record = { severity: 'error', code, message, span, hint };
  }
}

export function fail(code, message, span, hint) {
  throw new Diagnostic(code, message, span, hint);
}

export function range(first, last) {
  return { start: first.span.start, end: last.span.end };
}

export function render(file, source, diag) {
  const p = diag.span?.start;
  const where = p ? file + ':' + p.line + ':' + p.column : file;
  const lines = [where + ': error[' + diag.code + '] ' + diag.message];
  if (p && source) {
    const line = source.split(/\r\n?|\n/)[p.line - 1] ?? '';
    const start = Math.max(0, p.column - 1 - 60);
    const head = start ? '...' : '';
    const shown = line.slice(start, start + 135);
    const indent = line.slice(start, p.column - 1).replace(/[^\t]/g, ' ');
    const width = diag.span.end.line === p.line ? diag.span.end.column - p.column : 1;
    lines.push('  ' + head + shown, '  ' + ' '.repeat(head.length) + indent +
      '^'.repeat(Math.max(1, Math.min(width, 72))));
  }
  if (diag.hint) lines.push('hint: ' + diag.hint);
  return lines.join('\n');
}
