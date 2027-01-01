"""Run the offline suite locally and print machine-readable results."""
from pathlib import Path
from time import perf_counter_ns
import argparse,json,subprocess,sys
ROOT=Path(__file__).resolve().parents[1]
WIN=sys.platform=='win32'

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    for opt,helptext in [('pre-fix','e3df2bb host compiler'),('peer','previous release for canonical source comparisons'),
                         ('vocab','local o200k_base vocabulary')]:
        cli.add_argument('--'+opt,type=Path,help=helptext)
    args=cli.parse_args()
    if not (ROOT/'build'/('gyeol.exe' if WIN else 'gyeol-linux-x64')).is_file():
        cli.error('bootstrap the native compiler first')
    start=perf_counter_ns()
    counted={};verified=[];failed=[];skipped=[]
    def execute(name,script,*opts,category='current'):
        try:
            p=subprocess.run([sys.executable,'-I','-B','-S',ROOT/script,*opts],cwd=ROOT,
                             capture_output=True,timeout=300)
            if p.returncode or p.stderr:
                print(json.dumps(dict(suite=name,ok=False,exit=p.returncode,
                                      log=(p.stdout+p.stderr)[-2500:].decode('utf8','replace'))),flush=True)
                failed.append(name)
                return
            row=json.loads(p.stdout.splitlines()[-1])
            print(json.dumps(dict(suite=name,category=category,report=row)),flush=True)
            if category!='current' or name=='isolated':
                verified.append(name)
            else:
                count=row.get('passed',row.get('historyChecks'))
                if type(count)!=int or count<1: raise ValueError('expected a positive check count')
                counted[name]=count
        except (ValueError,OSError,subprocess.SubprocessError,IndexError) as e:
            failed.append(name)
            print(json.dumps(dict(suite=name,ok=False,error=str(e))),flush=True)
    if WIN:
        for name,command in [('gyeol-linux-x64',['rebuild','--target','linux-x64']),
                             ('gyeol-history.exe',['rebuild-history'])]:
            target=ROOT/'build'/name
            if not target.exists():
                subprocess.run([ROOT/'build/gyeol.exe',command[0],'-o',target,*command[1:]],
                               cwd=ROOT,check=True,stdout=subprocess.PIPE,timeout=60)
    tests=[
        'targets','runtime_deps','raw','freestanding','device_bounds','device_functions','efi_pages','foreign','isolated' if WIN else 'isolated_linux',
        'spec','diagnostics','diagnostic_guidance','assist','review','kernels','kernel_expr',
        'pcm','contracts','exports','identifier_collisions','export_header_names','export_link_guard','coff','coff_formals',
        'unified','contract_flow','contract_error_sites','scalar_contract','arithmetic','spec_mutations','spec_shift_diagnostics','spec_operator_audit','services',
        'scalar_branches','scalar_replay','scalar_proof_manifest','scalar_budget_diagnostics',
        'scalar_arity_diagnostics',
        'owner_returns_g74','owner_recovery_g74','scalar_owner_builds',
        'partial_slices','partial_slice_boundaries','slice_windows','slice_alias',
        'lifetime_diagnostics','lifetime_boundaries','lifetime_scope_controls',
        'binary','resources64','read_bytes_at','reproduction','builders','textindex','residency','scale','pages',
        'records','record_values','nominal_pages','struct_layout','layout_read','layout_read_edges','layout_store','layout_store_edges',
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
    if WIN: tests.append('history')
    for name in tests: execute(name,'tests/'+name+'.py')
    execute('bare_scalar_arithmetic','tests/bare_scalar_arithmetic.py')
    execute('scalar_four','tests/scalar_four.py')
    execute('spec_auto','tests/spec_auto.py')
    execute('scalar_six','tests/scalar_six.py')
    execute('scalar_shifts','tests/scalar_shifts.py')
    execute('scalar_expand','tests/scalar_expand.py')
    execute('scalar_float','tests/scalar_float.py')
    execute('scalar_fp_decode','tests/scalar_fp_decode.py')
    execute('scalar_mutual','tests/scalar_mutual.py')
    execute('scalar_direct','tests/scalar_direct.py')
    execute('scalar_math','tests/scalar_math.py')
    execute('scalar_mixed','tests/scalar_mixed.py')
    execute('scalar_stack','tests/scalar_stack.py')
    execute('scalar_spill','tests/scalar_spill.py')
    execute('scalar_pe_unwind','tests/scalar_pe_unwind.py')
    execute('scalar_stack_adapter','tests/scalar_stack_adapter.py')
    execute('scalar_stack_gir','tests/scalar_stack_gir.py')
    execute('scalar_real_cycle','tests/scalar_real_cycle.py')
    execute('scalar_capacity','tests/scalar_capacity.py')
    execute('scalar_portable','tests/scalar_portable.py')
    execute('scalar_series_bounds','tests/scalar_series_bounds.py')
    execute('scalar_typed_manifest','tests/scalar_typed_manifest.py')
    execute('scalar_flow','tests/scalar_flow.py')
    execute('scalar_fallback','tests/scalar_fallback.py')
    execute('scalar_image_wide','tests/scalar_image_wide.py')
    execute('scalar_adaptive','tests/scalar_adaptive.py')
    execute('scalar_recovery','tests/scalar_recovery.py')
    execute('scalar_cli','tests/scalar_cli.py')
    execute('scalar_proof_targets','tests/scalar_proof_targets.py','--selector')
    execute('scalar_object_metadata','tests/scalar_object_metadata.py')
    execute('nmh_f32_access','tests/nmh_f32_access.py','--require-reuse')
    execute('nmh_vector_probe','tests/nmh_vector_probe.py')
    execute('nmh_vector_distance','tests/nmh_vector_probe.py','--distance-pair')
    execute('nmh_f32_mutations','tests/nmh_f32_mutations.py')
    execute('meta_owner_mutation','tests/meta_numeric.py','--owner-mutation')
    execute('scalar_io','tests/scalar_io.py')
    execute('scalar_io_interop','tests/scalar_io_interop.py')
    execute('comparison-core','bootstrap/seed.py')
    vocab=['--vocab',args.vocab.resolve()] if args.vocab else []
    if not vocab: skipped.append('sourceTokenCounts')
    execute('tokens','bench/tokens.py',*vocab)
    execute('frontends','bench/frontends.py',*vocab)
    if args.pre_fix: execute('preFix','tests/reproduction.py',args.pre_fix.resolve(),category='baseline')
    else: skipped.append('preFix')
    if args.peer: execute('replay','bench/tokens.py','--peer',args.peer.resolve(),*vocab,category='replay')
    else: skipped.append('replay')
    print(json.dumps(dict(ok=not failed,host=sys.platform,checks=sum(counted.values()),suites=counted,
                          separate=verified,failed=failed,optionalSkipped=skipped,elapsedNs=perf_counter_ns()-start)))
    return int(bool(failed))

if __name__=='__main__': raise SystemExit(main())
