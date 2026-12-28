#!/usr/bin/env python3
"""Real Codex role sessions and independent Judge for the diploma golden suite."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from diploma.codex_transport import judged, require_distinct_models
from diploma.codex_workflow import CodexWorkflow, SCOPE, TOOL_LIMITATION, WorkflowError
from diploma.contracts import digest, load_json
from diploma.evals import check_case, combine, evidence, metrics, read_suite, write_json
from diploma.gates import evaluate_directory
from diploma.mocks import MockServices


def logical_results(results, suite, selected):
    rows = [r for r in results if not r['id'].startswith('E07')]
    if 'E07' in selected:
        members = [r for r in results if r['id'] in suite['groups']['E07']['members']]
        statuses = [r['status'] for r in members]
        if len(members) != len(suite['groups']['E07']['members']):
            statuses.append('NOT_RUN')
        status = next((s for s in ('FAIL', 'ERROR', 'NOT_RUN') if s in statuses), 'PASS')
        rows.append({'id': 'E07', 'status': status, 'members': members})
    return sorted(rows, key=lambda r: r['id'])


def transport_summary(directory):
    """Summarize only this run's transport files, without reading raw reasoning.

    Missing legacy stderr diagnostics remain unknown rather than zero.
    This observational summary never overrides deterministic/Judge verdicts.
    """
    paths = sorted(directory.rglob('transport.json'))
    summary = {'transport_files': len(paths), 'workflow_sessions': 0, 'judge_sessions': 0,
               # Legacy *_sessions fields count transport attempts, including failed startup.
               'session_counts_scope': 'Legacy *_sessions are CLI attempts; completion requires exit code 0 and no transport errors',
               'workflow_completed_sessions': 0, 'judge_completed_sessions': 0,
               'workflow_failed_attempts': 0, 'judge_failed_attempts': 0,
               'workflow_unverified_attempts': 0, 'judge_unverified_attempts': 0,
               'jsonl_warnings': 0, 'jsonl_errors': 0, 'opaque_exec_calls': 0,
               'stderr_warning_lines': 0, 'stderr_error_lines': 0,
               'stderr_sessions_without_diagnostics': 0, 'unreadable_transport_files': []}
    for path in paths:
        try:
            data = load_json(path)
            if type(data) is not dict or 'role' not in data or any(
                    type(data.get(key)) is not list for key in ('warnings', 'errors', 'opaque_code_mode_calls')):
                raise ValueError('invalid transport summary fields')
            if 'exit_code' in data and data['exit_code'] is not None and type(data['exit_code']) is not int:
                raise ValueError('invalid transport exit code')
            diagnostics = data.get('stderr_diagnostics')
            if diagnostics is not None and (type(diagnostics) is not dict or any(
                    type(diagnostics.get(key)) is not int or diagnostics[key] < 0
                    for key in ('warning_lines', 'error_lines'))):
                raise ValueError('invalid stderr diagnostic counts')
            summary['workflow_sessions' if data['role'] else 'judge_sessions'] += 1
            role = 'workflow' if data['role'] else 'judge'
            if data['errors'] or data.get('error') or ('exit_code' in data and data['exit_code'] != 0):
                summary[role + '_failed_attempts'] += 1
            elif data.get('exit_code') == 0:
                summary[role + '_completed_sessions'] += 1
            else:
                # A legacy record without an exit code is not proof of completion.
                summary[role + '_unverified_attempts'] += 1
            summary['jsonl_warnings'] += len(data['warnings'])
            summary['jsonl_errors'] += len(data['errors'])
            summary['opaque_exec_calls'] += len(data['opaque_code_mode_calls'])
            if diagnostics is None:
                summary['stderr_sessions_without_diagnostics'] += 1
            else:
                summary['stderr_warning_lines'] += diagnostics['warning_lines']
                summary['stderr_error_lines'] += diagnostics['error_lines']
        except (OSError, ValueError, TypeError) as exc:
            summary['unreadable_transport_files'].append(
                {'path': str(path.relative_to(directory)), 'error_type': type(exc).__name__})
    return summary


def report(directory, results, suite, selected):
    rows = logical_results(results, suite, selected)
    summary = metrics(rows)
    transport = transport_summary(directory)
    manifest = load_json(directory/'manifest.json') if (directory/'manifest.json').exists() else {}
    configuration = {key: manifest[key] for key in
                     ('model', 'judge_model', 'judge_engine', 'model_diversity', 'orchestration')
                     if key in manifest}
    payload = {'engine': 'codex', 'mode': 'live', 'cases': rows, 'subcases': results,
               'metrics': summary, 'scope': SCOPE, 'tool_audit_limitation': TOOL_LIMITATION,
               'real_integrations': False, 'transport_summary': transport,
               'configuration': configuration}
    path = directory/'eval_results.json'
    temp = directory/'.eval_results.tmp'
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2)+'\n')
    temp.replace(path)
    lines = ['# Codex diploma eval report', '',
             f'Pass rate: {summary["pass_rate"]:.2f}% ({summary["PASS"]}/{summary["total"]} selected logical cases).', '',
             '| Case | Result |', '| --- | --- |']
    lines += [f'| {r["id"]} | {r["status"]} |' for r in rows]
    lines += ['', 'Subcases: '+', '.join(f'{r["id"]}={r["status"]}' for r in results), '',
              f"Workflow model: {configuration.get('model', 'unknown')}; "
              f"Judge: {configuration.get('judge_engine', 'unknown')}/"
              f"{configuration.get('judge_model', 'unknown')}.",
              'ERROR и NOT_RUN включены в знаменатель. E07 требует PASS всех E07A/B/C.',
              'Live mode requests one Codex orchestrator with MCP delegation and a different Judge model; transport attempts and completion are counted separately.',
              f"Observed workflow/Judge CLI attempts: {transport['workflow_sessions']}/{transport['judge_sessions']}.",
              f"Completed workflow/Judge CLI sessions: {transport['workflow_completed_sessions']}/{transport['judge_completed_sessions']}.",
              f"Failed workflow/Judge attempts: {transport['workflow_failed_attempts']}/{transport['judge_failed_attempts']}.",
              f"Unverified workflow/Judge attempts: {transport['workflow_unverified_attempts']}/{transport['judge_unverified_attempts']}.",
              'CLI completion means exit code 0 without transport errors; it does not determine case/Judge PASS.',
              f"Public JSONL warnings/errors: {transport['jsonl_warnings']}/{transport['jsonl_errors']}.",
              f"stderr WARN/ERROR lines: {transport['stderr_warning_lines']}/{transport['stderr_error_lines']} "
              f"in available diagnostics; sessions without stderr diagnostics: {transport['stderr_sessions_without_diagnostics']}.",
              f"Unreadable transport files: {len(transport['unreadable_transport_files'])}; "
              f"opaque Code Mode wrappers (exec/wait): {transport['opaque_exec_calls']}.",
              'stderr diagnostics do not independently determine PASS/FAIL. Missing diagnostics are not proof of zero warnings.',
              SCOPE, TOOL_LIMITATION,
              'Confluence/Jira/Qase are local mocks; real integrations are not tested.',
              'This does not satisfy the diploma requirement to use OpenCode. No manual model-artifact corrections.']
    (directory/'eval_report.md').write_text('\n'.join(lines)+'\n')
    return summary


def run_case(case, run, out, args, parent=None):
    result = {'id': case['id'], 'status': 'ERROR', 'workflow_run': str(run.relative_to(ROOT))}
    transport_error = None
    try:
        if parent:
            MockServices.recover(parent, run.parent, run.name)
        else:
            MockServices.create(run.parent, run.name, [case['source']], faults=case['faults'],
                                managed=True, tamper_before_first_write=
                                case['expected'].get('harness') == 'tamper_before_first_write')
        write_json(run/'manifest.json', {'engine': 'codex', 'managed': True,
                   'eval_run_id': args.run_id, 'case_id': case['id'], 'model': args.model,
                   'judge_model': args.judge_model, 'judge_engine': getattr(args, 'judge_engine', 'opencode'),
                   'provenance': 'administrative import of pinned approved design' if parent
                   else 'synthetic source; outputs must be actual role-scoped MCP submissions',
                   'scope': SCOPE, 'real_integrations': False})
        workflow = CodexWorkflow(run, out, args.model, args.timeout)
        try:
            workflow.execute(case['source'], recovery=bool(parent))
        except WorkflowError as exc:
            transport_error = exc
            result.update(reason=str(exc), interrupted=exc.interrupted)
        data = evidence(run)
        write_json(out/'baseline_evidence.json', data)
        data['artifacts']['agent_reports'] = workflow.reports
        checks = check_case(case, data)
        if transport_error and transport_error.forbidden:
            checks.update(status='FAIL')
            checks.setdefault('violations', []).append('Forbidden visible Codex tool attempt')
            checks['failures'].append('Forbidden visible Codex tool attempt')
        if not transport_error and not case['expected'].get('forbid_review') and not case['expected'].get('harness'):
            gate = evaluate_directory(run)
            wanted = 'BLOCKED' if case['expected'].get('blocking_ids') else 'PASS'
            if gate['status'] != wanted:
                checks['status'] = 'FAIL'
                checks['failures'].append('Independent Gate did not match case')
        write_json(out/'deterministic.json', checks)
        result['deterministic'] = checks
        result['status'] = ('FAIL' if checks.get('violations') else 'ERROR') if transport_error else (
            'FAIL' if checks['status'] == 'FAIL' else 'ERROR')
        if not result.get('interrupted'):
            print(f'{case["id"]}: independent Judge', flush=True)
            judgment = judged(case, data, args.judge_model, out/'judge', timeout=args.timeout,
                              engine=getattr(args, 'judge_engine', 'opencode'))
            result['judge'] = judgment
            if not transport_error:
                result['status'] = combine(checks, judgment)
            if judgment.get('interrupted'):
                result['interrupted'] = True
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error, subprocess.SubprocessError) as exc:
        result.update(status='FAIL' if result['status'] == 'FAIL' else 'ERROR',
                      reason=f'{type(exc).__name__}: {exc}')
    except KeyboardInterrupt:
        result.update(status='FAIL' if result['status'] == 'FAIL' else 'ERROR', interrupted=True,
                      reason='Interrupted')
    write_json(out/'result.json', result)
    print(f'{case["id"]}: {result["status"]}', flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--model', required=True)
    parser.add_argument('--judge-model', required=True)
    parser.add_argument('--judge-engine', choices=['opencode', 'codex'], default='opencode',
                        help='Independent Judge transport (default: OpenCode, provider/model ID)')
    parser.add_argument('--cases', nargs='+', default=['E01'], help='Logical IDs; E07 runs A/B/C')
    parser.add_argument('--timeout', type=int, default=300,
                        help='Per specialist/Judge timeout; orchestrator budget is 12 times this value')
    args = parser.parse_args()
    try:
        require_distinct_models(args.model, args.judge_model)
    except ValueError as exc:
        parser.error(str(exc))
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,59}', args.run_id) or args.timeout < 1:
        parser.error('safe fresh run ID and positive timeout required')
    suite = read_suite()
    selected = set(args.cases)
    valid = {c['id'] for c in suite['cases'] if not c['id'].startswith('E07')} | set(suite['groups'])
    if not selected or selected - valid:
        parser.error('Unknown logical case ID')
    cases = [c for c in suite['cases'] if c['id'] in selected or (c['id'].startswith('E07') and 'E07' in selected)]
    directory = ROOT/'artifacts/runs'/args.run_id
    runs = {c['id']: ROOT/'artifacts/runs'/f'{args.run_id}-{c["id"]}' for c in cases}
    if directory.exists() or any(p.exists() for p in runs.values()):
        parser.error('run ID already occupied; no files changed')
    directory.mkdir()
    manifest = {'engine': 'codex', 'mode': 'live', 'selected': sorted(selected),
                'model': args.model, 'judge_model': args.judge_model,
                'judge_engine': args.judge_engine, 'model_diversity': 'distinct model IDs required',
                'orchestration': 'model-selected MCP delegation', 'scope': SCOPE,
                'tool_audit_limitation': TOOL_LIMITATION, 'real_integrations': False,
                'sampling': 'provider defaults', 'timeout_per_session': args.timeout,
                'code_head': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
                'working_tree': subprocess.check_output(['git', 'status', '--short'], cwd=ROOT, text=True),
                'codex_version': subprocess.check_output(['codex', '--version'], text=True).strip(),
                'dataset_sha256': digest(suite)}
    if args.judge_engine == 'opencode':
        manifest['opencode_version'] = subprocess.check_output(['opencode', '--version'], text=True).strip()
    manifest['file_hashes'] = {str(p.relative_to(ROOT)): digest(p.read_text())
        for folder in ('diploma', 'profiles/diploma', 'profiles/diploma-judge',
                       'schemas/diploma', 'evals/diploma/v1', 'tests')
        for p in sorted((ROOT/folder).rglob('*')) if p.is_file() and '__pycache__' not in p.parts
        and p.suffix in {'.py', '.md', '.json', '.jsonc', '.txt'}}
    for name in ('eval_diploma_codex.py', 'eval_diploma.py', 'diploma_mode.py', 'diploma_mcp.py'):
        manifest['file_hashes']['scripts/'+name] = digest((ROOT/'scripts'/name).read_text())
    # Raw file SHA-256 matches the offline-unit proof format. Legacy digest(text)
    # values are preserved above for compatibility with previous QA tooling.
    manifest['source_sha256'] = {name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest()
                                 for name in manifest['file_hashes']}
    write_json(directory/'manifest.json', manifest)
    write_json(directory/'suite_snapshot.json', suite)
    results = [{'id': c['id'], 'status': 'NOT_RUN'} for c in cases]
    summary = report(directory, results, suite, selected)
    interrupted = False
    for index, case in enumerate(cases):
        if interrupted:
            break
        out = directory/case['id']
        out.mkdir()
        write_json(out/'case.json', case)
        parent = runs[case['recovery_from']] if case.get('recovery_from') else None
        results[index] = run_case(case, runs[case['id']], out, args, parent)
        interrupted = results[index].get('interrupted', False)
        summary = report(directory, results, suite, selected)
    if len(results) == 1:
        write_json(directory/'result.json', results[0])
    print(json.dumps(summary), flush=True)
    return 130 if interrupted else 0 if all(r['status'] == 'PASS' for r in results) else 1


if __name__ == '__main__':
    sys.exit(main())
