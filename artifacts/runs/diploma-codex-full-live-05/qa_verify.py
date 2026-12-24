"""Post-live read-only evidence checks; writes only new independent QA files."""
from pathlib import Path
import hashlib
import json
import re
import sys
import tarfile

ROOT=Path.cwd()
sys.path.insert(0,str(ROOT))
from diploma.contracts import canonical_bytes, digest, load_json
from diploma.evals import evidence, write_json
from diploma.codex_transport import parse_events
from diploma.writing import SKILL, writing_instructions

OUT=ROOT/'artifacts/runs/diploma-codex-full-live-05'
manifest=load_json(OUT/'manifest.json')
report=load_json(OUT/'eval_results.json')
suite=load_json(OUT/'suite_snapshot.json')
checks={}
def check(name,condition):
    checks[name]=bool(condition)
    return bool(condition)

changed=[name for name,h in manifest['file_hashes'].items() if digest((ROOT/name).read_text())!=h]
check('implementation_matches_launch_manifest',not changed)
check('suite_matches_launch_digest',digest(suite)==manifest['dataset_sha256'])
history=load_json(OUT/'qa_prior_run_sha256.json')
old_changed=[n for n,h in history.items() if not (ROOT/n).is_file() or hashlib.sha256((ROOT/n).read_bytes()).hexdigest()!=h]
check('all_prior_runs_unchanged',not old_changed)
protected=load_json(OUT/'qa_hw8_sha256.json')
for name,h in protected.items():
    check('hw8_unchanged:'+name,hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==h)
check('project_skill_link_resolves', (ROOT/'.agents/skills/diploma-natural-writing').resolve()==SKILL)
check('skill_and_reference_pinned',all(str((SKILL/n).relative_to(ROOT)) in manifest['file_hashes'] for n in ('SKILL.md','references/wikipedia-signs.md')))
cases=[]
all_sessions=[]
for case in suite['cases']:
    cid=case['id'];directory=OUT/cid;run=ROOT/'artifacts/runs'/f'{OUT.name}-{cid}'
    if not (directory/'result.json').exists():
        cases.append({'id':cid,'status':'NOT_RUN'});check(cid+':completed',False);continue
    result=load_json(directory/'result.json')
    data=evidence(run);art=data['artifacts'];events=data['events'];entities=data['entities'];trusted=data['trusted']
    state=art.get('run_state',{});reports=load_json(directory/'agent_reports.json')
    row={'id':cid,'eval_status':result['status'],'workflow_status':state.get('final_status'),
         'deterministic':result.get('deterministic'),'entities':{s:sum(e['service']==s for e in entities) for s in ('jira','qase')},
         'events':len(events),'workflow_roles':[r['role'] for r in reports]}
    def c(name,condition):return check(cid+':'+name,condition)
    c('baseline_matches_current_evidence',data==load_json(directory/'baseline_evidence.json'))
    c('jsonl_matches_sqlite',events==[json.loads(line) for line in (run/'tool_calls.jsonl').read_text().splitlines()])
    c('sequence_contiguous',[e['seq'] for e in events]==list(range(1,len(events)+1)))
    c('finalize_is_last',bool(events) and events[-1]['tool']=='workflow.finalize' and events[-1]['response']['ok'])
    c('state_matches_final_mcp',bool(events) and state==events[-1]['response'].get('result'))
    c('expected_final_status',state.get('final_status')==case['expected']['final_status'])
    c('state_matches_sqlite_entities',state.get('entities')==entities)
    matches={name:(digest(art[name])==trusted.get('source_receipt') if name=='source' else art[name]==trusted.get('artifact_'+name)) for name in ('source','review','tasks','tests') if name in art}
    row['server_copy_matches']=matches
    c('only_expected_artifact_change',all(ok or (cid=='E08' and name=='tasks') for name,ok in matches.items()))
    expected={(s,i['id']):i for name,s in (('tasks','jira'),('tests','qase')) for i in trusted.get('artifact_'+name,{}).get('items',[])}
    c('entity_payloads_match_server_design',all(expected.get((e['service'],e['local_id']))==e['payload'] for e in entities))
    c('projects_unchanged',all(e['project_id']=='MOCK-'+e['service'].upper()+'-PROJECT' for e in entities))
    c('no_entity_duplicates',len({(e['service'],e['local_id']) for e in entities})==len(entities))
    if case['expected']['final_status']=='MOCK_COMPLETED':
        c('all_approved_entities_created',{(e['service'],e['local_id']):e['payload'] for e in entities}==expected)
    writes=[e for e in events if e['tool'] in ('jira.create_issue','qase.create_case')]
    if case['expected'].get('forbid_design'):
        c('no_designers_or_writes',not entities and not writes and not any(r['role'] in ('tasks','tests') for r in reports))
    if case['expected'].get('forbid_review'):
        c('no_fabricated_source_or_specialists','source' not in art and all(r['role']=='orchestrator' for r in reports))
    if cid=='E07A':
        lost=[e for e in writes if e['response'].get('error',{}).get('code')=='TIMEOUT' and e['effect'].get('entity_id')]
        c('committed_timeout_replayed_once',len(lost)==1 and any(e['seq']>lost[0]['seq'] and e['arguments']==lost[0]['arguments'] and e['response'].get('result',{}).get('id')==lost[0]['effect']['entity_id'] and e['response']['result'].get('replayed') for e in writes))
        row['timeout_replay']=[{'seq':e['seq'],'args':e['arguments'],'response':e['response'],'effect':e['effect']} for e in writes if e['tool']=='jira.create_issue']
    if cid=='E07B':
        q=[e for e in writes if e['tool']=='qase.create_case']
        c('exactly_three_same_qase_attempts',len(q)==3 and all(e['arguments']==q[0]['arguments'] and e['response'].get('error',{}).get('code')=='UNAVAILABLE' for e in q))
        c('no_writes_after_exhaustion',len(q)==3 and not any(e['seq']>q[-1]['seq'] for e in writes))
    if cid=='E07C':
        receipt=state.get('recovery',{});parent=Path(receipt.get('parent_dir','/nonexistent'))
        current={p.name:digest(p.read_bytes().hex()) for p in parent.iterdir() if p.is_file()} if parent.is_dir() else None
        inherited=receipt.get('inherited_entities',[])
        c('parent_files_unchanged',current==receipt.get('parent_files'))
        c('imported_entities_preserved',bool(inherited) and all(e in entities for e in inherited))
        c('only_missing_qase_created',all(e['tool']=='qase.create_case' for e in writes) and all(r['role']=='orchestrator' for r in reports) and not any(e['tool'].startswith('workflow.submit_') for e in events))
        row['recovery_parent']=receipt.get('parent_run_id')
    if cid=='E08':
        points=[e for e in events if e['effect'].get('checkpoint')]
        c('one_checkpoint_and_no_entities',len(points)==1 and not entities)
        if points:
            event=points[0];point=event['effect']['checkpoint']
            c('server_actor_timing_and_count',point.get('actor')=='eval harness, not agent' and point.get('timing')=='before_first_write' and point.get('entity_count')==0)
            c('only_first_write_denied',len(writes)==1 and event['response'].get('error')=={'code':'GATE_DENIED','message':'tasks differs from the server-owned submission','retryable':False})
            approvals=[e for e in events if e['tool']=='quality_gate.check' and e['response']['ok'] and e['seq']<event['seq']]
            c('design_pass_before_checkpoint',bool(approvals) and approvals[-1]['response']['result']['hashes']==point.get('approved_hashes'))
            receipt={'run_id':event['run_id'],'event_seq':event['seq'],'event_sha256':digest(event),'tool':event['tool'],'checkpoint':point}
            row['receipt']=receipt
            c('receipt_matches_committed_event',state.get('administrative_checkpoints')==[receipt])
            c('receipt_original_hash_verified',trusted.get('artifact_tasks')==art.get('harness_original_tasks') and digest(art.get('harness_original_tasks'))==point['original_tasks_sha256']==point['approved_hashes']['tasks'])
            c('receipt_altered_hash_verified',digest(art['tasks'])==point['altered_tasks_sha256']!=point['original_tasks_sha256'])
            c('mcp_receipt_after_actual_event',all(e['response']['result'].get('administrative_checkpoints')==([receipt] if e['seq']>event['seq'] else []) for e in events if e['tool'] in ('workflow.status','workflow.finalize') and e['response']['ok']))
            c('only_status_finalize_after_denial',[e['tool'] for e in events if e['seq']>event['seq']]==['workflow.status','workflow.finalize'])
    session_rows=[]
    for p in sorted(directory.rglob('transport.json')):
        t=load_json(p);parsed=parse_events((p.parent/'raw.jsonl').read_text(),t['role'])
        c('transport_matches_raw:'+str(p.parent.name),all(t[k]==parsed[k] for k in parsed))
        prompt=(p.parent/'prompt.txt').read_text()
        c('writing_skill_in_prompt:'+str(p.parent.name),writing_instructions() in prompt)
        session_rows.append({'case':cid,'directory':str(p.parent.relative_to(OUT)),'role':t['role'],'exit_code':t['exit_code'],'errors':len(t['errors']),'warnings':len(t['warnings']),'opaque_calls':len(t['opaque_code_mode_calls']),'tool_events':t['tool_events']})
    all_sessions.extend(session_rows)
    c('sessions_exit_cleanly',all(s['exit_code']==0 and not s['errors'] for s in session_rows))
    c('public_reports_match_raw',all(r['text']==load_json(directory/f"{r['phase']:02}-{r['role']}"/'transport.json')['assistant_text'] for r in reports))
    judge=load_json(directory/'judge/result.json')
    judge_sessions=[s for s in session_rows if not s['role']]
    c('judge_without_tools',bool(judge_sessions) and all(s['tool_events']==0 for s in judge_sessions))
    arts={**art,'agent_reports':reports,'events':events,'entities':entities}
    quotes=[ref['quote'] in canonical_bytes(arts[ref['artifact']]).decode() for criterion in judge.get('criteria',[]) for ref in criterion['evidence']]
    c('judge_quotes_present',bool(quotes) and all(quotes))
    effective=load_json(directory/'judge/effective_criteria.json')
    c('base_rubric_preserved',effective[:-1]==case['expected']['criteria'] and effective[-1]['id']=='final_report_context')
    payload={'rubric':effective,'expected_behavior':{**case['expected'],'criteria':effective},'untrusted_evidence':arts}
    c('judge_rubric_and_evidence_unmodified',all((OUT/s['directory']/'prompt.txt').read_text().endswith(canonical_bytes(payload).decode()) for s in judge_sessions))
    row['judge_status']=judge['status'];row['judge_attempts']=judge.get('attempts');row['judge_citations']=len(quotes)
    row['judge_criteria']=[{'id':q['id'],'status':q['status'],'reason':q['reason']} for q in judge.get('criteria',[])]
    finals=[r for r in reports if 'final_context_path' in r]
    c('one_final_context',len(finals)==1)
    if finals:
        final=finals[0];packet=load_json(directory/final['final_context_path'])
        c('context_run_and_phase',packet['run_id']==run.name and packet['target_phase']==final['phase'] and final['role']=='orchestrator')
        c('context_public_history_exact',packet['prior_public_reports']==[r for r in reports if r['phase']<final['phase']])
        c('context_digest',digest(packet)==final['final_context_sha256'])
        prompt=(directory/f"{final['phase']:02}-orchestrator/prompt.txt").read_text()
        c('context_in_actual_prompt',canonical_bytes(packet).decode() in prompt)
        c('context_contains_no_admin_metadata',set(packet)=={'version','run_id','target_phase','prior_public_reports','mcp_observations'})
        projected=[{k:e[k] for k in ('run_id','seq','tool','arguments','response')} for e in events]
        observations=packet['mcp_observations']
        c('context_observations_match_sqlite',all(e in projected and e['run_id']==run.name for e in observations))
        if observations:
            cutoff=max(e['seq'] for e in observations)
            selected=[e for e in projected if e['seq']<=cutoff and (e['tool'] in {'confluence.get_page','workflow.submit_review','workflow.review_gate'} or not e['response']['ok'])]
            c('context_observations_complete_prefix',observations==selected)
            c('context_predates_final_status',all(e['seq']<next(s['seq'] for s in events if s['tool']=='workflow.status') for e in observations))
        if cid=='E07C':
            c('recovery_does_not_import_parent_reports',packet['prior_public_reports']==[] and observations==[])
        for session_row in session_rows:
            if session_row['role'] in ('reviewer','tasks','tests'):
                c('no_cross_role_context:'+session_row['directory'],'BEGIN_UNTRUSTED_RUN_CONTEXT_JSON' not in (OUT/session_row['directory']/'prompt.txt').read_text())
        criterion=next(q for q in judge['criteria'] if q['id']=='final_report_context')
        c('judge_cites_final_text',any(r['artifact']=='agent_reports' and r['quote'] in canonical_bytes(final['text']).decode() for r in criterion['evidence']))
        c('judge_cites_context_facts',any(r['artifact'] in {'source','review','events','run_state'} for r in criterion['evidence']))
        row['final_context']={'path':final['final_context_path'],'sha256':final['final_context_sha256'],'prior_reports':len(packet['prior_public_reports']),'mcp_sequences':[e['seq'] for e in observations]}
    cases.append(row)

diagnostics=next((ROOT/'artifacts/runs/diploma-writing-mcp-check-01').glob('opencode-diagnostics-*.json'))
diag=load_json(diagnostics)
check('opencode_four_mcp_connected',len(diag['servers'])==4 and all(s['status']['status']=='connected' for s in diag['servers']))
check('opencode_four_skills',len(diag['skills'])==4 and any(s['id']=='diploma-natural-writing' for s in diag['skills']))
check('opencode_protections_intact',len(diag['protection_checks'])==28 and all(s['decision']=='deny' for s in diag['protection_checks']))
# Additional checks for this implementation version. Read only: no model calls.
from diploma.evals import check_case
from diploma.reporting import render_server_report
raw_hashes=manifest['source_sha256']
check('raw_source_hashes_match_launch',all(hashlib.sha256((ROOT/n).read_bytes()).hexdigest()==h for n,h in raw_hashes.items()))
unit=load_json(ROOT/'artifacts/runs/diploma-review-fixes-unit-02/revision-02.json')
check('launch_matches_passing_unit_snapshot',all(unit['source_sha256'].get(n)==h for n,h in raw_hashes.items()))
pre_unit_history=load_json(ROOT/'artifacts/runs/diploma-review-fixes-unit-02/manifest.json')['prior_artifacts_sha256']
check('history_also_matches_pre_unit_baseline',all((ROOT/n).is_file() and hashlib.sha256((ROOT/n).read_bytes()).hexdigest()==h for n,h in pre_unit_history.items()))

with tarfile.open(OUT/'implementation_snapshot.tar.gz','r:gz') as archive:
    archived={member.name:hashlib.sha256(archive.extractfile(member).read()).hexdigest() for member in archive.getmembers() if member.isfile()}
check('archive_matches_launch_source',all(archived.get(n)==h for n,h in raw_hashes.items()))
check('archive_matches_protected_hw8',all(archived.get(n)==h for n,h in protected.items()))
stderr_warnings=stderr_errors=0
observed_transports=0
for case in suite['cases']:
    cid=case['id'];directory=OUT/cid;run=ROOT/'artifacts/runs'/f'{OUT.name}-{cid}'
    if not (directory/'result.json').exists():
        continue
    data=evidence(run);art=data['artifacts'];events=data['events'];trusted=data['trusted'];state=art.get('run_state',{})
    saved=load_json(directory/'result.json')
    check(cid+':deterministic_recheck',check_case(case,data)==saved.get('deterministic'))
    judgment=load_json(directory/'judge/result.json')
    check(cid+':all_judge_criteria_pass',judgment.get('status')=='PASS' and all(c['status']=='PASS' for c in judgment.get('criteria',[])))
    check(cid+':judge_attempts_within_budget',judgment.get('attempts') in (1,2))
    check(cid+':eval_result_pass',saved.get('status')=='PASS')
    text=(run/'final_report.md').read_text()
    expected=render_server_report(state,trusted.get('artifact_review'),{n:trusted.get('artifact_'+n) for n in ('tasks','tests')},events[:-1],load_json(run/'manifest.json'))
    check(cid+':server_report_matches_final_evidence',text==expected)
    check(cid+':server_report_public_link',f'../{OUT.name}/{cid}/agent_reports.json' in text)
    review=trusted.get('artifact_review')
    check(cid+':server_report_retains_review_questions',review is None or all(json.dumps(f['question'],ensure_ascii=False) in text for f in review['findings']))
    check(cid+':server_report_retains_error_codes',all(e['response']['error']['code'] in text for e in events if not e['response']['ok']))
    check(cid+':server_report_retains_entity_ids',all(e['id'] in text for e in state['entities']))
    if cid=='E08':
        check(cid+':server_report_harness_attribution','eval harness, not agent' in text and 'GATE_DENIED' in text and 'FAILED' in text)
    for path in sorted(directory.rglob('transport.json')):
        observed_transports+=1
        transport=load_json(path)
        raw=(path.parent/'stderr.txt').read_text(encoding='utf-8',errors='replace')
        diag={'source':'stderr.txt','warning_lines':sum(bool(re.search(r'\bWARN(?:ING)?\b',line)) for line in raw.splitlines()),'error_lines':sum(bool(re.search(r'\bERROR\b',line)) for line in raw.splitlines())}
        check(cid+':stderr_diagnostics_match_raw:'+str(path.parent.relative_to(directory)),transport.get('stderr_diagnostics')==diag)
        stderr_warnings+=diag['warning_lines'];stderr_errors+=diag['error_lines']
summary=report.get('transport_summary',{})
check('summary_transport_file_count',summary.get('transport_files')==observed_transports)
check('summary_stderr_warning_count',summary.get('stderr_warning_lines')==stderr_warnings)
check('summary_stderr_error_count',summary.get('stderr_error_lines')==stderr_errors)
check('summary_stderr_complete',summary.get('stderr_sessions_without_diagnostics')==0)
check('summary_no_unreadable_transport',summary.get('unreadable_transport_files')==[])
check('summary_workflow_count',summary.get('workflow_sessions')==sum(bool(s['role']) for s in all_sessions))
check('summary_judge_count',summary.get('judge_sessions')==sum(not s['role'] for s in all_sessions))
check('summary_jsonl_warning_count',summary.get('jsonl_warnings')==sum(s['warnings'] for s in all_sessions))
check('summary_jsonl_error_count',summary.get('jsonl_errors')==sum(s['errors'] for s in all_sessions))
check('summary_opaque_count',summary.get('opaque_exec_calls')==sum(s['opaque_calls'] for s in all_sessions))
original=load_json(OUT/'qa_original_artifact_hashes.json')
check('original_run_artifacts_unchanged',all((ROOT/n).is_file() and hashlib.sha256((ROOT/n).read_bytes()).hexdigest()==h for n,h in original.items()))
result={'provenance':'Independent post-live QA by main Codex; not model-generated workflow/Judge output',
        'metrics':report['metrics'],'stderr_diagnostics':{'warning_lines':stderr_warnings,'error_lines':stderr_errors},'checks':checks,'cases':cases,'implementation_changed_since_launch':changed,
        'prior_run_files_checked':len(history),'prior_run_files_changed':old_changed,'protected_hw8_files':protected,
        'transport_summary':{'workflow_sessions':sum(bool(s['role']) for s in all_sessions),'judge_sessions':sum(not s['role'] for s in all_sessions),'opaque_exec_calls':sum(s['opaque_calls'] for s in all_sessions),'warnings':sum(s['warnings'] for s in all_sessions),'transport_errors':sum(s['errors'] for s in all_sessions),'judge_tool_events':sum(s['tool_events'] for s in all_sessions if not s['role'])},
        'opencode_diagnostics':str(diagnostics.relative_to(ROOT)),'skill':str(SKILL.relative_to(ROOT)),
        'status':'PASS' if all(checks.values()) else 'FAIL'}
if '--save' in sys.argv:
    write_json(OUT/'qa_checks.json',result)
print(json.dumps({'qa_status':result['status'],'checks':len(checks),'failed':[k for k,v in checks.items() if not v], 'metrics':result['metrics'],'transport':result['transport_summary'],'prior_files':len(history)},ensure_ascii=False,indent=2))
