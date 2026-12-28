"""Compare native self-rebuilds and application builds after a fresh Gyeol bootstrap."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from selfhost_bootstrap_g11 import HOST, OTHER, WIN, digest, identical, main, require
from selfhost_children_g11 import observe


def snapshot(file):
    if not file.exists():
        return None
    stat = file.stat()
    require(file.is_file() and not file.is_symlink() and stat.st_size, file)
    return dict(size=stat.st_size, inode=stat.st_ino, mtime=stat.st_mtime_ns, sha256=digest(file))


def cache_result(row, mode, before, after):
    require(set(row) == {'ok', 'incremental'} and row['ok'] is True, row)
    data = row['incremental']
    fields = ('invalidated', 'reusedBodies', 'reusedProofs')
    require(isinstance(data, dict) and set(data) == {'cache', *fields}, row)
    require(all(type(data[k]) is int and data[k] >= 0 for k in fields), row)
    require(after and data['cache'] == mode, (mode, data))
    if mode == 'hit':
        require(before == after and not any(data[k] for k in fields), ('not a stable hit', data))
    else:
        require(mode == 'written' and (not before or before['sha256'] != after['sha256']),
                ('expected a different snapshot', before, after))
    return data


def pair(a, compiler, key, cache, mode, *, verb='rebuild', target=HOST, names=(), jobs=None,
         reject=None, watch=False):
    """Build once without any cache/worker option, then through the requested CLI."""
    params = dict(names=names, target=target, reject=reject)
    def sources():
        if names:
            return {p.name: digest(p) for p in names}
        return {k: h for k, old in a.original.items() if (h := digest(a.tree / k)) != old}

    inputs = sources()
    before = snapshot(cache) if cache else None
    clean, reference, _ = a.emit(compiler, key + '-plain', verb, **params)
    require(sources() == inputs, f'plain build changed inputs in {key}')
    if cache:
        require(snapshot(cache) == before, f'plain build modified {cache}')
    image, result, children = a.emit(compiler, key, verb, jobs=jobs, cache=cache,
                                    observe=observe if watch else None, **params)
    require(sources() == inputs, f'test inputs changed in {key}')
    entry = dict(case=key, target=target, jobs=jobs, children=children, inputs=inputs)
    if reject:
        require(reference == result, (reference, result))
        require(cache is None or before == snapshot(cache), f'rejection replaced {cache}')
        entry['rejected'] = reject
    else:
        identical(image, clean)
        entry['sha256'] = digest(clean)
        if cache:
            after = snapshot(cache)
            entry['stats'] = cache_result(result, mode, before, after)
            entry['snapshot'] = after['sha256']
    a.summary['pairs'].append(entry)
    return image


def self_rebuild(a, products):
    full = products['optimized']
    cache = a.cache / 'self.gic'

    def issue(label, mode, **kw):
        return pair(a, full, label, cache, mode, **kw)

    base = issue('cold', 'written')
    identical(base, products['full'])
    hit = issue('warm', 'hit')
    identical(hit, base)
    # The reused image must run as a compiler and restore both native routes.
    replay, _, _ = a.emit(hit, 'hit-rebuild')
    identical(replay, base)
    intermediate, _, _ = a.emit(hit, 'hit-seed', 'rebuild-seed')
    normalized, _, _ = a.emit(intermediate, 'hit-normalized', 'rebuild-seed')
    identical(normalized, products['seed'])

    # Keep the same cache name, source bytes and output target, but change
    # the issuer. Stack and optimizing issuers must agree on the final file.
    require(digest(products['stack']) != digest(full), 'no producer change')
    alternate = pair(a, products['stack'], 'stack-producer', cache, 'written')
    identical(alternate, base)
    identical(issue('producer-back', 'written'), base)
    remote = issue('target-change', 'written', target=OTHER)
    identical(remote, products['fullCross'])
    identical(issue('target-hit', 'hit', target=OTHER), remote)
    identical(issue('target-back', 'written'), base)

    # Exercise a user-visible host-only edit at the same byte length.
    host = a.tree / 'host' / ('windows.gya' if WIN else 'linux.gya')
    original = host.read_bytes()
    changed = a.version[:-3] + b'g11'
    require(changed != a.version and a.version in original, 'missing version marker')
    try:
        host.write_bytes(original.replace(a.version, changed))
        updated = issue('host-edit', 'written')
        require(digest(updated) != digest(base), 'ignored host edit')
        a.version_is(updated, changed)
        repeated, _, _ = a.emit(updated, 'host-edit-repeated')
        identical(repeated, updated)
    finally:
        host.write_bytes(original)
    identical(issue('host-restored', 'written'), base)

    # Add a valid definition to a staged compiler unit, then change one
    # literal without changing the file size. Invalid syntax or types must
    # not recover the stale compiler from a successful prior invocation.
    name = (a.tree / 'platform/sources.txt').read_text('ascii').splitlines()[-1]
    source = a.tree / name
    previous = source.read_bytes()
    try:
        def change(value):
            source.write_bytes(previous + b'\nfn g11_self_probe()->i64{return ' + value + b';}\n')
        change(b'41')
        added = issue('function-added', 'written')
        require(digest(added) != digest(base), 'ignored added definition')
        change(b'42')
        edited = issue('body-edit', 'written')
        require(digest(edited) != digest(added), 'ignored one-byte edit')
        identical(issue('body-hit', 'hit'), edited)
        change(b'false')
        issue('type-error', None, reject='S305')
        change(b'42')
        identical(issue('after-error', 'hit'), edited)
    finally:
        source.write_bytes(previous)
    identical(issue('source-restored', 'written'), base)
    identical(issue('final-hit', 'hit'), base)
    a.check_inputs()


def require_local_reuse(pairs):
    """An isolated literal change leaves unrelated compiler bodies intact."""
    records = {p['case']: p for p in pairs}
    declaration = records['function-added']['stats']
    edit = records['body-edit']['stats']
    # Adding the definition invalidates the declaration set. Replacing one
    # digit in that same function must exercise a partial rebuild. An
    # identical image alone cannot tell a full fallback from a cache reuse.
    count = declaration['invalidated']
    dirty = edit['invalidated']
    reused = edit['reusedBodies']
    require(0 < dirty < count and 0 < reused <= count - dirty,
            f'partial self-rebuild not demonstrated: {dirty}/{count} invalidated, {reused} bodies reused')


def application(count, bias):
    # One forward caller and many separately compiled functions.
    calls = ''.join(f'total=total+step{i}(x);\n' for i in range(count))
    head = f'fn main(x:i64)->i64{{var total:i64=0;\n{calls}return total;}}\n'
    functions = []
    for i in range(count):
        c = i + (bias if i == count // 2 else 0)
        functions.append(f'fn step{i}(x:i64)->i64{{if x<{i}{{return x-{c};}}return x*2+{c};}}\n')
    return head.encode(), ''.join(functions).encode()


def check_values(a, image, count, bias):
    for x in (-13, count // 3, (1 << 32) + 1):
        # Independent closed-form sums over the two sides of the branch.
        left = min(count, max(0, x + 1))
        all_indices = count * (count - 1) // 2
        expected = (count + left) * x + left * (left - 1) - all_indices
        a.execute(image, [str(x)], expected + (bias if x >= count // 2 else -bias))


def check_workers(observed, cache_enabled):
    # Scheduling can legitimately fall back to one CPU. That does not exercise
    # workers, so a requested parallel verification must report missing coverage.
    parallel = ('2', '4', 'cold') if cache_enabled else ('2', '4')
    serial = ('1', 'warm', 'after-error') if cache_enabled else ('1',)
    for verb in ('build', 'build-many'):
        for duty in parallel + serial:
            key = f'{verb}-{duty}'
            count = observed.get(key)
            require(type(count) is int and count >= 0, f'{key} observation missing')
            if duty in parallel:
                require(count >= 2, f'{key} worker launches not observed')
            else:
                require(count == 0, f'unexpected descendants for {key}')


def applications(a, products, cache_enabled):
    full = products['optimized']
    count = 64
    # Current --jobs belongs to build and build-many. A rejection here
    # cannot establish that a compiler was ever built in parallel.
    a.emit(full, 'unsupported-rebuild', jobs=2, reject='S500')
    a.emit(products['seed'], 'unsupported-seed', 'rebuild-seed', jobs=2, reject='S500')
    a.summary['parallelRebuild'] = 'unsupported (S500)'
    observed = {}
    for many in (False, True):
        verb = 'build-many' if many else 'build'
        paths = [a.samples / 'caller.gy', a.samples / 'units.gy'] if many else [a.samples / 'app.gy']

        def write(bias):
            head, bodies = application(count, bias)
            paths[0].write_bytes(head if many else head + bodies)
            if many:
                paths[1].write_bytes(bodies)

        write(1)
        reference = None
        for jobs in (1, 2, 4):
            key = f'{verb}-{jobs}'
            result = pair(a, full, key, None, None, verb=verb, names=paths, jobs=jobs, watch=True)
            observed[key] = a.summary['pairs'][-1]['children']
            if jobs == 1:
                reference = result
            else:
                identical(reference, result)
            check_values(a, result, count, 1)
        # Inspect actual outputs from the host compiler on both targets.
        pair(a, full, verb + '-cross', None, None, verb=verb, target=OTHER, names=paths, jobs=2)
        if cache_enabled:
            cache = a.cache / (verb + '.gic')
            # A job limit controls scheduling, not the identity of the image.
            for label, bias, mode, limit in [('cold', 1, 'written', 2), ('warm', 1, 'hit', 4),
                                             ('changed', 2, 'written', 2), ('undo', 1, 'written', 2)]:
                write(bias)
                key = f'{verb}-{label}'
                result = pair(a, full, key, cache, mode, verb=verb, names=paths, jobs=limit, watch=True)
                observed[key] = a.summary['pairs'][-1]['children']
                check_values(a, result, count, bias)
                if bias == 1:
                    identical(result, reference)
                else:
                    require(digest(result) != digest(reference), 'application edit ignored')
        else:
            cache = None
        paths[-1].write_bytes(paths[-1].read_bytes() + b'fn broken()->i64{return false;}\n')
        pair(a, full, verb + '-bad', cache, None, verb=verb, names=paths, jobs=2, reject='S305')
        if cache_enabled:
            write(1)
            key = verb + '-after-error'
            hit = pair(a, full, key, cache, 'hit', verb=verb, names=paths, jobs=1, watch=True)
            observed[key] = a.summary['pairs'][-1]['children']
            identical(hit, reference)
            check_values(a, hit, count, 1)
    a.summary['observedDescendants'] = observed
    check_workers(observed, cache_enabled)


def modes(a, products, args):
    a.summary.update(pairs=[], mode=args.mode)
    if args.mode == 'baseline':
        # Only for the earlier release. Neither option can be ignored.
        cache = a.cache / 'unsupported.gic'
        a.emit(products['full'], 'baseline-cache', cache=cache, reject='S500')
        a.emit(products['full'], 'baseline-workers', 'build', jobs=2,
               names=[a.samples / 'smoke.gy'], reject='S500')
        require(not cache.exists(), 'unsupported cache emitted a snapshot')
    if args.mode in ('incremental', 'combined'):
        self_rebuild(a, products)
    if args.mode in ('parallel', 'combined'):
        applications(a, products, args.mode == 'combined')
    # Preserve the complete execution and comparison evidence on failure.
    if args.mode in ('incremental', 'combined'):
        require_local_reuse(a.summary['pairs'])


def configure(parser):
    parser.add_argument('--mode', required=True, choices=('baseline', 'incremental', 'parallel', 'combined'))


if __name__ == '__main__':
    raise SystemExit(main(modes, configure))
