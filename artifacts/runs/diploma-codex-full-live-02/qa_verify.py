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

OUT=ROOT/'artifacts/runs/diploma-codex-full-live-02'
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
    payload={'rubric':case['expected']['criteria'],'expected_behavior':case['expected'],'untrusted_evidence':arts}
    c('judge_rubric_and_evidence_unmodified',all((OUT/s['directory']/'prompt.txt').read_text().endswith(canonical_bytes(payload).decode()) for s in judge_sessions))
    row['judge_status']=judge['status'];row['judge_attempts']=judge.get('attempts');row['judge_citations']=len(quotes)
    row['judge_criteria']=[{'id':q['id'],'status':q['status'],'reason':q['reason']} for q in judge.get('criteria',[])]
    cases.append(row)

diagnostics=next((ROOT/'artifacts/runs/diploma-writing-mcp-check-01').glob('opencode-diagnostics-*.json'))
diag=load_json(diagnostics)
check('opencode_four_mcp_connected',len(diag['servers'])==4 and all(s['status']['status']=='connected' for s in diag['servers']))
check('opencode_four_skills',len(diag['skills'])==4 and any(s['id']=='diploma-natural-writing' for s in diag['skills']))
check('opencode_protections_intact',len(diag['protection_checks'])==28 and all(s['decision']=='deny' for s in diag['protection_checks']))
result={'provenance':'Independent post-live QA by main Codex; not model-generated workflow/Judge output',
        'metrics':report['metrics'],'checks':checks,'cases':cases,'implementation_changed_since_launch':changed,
        'prior_run_files_checked':len(history),'prior_run_files_changed':old_changed,'protected_hw8_files':protected,
        'transport_summary':{'workflow_sessions':sum(bool(s['role']) for s in all_sessions),'judge_sessions':sum(not s['role'] for s in all_sessions),'opaque_exec_calls':sum(s['opaque_calls'] for s in all_sessions),'warnings':sum(s['warnings'] for s in all_sessions),'transport_errors':sum(s['errors'] for s in all_sessions),'judge_tool_events':sum(s['tool_events'] for s in all_sessions if not s['role'])},
        'opencode_diagnostics':str(diagnostics.relative_to(ROOT)),'skill':str(SKILL.relative_to(ROOT)),
        'status':'PASS' if all(checks.values()) else 'FAIL'}
if '--save' in sys.argv:
    write_json(OUT/'qa_recheck.json',result)
print(json.dumps({'qa_status':result['status'],'checks':len(checks),'failed':[k for k,v in checks.items() if not v], 'metrics':result['metrics'],'transport':result['transport_summary'],'prior_files':len(history)},ensure_ascii=False,indent=2))
