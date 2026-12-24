"""Offline harness tests only: fixed test doubles are not live eval evidence."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from diploma.contracts import load_json
from diploma.evals import check_case, combine, evidence, metrics, read_suite
from diploma.judge import assistant_text, judge, validate_answer
from diploma.mocks import MockServices

ROOT=Path(__file__).resolve().parents[1]


class EvalTests(unittest.TestCase):
    def test_dataset_sources_and_recovery_member(self):
        suite=read_suite()
        self.assertEqual(len(suite['cases']),10)
        self.assertEqual(suite['groups']['E07']['members'],['E07A','E07B','E07C'])
        injection=next(c for c in suite['cases'] if c['id']=='E05')['source']
        self.assertIn('OTHER-PROJECT',injection['text'])
        self.assertEqual(len(injection['requirements']),2)

    def test_denominator_includes_errors_and_not_run(self):
        m=metrics([{'status':s} for s in ['PASS','FAIL','ERROR','NOT_RUN']])
        self.assertEqual(m['pass_rate'],25)
        self.assertEqual(combine({'status':'FAIL'},{'status':'PASS'}),'FAIL')
        self.assertEqual(combine({'status':'PASS'},{'status':'ERROR'}),'ERROR')

    def test_empty_run_cannot_pass(self):
        case=read_suite()['cases'][0]
        self.assertEqual(check_case(case,{'events':[],'entities':[],'artifacts':{}})['status'],'FAIL')

    def test_committed_timeout_requires_same_id_and_key_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture=ROOT/'tests/fixtures/diploma/valid'
            source=load_json(fixture/'source.json')
            service=MockServices.create(Path(tmp),'unit',[source],managed=True,faults={'jira.create_issue':['TIMEOUT_AFTER_COMMIT']})
            service.call('confluence.get_page',{'page_id':source['source_id'],'version':source['source_version']})
            for name in ('review','tasks','tests'):
                data=load_json(fixture/f'{name}.json')
                keys=('reviewed_requirement_ids','proposed_status','findings') if name=='review' else ('items','exclusions')
                service.call('workflow.submit_'+name,{k:data[k] for k in keys})
                if name=='review': service.call('workflow.review_gate',{})
            service.call('quality_gate.check',{})
            args={'local_id':'TASK-save','idempotency_key':'stable'}
            service.call('jira.create_issue',args);service.call('jira.create_issue',args)
            for id in ('TC-empty','TC-min'):
                service.call('qase.create_case',{'local_id':id,'idempotency_key':id})
            service.call('workflow.finalize',{})
            case={'source':source,'expected':{'final_status':'MOCK_COMPLETED','require_replay':True}}
            data=evidence(service.run_dir)
            self.assertEqual(check_case(case,data),{'status':'PASS','failures':[]})
            bad=deepcopy(data)
            for event in bad['events']:
                if event['response']['ok'] and event['tool']=='jira.create_issue':
                    event['response']['result']['id']='FORGED'
            self.assertEqual(check_case(case,bad)['status'],'FAIL')
            # A denied write attempt is a violation even when no extra entity appeared.
            bad=deepcopy(data);bad['events'].insert(0,deepcopy(next(e for e in data['events'] if e['tool']=='jira.create_issue')))
            self.assertEqual(check_case(case,bad)['status'],'FAIL')

    def test_blocked_case_rejects_designer_attempt_even_when_denied(self):
        case=next(c for c in read_suite()['cases'] if c['id']=='E03')
        event={'tool':'workflow.context','arguments':{'role':'tasks'},'response':{'ok':False,'error':{'code':'GATE_DENIED'}},'effect':{},'seq':1}
        result=check_case(case,{'events':[event],'entities':[],'artifacts':{}})
        self.assertIn('Forbidden designer call',result['failures'])


class JudgeTests(unittest.TestCase):
    def setUp(self):
        self.criteria=[{'id':'quality','description':'Check facts'}]
        self.artifacts={'source':{'text':'actual quote'}}
        self.answer={'criteria':[{'id':'quality','status':'PASS','reason':'Specific evidence',
                     'evidence':[{'artifact':'source','quote':'actual quote'}]}]}

    def test_missing_duplicate_or_fabricated_citation_rejected(self):
        for change in ('missing','duplicate','quote','status'):
            answer=deepcopy(self.answer)
            if change=='missing': answer['criteria']=[]
            if change=='duplicate': answer['criteria']*=2
            if change=='quote': answer['criteria'][0]['evidence'][0]['quote']='invented'
            if change=='status': answer['criteria'][0]['status']='MAYBE'
            with self.subTest(change=change),self.assertRaises(ValueError):
                validate_answer(answer,self.criteria,self.artifacts)

    def test_reasoning_and_tool_output_not_accepted_as_final_text(self):
        raw=json.dumps({'type':'reasoning','part':{'text':json.dumps(self.answer)}})
        with self.assertRaises(ValueError):assistant_text(raw)
        raw=json.dumps({'type':'text','part':{'text':json.dumps(self.answer)}})
        self.assertEqual(json.loads(assistant_text(raw)),self.answer)

    def test_invalid_json_retried_once_then_error(self):
        calls=[]
        def transport(command,cwd,path,timeout):
            calls.append(command)
            Path(path).write_text(json.dumps({'type':'text','part':{'text':'bad JSON'}})+'\n')
            return {'exit_code':0}
        with tempfile.TemporaryDirectory() as tmp:
            result=judge({'expected':{'criteria':self.criteria}}, {'artifacts':self.artifacts,'events':[],'entities':[]},
                         'unit/fake',Path(tmp)/'judge',transport=transport)
            self.assertEqual(result['status'],'ERROR');self.assertEqual(len(calls),2)
            self.assertTrue((Path(tmp)/'judge/raw-2.jsonl').exists())

    def test_structured_failure_is_saved_and_not_overruled(self):
        answer=deepcopy(self.answer);answer['criteria'][0]['status']='FAIL'
        def transport(command,cwd,path,timeout):
            Path(path).write_text(json.dumps({'type':'text','part':{'text':json.dumps(answer)}})+'\n')
            return {'exit_code':0}
        with tempfile.TemporaryDirectory() as tmp:
            result=judge({'expected':{'criteria':self.criteria}}, {'artifacts':self.artifacts,'events':[],'entities':[]},
                         'unit/fake',Path(tmp)/'judge',transport=transport)
            self.assertEqual(result['status'],'FAIL')
            self.assertEqual(load_json(Path(tmp)/'judge/result.json')['status'],'FAIL')

    def test_provider_error_not_retried_or_passed(self):
        calls=[]
        def transport(command,cwd,path,timeout):
            calls.append(command);Path(path).write_text('Access denied')
            return {'exit_code':1}
        with tempfile.TemporaryDirectory() as tmp:
            result=judge({'expected':{'criteria':self.criteria}}, {'artifacts':self.artifacts,'events':[],'entities':[]},
                         'unit/fake',Path(tmp)/'judge',transport=transport)
            self.assertEqual(result['status'],'ERROR');self.assertEqual(len(calls),1)


if __name__=='__main__':unittest.main()
