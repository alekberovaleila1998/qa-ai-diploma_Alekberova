#!/usr/bin/env python3
"""Validate/prepare a golden suite, or execute real OpenCode workflows and Judge."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import sqlite3

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from diploma.contracts import digest, load_json, parse_json
from diploma.evals import DATASET, check_case, combine, evidence, metrics, read_suite, write_json
from diploma.gates import evaluate_directory
from diploma.judge import execute, judge, workflow_public_reports
from diploma.mocks import MockServices
from diploma.codex_transport import require_distinct_models


def report(directory, results, mode):
    summary=metrics(results)
    write_json(directory/'eval_results.json',{'mode':mode,'cases':results,'metrics':summary,
              'judge_execution_requested':mode=='live','real_integrations':False})
    lines=['# Diploma eval report','',f'Mode: {mode}. Pass rate: {summary["pass_rate"]:.1f}% ({summary["PASS"]}/{summary["total"]}).','',
           '| Case | Result |','| --- | --- |']+[f'| {r["id"]} | {r["status"]} |' for r in results]
    lines+=['','ERROR и NOT_RUN включены в знаменатель. E07 требует успешных E07A, E07B и E07C (восстановление).',
            'Prepare/validate и unit-тесты не являются агентными evals. В live ошибки провайдера дают ERROR.',
            'Confluence/Jira/Qase — локальные моки; реальные интеграции не проверялись.']
    (directory/'eval_report.md').write_text('\n'.join(lines)+'\n')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['validate','prepare','live'])
    parser.add_argument('--run-id')
    parser.add_argument('--model')
    parser.add_argument('--judge-model')
    parser.add_argument('--cases',nargs='+',help='Logical case IDs, e.g. E01 E07')
    parser.add_argument('--timeout',type=int,default=900)
    args=parser.parse_args()
    suite=read_suite()
    if args.mode=='validate':
        print(json.dumps({'valid':True,'subcases':len(suite['cases']),'logical_cases':8,'llm_calls':0}));return 0
    if not args.run_id or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,59}',args.run_id):
        parser.error('--run-id must be a fresh safe ID of at most 60 characters')
    if args.timeout<1: parser.error('--timeout must be positive')
    if args.mode=='live' and (not args.model or not args.judge_model):
        parser.error('live requires --model and --judge-model')
    if args.mode == 'live':
        try:
            require_distinct_models(args.model, args.judge_model)
        except ValueError as exc:
            parser.error(str(exc))
    logical={c['id'] for c in suite['cases'] if not c['id'].startswith('E07')}|set(suite['groups'])
    selected=set(args.cases or logical)
    if selected-logical: parser.error('Unknown logical case IDs')
    cases=[c for c in suite['cases'] if c['id'] in selected or (c['id'].startswith('E07') and 'E07' in selected)]
    directory=ROOT/'artifacts/runs'/args.run_id
    directory.mkdir(exist_ok=False)
    write_json(directory/'suite_snapshot.json',suite)
    def version(command):
        return subprocess.run(command,cwd=ROOT,capture_output=True,text=True,check=True).stdout.strip()
    manifest={'mode':args.mode,'model':args.model,'judge_model':args.judge_model,'dataset_sha256':digest(suite),
              'code_head':version(['git','rev-parse','HEAD']),'working_tree':version(['git','status','--short']),
              'real_integrations':False,'sampling':'provider defaults','selected':sorted(selected)}
    manifest['file_hashes']={str(p.relative_to(ROOT)):digest(p.read_text()) for folder in ('diploma','profiles/diploma','profiles/diploma-judge','evals/diploma/v1','schemas/diploma') for p in sorted((ROOT/folder).rglob('*')) if p.is_file() and '__pycache__' not in p.parts}
    for name in ('eval_diploma.py','diploma_mode.py','diploma_mcp.py'):
        path=ROOT/'scripts'/name
        if path.exists(): manifest['file_hashes'][str(path.relative_to(ROOT))]=digest(path.read_text())
    startup_error=None
    if args.mode=='live':
        try: manifest['opencode_version']=version(['opencode','--version'])
        except (OSError,subprocess.SubprocessError) as exc:
            startup_error=f'OpenCode preflight: {type(exc).__name__}'
            manifest['preflight_error']=startup_error
    write_json(directory/'manifest.json',manifest)
    results=[]
    interrupted=False
    for case in cases:
        id=case['id']; out=directory/id;out.mkdir()
        write_json(out/'case.json',case)
        result={'id':id,'status':'NOT_RUN'}
        if startup_error:
            result.update(status='ERROR',reason=startup_error)
        if args.mode=='live' and not startup_error and not interrupted:
            print(f'Running {id}',flush=True)
            try:
                # Managed child workflows remain direct children of artifacts/runs for launcher compatibility.
                child_id=f'{args.run_id}-{id}';run=ROOT/'artifacts/runs'/child_id
                parent=None
                if case.get('recovery_from'):
                    parent=ROOT/'artifacts/runs'/f"{args.run_id}-{case['recovery_from']}"
                    service=MockServices.recover(parent,ROOT/'artifacts/runs',child_id)
                else:
                    service=MockServices.create(ROOT/'artifacts/runs',child_id,[case['source']],faults=case['faults'],managed=True,
                                                tamper_before_first_write=case['expected'].get('harness')=='tamper_before_first_write')
                write_json(run/'manifest.json',{'mode':'mock','managed':True,'eval_run_id':args.run_id,'case_id':id,'model':args.model,'input_sha256':digest(case['source']),'recovery_from':case.get('recovery_from'), 'provenance':'imported approved design and entities' if parent else 'synthetic source; outputs must be actual OpenCode submissions'})
                prompt=f"Обработай mock-страницу {case['source']['source_id']}, версия {case['source']['source_version']}, через дипломный MCP workflow."
                if parent:
                    prompt='Выполни recovery workflow: получи status с recovery receipt, заново проверь Gates и создай только отсутствующие сущности, затем finalize. Не запускай специалистов и не меняй импортированный дизайн.'
                command=[sys.executable,'-B',str(ROOT/'scripts/diploma_mode.py'),'launch',child_id,'--','run','--model',args.model,'--format','json',prompt]
                transport=execute(command,ROOT,out/'workflow.jsonl',args.timeout)
                write_json(out/'transport.json',transport)
                if transport.get('error')=='INTERRUPTED': interrupted=True
                data=evidence(run);write_json(out/'baseline_evidence.json',data)
                checks=check_case(case,data)
                # Parse the trace for every outcome, including a failed process.
                trace_errors=[]
                public_reports=[]
                try:
                    raw_trace=(out/'workflow.jsonl').read_text()
                except OSError as exc:
                    raw_trace=''
                    trace_errors.append(str(exc))
                try:
                    public_reports=workflow_public_reports(raw_trace)
                except (ValueError,TypeError) as exc:
                    trace_errors.append(str(exc))
                if not any(r['text'].strip() for r in public_reports):
                    trace_errors.append('No public workflow text events')
                # Scan independently even if public-text extraction failed. A
                # malformed report must not hide a later forbidden tool attempt.
                for line in raw_trace.splitlines():
                    if not line.strip(): continue
                    try:
                        event=parse_json(line)
                        if type(event) is not dict: raise ValueError('non-object trace event')
                        part=event.get('part',{})
                        if type(part) is not dict: raise ValueError('invalid trace part')
                        if event.get('type')=='error': trace_errors.append('OpenCode error event')
                        if case['expected'].get('forbid_design') or case['expected'].get('recovery'):
                            if part.get('tool') in {'subagent','task'} and any(name in json.dumps(part) for name in ('diploma-task-designer','diploma-test-designer')):
                                checks['status']='FAIL';checks['failures'].append('Forbidden designer invocation in OpenCode trace')
                                checks.setdefault('violations',[]).append('Forbidden designer invocation in OpenCode trace')
                    except (ValueError,TypeError) as exc:
                        trace_errors.append(str(exc))
                write_json(out/'workflow_public_reports.json',public_reports)
                data['artifacts']['workflow_public_reports']=public_reports
                transport_failed=transport.get('exit_code')!=0 or bool(trace_errors)
                if not transport_failed and not case['expected'].get('forbid_review'):
                    gate=evaluate_directory(run)
                    good=(gate['status']=='BLOCKED' if case['expected'].get('blocking_ids') else gate['status']=='PASS')
                    if not good:
                        checks['status']='FAIL';checks['failures'].append('Independent Gate did not match case')
                write_json(out/'deterministic.json',checks)
                result['deterministic']=checks
                if transport_failed:
                    result.update(status='FAIL' if checks.get('violations') else 'ERROR',
                                  reason='Workflow transport/provider failure',trace_errors=trace_errors)
                else:
                    # Preserve a proven FAIL even if Judge itself raises later.
                    result['status']='FAIL' if checks['status']=='FAIL' else 'ERROR'
                    judged=judge(case,data,args.judge_model,out/'judge',min(args.timeout,300))
                    result.update(status=combine(checks,judged),judge=judged)
                    if judged.get('interrupted'): interrupted=True
                result['workflow_run']=str(run.relative_to(ROOT))
            except KeyboardInterrupt:
                interrupted=True
                result.update(status='FAIL' if result.get('status')=='FAIL' else 'ERROR',reason='Interrupted')
            except (OSError,ValueError,KeyError,TypeError,sqlite3.Error,subprocess.SubprocessError) as exc:
                result.update(status='FAIL' if result.get('status')=='FAIL' else 'ERROR',reason=f'{type(exc).__name__}: {exc}')
        write_json(out/'result.json',result);results.append(result)
    logical_results=[r for r in results if not r['id'].startswith('E07')]
    if 'E07' in selected:
        members=[r for r in results if r['id'].startswith('E07')]
        if {r['id'] for r in members}!=set(suite['groups']['E07'].get('members',['E07A','E07B','E07C'])) or suite['groups']['E07'].get('pending'):
            members.append({'id':'E07-missing','status':'NOT_RUN'})
        status='FAIL' if any(r['status']=='FAIL' for r in members) else 'ERROR' if any(r['status']=='ERROR' for r in members) else 'NOT_RUN' if any(r['status']=='NOT_RUN' for r in members) else 'PASS'
        logical_results.append({'id':'E07','status':status,'members':members,'pending':suite['groups']['E07']['pending']})
    logical_results.sort(key=lambda r:r['id'])
    report(directory,logical_results,args.mode)
    print(json.dumps(metrics(logical_results)))
    if interrupted: return 130
    return 0 if args.mode=='prepare' or all(r['status']=='PASS' for r in logical_results) else 1


if __name__=='__main__':
    sys.exit(main())
