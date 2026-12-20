// Windows may retain a short-lived handle after a native child exits.
// Retry only the file operation that failed. Don't rerun a program, change
// permissions or remove the old executable to force a replacement.
const pauses = [10, 25, 50, 100, 200, 400, 800];
const transient = new Set(['EPERM', 'EBUSY', 'EACCES']);

export function withFileRetry(operation) {
  for (let attempt = 0; ; attempt++) {
    try { return operation(); }
    catch (error) {
      if (process.platform !== 'win32' || !transient.has(error.code) || attempt === pauses.length) {
        throw error;
      }
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, pauses[attempt]);
    }
  }
}
