"""Run the offline development regressions or the installed certification suite."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
WIN = sys.platform == 'win32'
PYTHON = [sys.executable, '-I', '-B', '-S']


def development_plan(args, win):
    """Preserve order, flags and the separate historical comparisons."""
    cases = []
    skipped = []

    def add(name, script, *opts, category='current'):
        cases.append((name, script, opts, category))

    tests=[
        'targets','runtime_deps','raw','freestanding','device_bounds','device_functions','efi_pages','foreign','isolated' if win else 'isolated_linux',
        'spec','diagnostics','diagnostic_guidance','assist','review','kernels','kernel_expr',
        'pcm','contracts','exports','identifier_collisions','export_header_names','export_link_guard','coff','coff_formals',
        'unified','contract_flow','contract_error_sites','scalar_contract','arithmetic','spec_mutations','spec_shift_diagnostics','spec_operator_audit','services',
        'scalar_branches','scalar_replay','scalar_proof_manifest','scalar_budget_diagnostics',
        'scalar_arity_diagnostics',
        'owner_returns_g74','owner_recovery_g74','scalar_owner_builds',
        'partial_slices','partial_slice_boundaries','slice_windows','slice_alias',
        'lifetime_diagnostics','lifetime_boundaries','lifetime_scope_controls',
        'binary','read_bytes_at','reproduction','builders','textindex','residency','scale','pages',
        'records','record_values','struct_layout','layout_read','layout_read_edges','layout_store','layout_store_edges',
        'distinct','distinct_edges','distinct_usage','static_assert','static_assert_oracle',
        'distinct_assertions','domain_boundaries','layout_constants_cli',
        'typed_layout','typed_layout_boundaries','layout_error_context','os_layout','language16','scalar_arrays','floats',
        'meta_numeric','meta_scalar','nmh_f32_invariants',
        'f32_scalar','f32_storage','f32_stores','f32_loops','f32_abi','f32_timing',
        'f64_scalar_codegen','f64_equivalence','f64_rounding_oracle','xmm_loop_residency','f64_scans','practical','ir','loops','state_layout','arena_capacity_g03','branch_links_g03',
        'integer_instructions','integer_instruction_review','integer_instruction_diagnostics','integer_oracle',
        'endian','endian_views','packet',
        'gir','frontend','origins','selfhost','bits','owners','lifetimes',
        'call_effects','modules','syntax','else_if_chain','branch_order','seed_else_if','seed_host_bounds_g11','template_relocations','host_cursor','workspace_startup','query','inspect_targets',
        'transactions','packages',
        'build_determinism','build_determinism_bounds','preview_cli_evidence','cli_output_reasons',
        'x64_code_growth','x64_far_edges','x64_far_layout','incremental_wide','size_replay',
    ]
    if win: tests.append('history')
    for name in tests: add(name,'tests/'+name+'.py')
    add('bare_scalar_arithmetic','tests/bare_scalar_arithmetic.py')
    add('scalar_four','tests/scalar_four.py')
    add('spec_auto','tests/spec_auto.py')
    add('scalar_six','tests/scalar_six.py')
    add('scalar_shifts','tests/scalar_shifts.py')
    add('scalar_expand','tests/scalar_expand.py')
    add('scalar_float','tests/scalar_float.py')
    add('scalar_fp_decode','tests/scalar_fp_decode.py')
    add('scalar_mutual','tests/scalar_mutual.py')
    add('scalar_direct','tests/scalar_direct.py')
    add('scalar_math','tests/scalar_math.py')
    add('scalar_mixed','tests/scalar_mixed.py')
    add('scalar_stack','tests/scalar_stack.py')
    add('scalar_spill','tests/scalar_spill.py')
    add('scalar_pe_unwind','tests/scalar_pe_unwind.py')
    add('scalar_stack_adapter','tests/scalar_stack_adapter.py')
    add('scalar_stack_gir','tests/scalar_stack_gir.py')
    add('scalar_real_cycle','tests/scalar_real_cycle.py')
    add('scalar_capacity','tests/scalar_capacity.py')
    add('scalar_portable','tests/scalar_portable.py')
    add('scalar_series_bounds','tests/scalar_series_bounds.py')
    add('scalar_typed_manifest','tests/scalar_typed_manifest.py')
    add('scalar_flow','tests/scalar_flow.py')
    add('scalar_fallback','tests/scalar_fallback.py')
    add('scalar_image_wide','tests/scalar_image_wide.py')
    add('scalar_recovery','tests/scalar_recovery.py')
    add('scalar_cli','tests/scalar_cli.py')
    add('scalar_proof_targets','tests/scalar_proof_targets.py','--selector')
    add('scalar_object_metadata','tests/scalar_object_metadata.py')
    add('nmh_f32_access','tests/nmh_f32_access.py','--require-reuse')
    add('nmh_vector_probe','tests/nmh_vector_probe.py')
    add('nmh_vector_distance','tests/nmh_vector_probe.py','--distance-pair')
    add('nmh_f32_mutations','tests/nmh_f32_mutations.py')
    add('meta_owner_mutation','tests/meta_numeric.py','--owner-mutation')
    add('scalar_io','tests/scalar_io.py')
    add('scalar_io_interop','tests/scalar_io_interop.py')
    add('comparison-core','bootstrap/seed.py')
    vocab=['--vocab',args.vocab.resolve()] if args.vocab else []
    if not vocab: skipped.append('sourceTokenCounts')
    add('tokens','bench/tokens.py',*vocab)
    add('frontends','bench/frontends.py',*vocab)
    if args.pre_fix: add('preFix','tests/reproduction.py',args.pre_fix.resolve(),category='baseline')
    else: skipped.append('preFix')
    if args.peer:
        peer_mode = ['--peer-mode', args.peer_mode] if args.peer_mode else []
        add('replay', 'bench/tokens.py', '--peer', args.peer.resolve(), *peer_mode, *vocab, category='replay')
    else: skipped.append('replay')
    return cases, skipped


def certified(tools, out):
    # Use the same trusted installation, samples, refusals and evidence as the
    # standalone qualification. Never retry a failed check in development mode.
    command = [*PYTHON, ROOT / 'tests/certification.py', '--tools', tools, '--out', out]
    proc = subprocess.run(command, cwd=ROOT, capture_output=True)
    if proc.returncode or proc.stderr:
        sys.stdout.buffer.write(proc.stdout)
        sys.stderr.buffer.write(proc.stderr)
        return proc.returncode or 1
    # Qualification prints progress before its final machine-readable summary.
    result = json.loads(proc.stdout.rstrip().rpartition(b'\n')[-1])
    report = (out / 'report.json').read_bytes()
    evidence = json.loads(report)
    if (result['ok'] is not True or evidence['ok'] is not True
            or result['host'] != evidence['host']
            or result['host'] != ('windows-x64' if WIN else 'linux-x64')
            or evidence['installation'] != json.loads((tools / 'installation.json').read_bytes())
            or not isinstance(evidence['tests'], list)
            or type(result['checks']) is not int or result['checks'] < 1
            or result['checks'] != len(evidence['tests'])
            or result['reportSha256'] != sha256(report).hexdigest()):
        raise ValueError('inconsistent certification evidence')
    names = [test['name'] for test in evidence['tests']]
    if not all(isinstance(name, str) and name for name in names) or len(set(names)) != len(names):
        raise ValueError('empty or duplicate certification check name')
    print(json.dumps(dict(result, mode='certified', report=str(out / 'report.json'))))
    return 0


def development(cases, skipped, partial):
    start = perf_counter_ns()
    counted = {}
    verified, failed = [], []
    if WIN:
        for name, command in [('gyeol-linux-x64', ['rebuild', '--target', 'linux-x64']),
                              ('gyeol-history.exe', ['rebuild-history'])]:
            target = ROOT / 'build' / name
            if not target.exists():
                subprocess.run([ROOT / 'build/gyeol.exe', command[0], '-o', target, *command[1:]],
                               cwd=ROOT, check=True, stdout=subprocess.PIPE, timeout=60)
    for name, script, opts, category in cases:
        try:
            proc = subprocess.run([*PYTHON, ROOT / script, *opts], cwd=ROOT,
                                  capture_output=True, timeout=300)
            if proc.returncode or proc.stderr:
                print(json.dumps(dict(suite=name, ok=False, exit=proc.returncode,
                                      log=(proc.stdout + proc.stderr)[-2500:].decode('utf8', 'replace'))),
                      flush=True)
                failed.append(name)
                continue
            row = json.loads(proc.stdout.splitlines()[-1])
            if not isinstance(row, dict) or row.get('ok', True) is not True:
                raise ValueError('invalid or unsuccessful suite report')
            if category != 'current' or name == 'isolated':
                verified.append(name)
            else:
                count = row.get('passed', row.get('historyChecks'))
                if type(count) is not int or count < 1:
                    raise ValueError('expected a positive check count')
                counted[name] = count
            print(json.dumps(dict(suite=name, category=category, report=row)), flush=True)
        except (ValueError, OSError, subprocess.SubprocessError, IndexError) as error:
            failed.append(name)
            print(json.dumps(dict(suite=name, ok=False, error=str(error))), flush=True)
    print(json.dumps(dict(ok=not failed, mode='dev', partial=partial, host=sys.platform,
                          checks=sum(counted.values()), suites=counted, separate=verified,
                          failed=failed, optionalSkipped=skipped, elapsedNs=perf_counter_ns()-start)))
    return int(bool(failed))


class SingleValue(argparse.Action):
    """Do not let a later argument silently replace a mode or trusted path."""
    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, None) is not None:
            parser.error(f'duplicate option {option_string}')
        setattr(namespace, self.dest, values)


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument('--mode', action=SingleValue, choices=('dev', 'certified'), required=True)
    dev = cli.add_argument_group('development regressions')
    dev.add_argument('--list', action='store_true', help='show the host plan without running it')
    dev.add_argument('--suite', action='append', help='select a suite by name (repeat for a subset)')
    dev.add_argument('--pre-fix', action=SingleValue, type=Path, help='e3df2bb host compiler')
    dev.add_argument('--peer', action=SingleValue, type=Path, help='previous release for canonical source comparisons')
    dev.add_argument('--peer-mode', action=SingleValue, choices=('legacy', 'dev'),
                     help='use legacy commands (default) or explicit dev with --peer')
    dev.add_argument('--vocab', action=SingleValue, type=Path, help='local o200k_base vocabulary')
    cert = cli.add_argument_group('installed project certification')
    cert.add_argument('--tools', action=SingleValue, type=Path, help='trusted metered-bill installation')
    cert.add_argument('--out', action=SingleValue, type=Path, help='new private evidence directory')
    args = cli.parse_args()
    if not __debug__:
        cli.error('enable Python assertions')
    if args.mode == 'certified':
        if args.list or args.suite or args.pre_fix or args.peer or args.peer_mode or args.vocab:
            cli.error('development options cannot select or modify certification checks')
        if not args.tools or not args.out:
            cli.error('certified mode requires --tools and --out')
        if not (args.tools / 'installation.json').is_file():
            cli.error('--tools must name an existing certification installation')
        if args.out.exists() or args.out.is_symlink():
            cli.error('--out must name a new directory')
        try:
            return certified(args.tools.resolve(strict=True), args.out.resolve())
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
            print(json.dumps(dict(ok=False, mode='certified', error=str(error))), file=sys.stderr)
            return 1
    if args.tools or args.out:
        cli.error('--tools and --out require --mode certified')
    if args.peer_mode and not args.peer:
        cli.error('--peer-mode requires --peer')
    cases, skipped = development_plan(args, WIN)
    names = [case[0] for case in cases]
    if not names or len(set(names)) != len(names):
        cli.error('empty or duplicate suite plan')
    selected = set(args.suite or names)
    if selected.difference(names):
        cli.error('unknown or unavailable suite: ' + ', '.join(sorted(selected.difference(names))))
    if args.suite and len(selected) != len(args.suite):
        cli.error('duplicate suite selection')
    cases = [case for case in cases if case[0] in selected]
    partial = len(cases) != len(names)
    if args.list:
        print(json.dumps(dict(mode='dev', host=sys.platform, partial=partial, optionalSkipped=skipped,
                              plan={name: [script, *map(str, opts)] for name, script, opts, _ in cases})))
        return 0
    if not (ROOT / 'build' / ('gyeol.exe' if WIN else 'gyeol-linux-x64')).is_file():
        cli.error('bootstrap the native compiler first')
    return development(cases, skipped, partial)


if __name__ == '__main__':
    raise SystemExit(main())
