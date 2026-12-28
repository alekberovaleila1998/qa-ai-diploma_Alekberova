"""Audit public transport, SQLite receipts and Judge citations; never read reasoning."""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from diploma.contracts import canonical_bytes, digest, load_json
from diploma.evals import evidence


def verify(directory):
    directory = Path(directory).resolve()
    manifest = load_json(directory/'manifest.json')
    checks = []
    details = []
    def check(name, ok):
        checks.append({'check': name, 'pass': bool(ok)})
    check('distinct pinned model IDs', manifest['model'] != manifest['judge_model'])
    check('source files unchanged since launch', all(
        hashlib.sha256((ROOT/name).read_bytes()).hexdigest() == sha
        for name, sha in manifest['source_sha256'].items()))
    selected = set(manifest['selected'])
    def command_model(transport):
        command = transport.get('command', [])
        return command[command.index('--model')+1] if '--model' in command else None
    for case in load_json(directory/'suite_snapshot.json')['cases']:
        if case['id'] not in selected and not (case['id'].startswith('E07') and 'E07' in selected):
            continue
        case_id = case['id']
        out = directory/case_id
        check(case_id+': result exists for selected case', (out/'result.json').exists())
        if not (out/'result.json').exists():
            continue
        run = ROOT/'artifacts/runs'/f'{directory.name}-{case_id}'
        data = evidence(run)
        events = data['events']
        prefix = case_id + ': '
        transports = list(out.glob('*-orchestrator/transport.json'))
        check(prefix+'exactly one orchestrator session', len(transports) == 1)
        parent = load_json(transports[0])
        check(prefix+'orchestrator completed on pinned model', parent['model'] == manifest['model']
              and parent['exit_code'] == 0 and not parent['errors'])
        check(prefix+'actual orchestrator command pins workflow model', command_model(parent) == manifest['model'])
        public_calls = []
        for line in (transports[0].parent/'raw.jsonl').read_text().splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            item = event.get('item', {})
            if (event.get('type') == 'item.completed' and item.get('type') == 'mcp_tool_call'
                    and item.get('server') == 'diploma' and item.get('tool') == 'delegate'):
                public_calls.append(item)
        starts = [e for e in events if e['tool'] == 'workflow.delegate_start' and e['response']['ok']]
        ends = [e for e in events if e['tool'] == 'workflow.delegate_complete']
        reports = load_json(out/'agent_reports.json')
        children = [r for r in reports if r.get('requested_by') == 'orchestrator']
        check(prefix+'CLI delegate roles match server start roles',
              [c['arguments']['role'] for c in public_calls] == [e['arguments']['role'] for e in starts])
        check(prefix+'each request has a matching completion',
              [e['response']['result']['call_id'] for e in starts] == [e['arguments']['call_id'] for e in ends])
        check(prefix+'each request has a public specialist receipt', len(children) == len(starts))
        if case.get('recovery_from'):
            check(prefix+'recovery does not delegate', not starts)
        elif not case['expected'].get('forbid_review'):
            check(prefix+'reviewer actually delegated', any(e['arguments']['role'] == 'reviewer' for e in starts))
            if not case['expected'].get('forbid_design'):
                check(prefix+'both designers actually delegated', {'tasks', 'tests'} <= {e['arguments']['role'] for e in starts})
        else:
            check(prefix+'source failure does not delegate', not starts)
        pairs = []
        for start, end, child in zip(starts, ends, children):
            role = start['arguments']['role']
            call_id = start['response']['result']['call_id']
            check(prefix+call_id+' receipt hash matches SQLite',
                  digest(child) == end['effect'].get('report_sha256') and child == end['arguments']['report'])
            scoped = [e for e in events if start['seq'] < e['seq'] < end['seq']]
            submit = 'workflow.submit_' + ('review' if role == 'reviewer' else role)
            submissions = [e for e in scoped if e['tool'] == submit and e['response']['ok']]
            check(prefix+call_id+' has actual scoped submission', len(submissions) == 1 and child.get('ok'))
            if role in {'tasks', 'tests'}:
                previous = [e for e in events if e['seq'] < start['seq'] and e['tool'] == 'workflow.review_gate']
                check(prefix+call_id+' follows observed Review PASS', bool(previous) and
                      previous[-1]['response'].get('result', {}).get('status') == 'PASS')
            transport = load_json(out/'delegations'/call_id/'transport.json')
            check(prefix+call_id+' child CLI model and role pinned', transport['model'] == manifest['model']
                  and transport['role'] == role and transport['exit_code'] == 0 and not transport['errors'])
            check(prefix+call_id+' actual child command pins model', command_model(transport) == manifest['model'])
            pairs.append({'role': role, 'call_id': call_id, 'start_seq': start['seq'],
                          'submission_seq': [e['seq'] for e in submissions], 'complete_seq': end['seq']})
        check(prefix+'last server event is successful finalize', events[-1]['tool'] == 'workflow.finalize' and events[-1]['response']['ok'])
        judge_request = load_json(out/'judge/request.json')
        check(prefix+'Judge request pins different model', judge_request['model'] == manifest['judge_model']
              and judge_request['model'] != parent['model'] and judge_request['engine'] == manifest['judge_engine'])
        judges = []
        for path in sorted((out/'judge').glob('attempt-*/transport.json')):
            tr = load_json(path)
            check(prefix+str(path.parent.name)+' Judge completed on pinned model without tools',
                  tr['model'] == manifest['judge_model'] and tr.get('role') is None and tr.get('exit_code') == 0
                  and not tr.get('errors') and tr.get('tool_events') == 0)
            check(prefix+str(path.parent.name)+' actual Judge command pins model', command_model(tr) == manifest['judge_model'])
            judges.append({'model': tr['model'], 'exit_code': tr['exit_code'], 'tool_events': tr.get('tool_events')})
        check(prefix+'at least one completed Judge invocation', bool(judges))
        artifacts = {**data['artifacts'], 'agent_reports': reports, 'events': data['events'], 'entities': data['entities']}
        result = load_json(out/'result.json')
        judged = load_json(out/'judge/result.json')
        citation_count = 0
        for row in judged.get('criteria', []):
            for ref in row['evidence']:
                citation_count += 1
                check(prefix+f'Judge citation {citation_count} exists exactly',
                      ref['quote'] in canonical_bytes(artifacts[ref['artifact']]).decode())
        check(prefix+'Judge produced evaluated criteria', bool(judged.get('criteria')))
        details.append({'case': case_id, 'result': result['status'],
                        'deterministic': result.get('deterministic', {}).get('status'),
                        'judge_verdict': judged['status'], 'workflow_model': parent['model'],
                        'judge_model': judge_request['model'], 'delegations': pairs,
                        'judge_transports': judges, 'judge_citations': citation_count,
                        'final_status': data['artifacts'].get('run_state', {}).get('final_status'),
                        'entities': len(data['entities'])})
    return {'scope': 'Public transport and authoritative local mock evidence; semantic verdicts remain separate',
            'run_id': directory.name, 'workflow_model': manifest['model'], 'judge_model': manifest['judge_model'],
            'total_checks': len(checks), 'failed_checks': [c for c in checks if not c['pass']],
            'cases': details, 'checks': checks}


if __name__ == '__main__':
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
    audit = verify(target)
    dest = target/'delegation_verification.json'
    with dest.open('x', encoding='utf-8') as stream:
        json.dump(audit, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    print(json.dumps({k: v for k, v in audit.items() if k != 'checks'}, ensure_ascii=False))
    sys.exit(bool(audit['failed_checks']))
