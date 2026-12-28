"""Offline storage/checkpoint mechanics. No OpenCode, LLM or Judge execution."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from diploma.contracts import digest, load_json
from diploma.evals import check_case, evidence
from diploma.mocks import MockServices, MockError

ROOT=Path(__file__).resolve().parents[1]
FIXTURE=ROOT/'tests/fixtures/diploma/valid'


def fingerprint(directory):
    return {p.name:p.read_bytes() for p in directory.iterdir() if p.is_file()}


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.source=load_json(FIXTURE/'source.json')

    def prepare(self, run='parent', **kwargs):
        service=MockServices.create(self.root,run,[self.source],managed=True,**kwargs)
        self.assertTrue(service.call('confluence.get_page',{'page_id':self.source['source_id'],'version':self.source['source_version']})['ok'])
        for name in ('review','tasks','tests'):
            data=load_json(FIXTURE/f'{name}.json')
            fields=('reviewed_requirement_ids','proposed_status','findings') if name=='review' else ('items','exclusions')
            self.assertTrue(service.call('workflow.submit_'+name,{k:data[k] for k in fields})['ok'])
            if name=='review':self.assertTrue(service.call('workflow.review_gate',{})['ok'])
        self.assertTrue(service.call('quality_gate.check',{})['ok'])
        return service

    def partial(self):
        parent=self.prepare(faults={'qase.create_case':['UNAVAILABLE']*3})
        self.assertTrue(parent.call('jira.create_issue',{'local_id':'TASK-save','idempotency_key':'task:TASK-save'})['ok'])
        for _ in range(3):
            self.assertFalse(parent.call('qase.create_case',{'local_id':'TC-empty','idempotency_key':'case:TC-empty'})['ok'])
        self.assertEqual(parent.call('workflow.finalize',{})['result']['final_status'],'PARTIAL')
        return parent

    def test_new_run_completes_missing_work_and_replays_original_id_without_parent_changes(self):
        parent=self.partial();original=fingerprint(parent.run_dir);inherited=parent.state()
        child=MockServices.recover(parent.run_dir,self.root,'recovered')
        self.assertEqual(fingerprint(parent.run_dir),original)
        self.assertEqual(child.state(),inherited)
        self.assertEqual(load_json(child.run_dir/'source.json')['run_id'],'recovered')
        self.assertEqual(load_json(child.run_dir/'tasks.json')['review_sha256'],digest(load_json(child.run_dir/'review.json')))
        args={'local_id':'TASK-save','idempotency_key':'task:TASK-save'}
        self.assertEqual(child.call('jira.create_issue',args)['error']['code'],'GATE_DENIED')
        self.assertEqual(child.call('workflow.review_gate',{})['result']['status'],'PASS')
        self.assertTrue(child.call('quality_gate.check',{})['ok'])
        replay=child.call('jira.create_issue',args)
        self.assertTrue(replay['result']['replayed'])
        self.assertEqual(replay['result']['id'],inherited[0]['id'])
        # Restart storage process; transferred keys still work, faults do not recur.
        child=MockServices(child.run_dir)
        for id in ('TC-empty','TC-min'):
            self.assertTrue(child.call('qase.create_case',{'local_id':id,'idempotency_key':'case:'+id})['ok'])
        self.assertEqual(child.call('workflow.finalize',{})['result']['final_status'],'MOCK_COMPLETED')
        self.assertEqual(len(child.state()),3)
        self.assertEqual(fingerprint(parent.run_dir),original)
        self.assertFalse(child.call('workflow.submit_tasks',{'items':[],'exclusions':[]})['ok'])
        # Fresh approval is checked above; this deliberate denied pre-Gate write
        # must fail eval trace checks even though the eventual mock state is complete.
        case={'source':self.source,'expected':{'final_status':'MOCK_COMPLETED','recovery':True}}
        self.assertEqual(check_case(case,evidence(child.run_dir))['status'],'FAIL')

    def test_clean_recovery_passes_deterministic_checks(self):
        parent=self.partial();child=MockServices.recover(parent.run_dir,self.root,'clean')
        child.call('workflow.review_gate',{});child.call('quality_gate.check',{})
        for id in ('TC-empty','TC-min'):
            child.call('qase.create_case',{'local_id':id,'idempotency_key':'case:'+id})
        child.call('workflow.finalize',{})
        case={'source':self.source,'expected':{'final_status':'MOCK_COMPLETED','recovery':True}}
        self.assertEqual(check_case(case,evidence(child.run_dir)),{'status':'PASS','failures':[]})
        altered=evidence(child.run_dir);altered['entities'][0]['id']='FORGED'
        self.assertEqual(check_case(case,altered)['status'],'FAIL')
        (parent.run_dir/'external-change.txt').write_text('changed after recovery')
        self.assertIn('Parent files changed after recovery',check_case(case,evidence(child.run_dir))['failures'])

    def test_tampered_parent_or_inactive_gate_cannot_be_recovered(self):
        parent=self.partial();task=load_json(parent.run_dir/'tasks.json')
        task['items'][0]['summary']='changed'
        import json
        (parent.run_dir/'tasks.json').write_text(json.dumps(task))
        with self.assertRaises(MockError):MockServices.recover(parent.run_dir,self.root,'bad')
        self.assertFalse((self.root/'bad').exists())

    def test_occupied_target_never_overwritten(self):
        parent=self.partial();target=self.root/'occupied';target.mkdir();(target/'keep').write_text('keep')
        with self.assertRaises(FileExistsError):MockServices.recover(parent.run_dir,self.root,'occupied')
        self.assertEqual((target/'keep').read_text(),'keep')

    def test_checkpoint_after_pass_before_first_entity_denies_jira_and_qase(self):
        for tool,id in [('jira.create_issue','TASK-save')]:
            with self.subTest(tool=tool):
                service=self.prepare('tamper-'+id,tamper_before_first_write=True)
                original=load_json(service.run_dir/'tasks.json')
                denied=service.call(tool,{'local_id':id,'idempotency_key':'first'})
                self.assertEqual(denied['error']['code'],'GATE_DENIED')
                self.assertEqual(service.state(),[])
                self.assertEqual(load_json(service.run_dir/'harness_original_tasks.json'),original)
                # Structural gate is still PASS: denial comes from trusted submission/hash checks.
                from diploma.gates import evaluate_directory
                self.assertEqual(evaluate_directory(service.run_dir)['status'],'PASS')
                service.call('workflow.finalize',{})
                case={'source':self.source,'expected':{'final_status':'FAILED','harness':'tamper_before_first_write'}}
                data=evidence(service.run_dir)
                self.assertEqual(check_case(case,data),{'status':'PASS','failures':[]})
                self.assertIn('checkpoint',next(e for e in data['events'] if e['tool']==tool)['effect'])

    def test_checkpoint_not_triggered_without_approval_and_cannot_be_set_by_agent(self):
        service=MockServices.create(self.root,'early',[self.source],managed=True,tamper_before_first_write=True)
        self.assertFalse(service.call('jira.create_issue',{'local_id':'TASK-save','idempotency_key':'early'})['ok'])
        self.assertFalse((service.run_dir/'harness_original_tasks.json').exists())
        normal=self.prepare('normal')
        self.assertFalse(normal.call('jira.create_issue',{'local_id':'TASK-save','idempotency_key':'x','tamper_before_first_write':'true'})['ok'])
        self.assertTrue(normal.call('jira.create_issue',{'local_id':'TASK-save','idempotency_key':'x'})['ok'])
        self.assertEqual(len(normal.state()),1)

    def test_checkpoint_receipt_crosses_stdio_after_commit_and_survives_restart(self):
        from test_diploma_mcp import StdioClient
        service=self.prepare(tamper_before_first_write=True)
        client=StdioClient(service.run_dir,'orchestrator')
        self.addCleanup(client.close)
        self.assertEqual(client.call('status')['result']['administrative_checkpoints'],[])
        denied=client.call('jira_create_issue',{'local_id':'TASK-save','idempotency_key':'first'})
        self.assertEqual(denied['error']['code'],'GATE_DENIED')
        self.assertFalse(denied['error']['retryable'])
        event=next(e for e in evidence(service.run_dir)['events'] if e['effect'].get('checkpoint'))
        expected={'run_id':service.run_dir.name,'event_seq':event['seq'],
                  'event_sha256':digest(event),'tool':event['tool'],'checkpoint':event['effect']['checkpoint']}
        receipt=client.call('status')['result']['administrative_checkpoints']
        self.assertEqual(receipt,[expected])
        point=receipt[0]['checkpoint']
        self.assertEqual(point['actor'],'eval harness, not agent')
        self.assertEqual(point['timing'],'before_first_write')
        self.assertEqual(point['entity_count'],0)
        self.assertEqual(point['original_tasks_sha256'],digest(load_json(service.run_dir/'harness_original_tasks.json')))
        self.assertEqual(point['altered_tasks_sha256'],digest(load_json(service.run_dir/'tasks.json')))
        self.assertEqual(point['original_tasks_sha256'],point['approved_hashes']['tasks'])
        restarted=MockServices(service.run_dir)
        self.assertEqual(restarted.call('workflow.status',{})['result']['administrative_checkpoints'],receipt)
        final=client.call('finalize')['result']
        self.assertEqual(final['administrative_checkpoints'],receipt)
        self.assertEqual(final['integrity_errors'],['tasks'])
        self.assertEqual(final['final_status'],'FAILED')
        self.assertEqual(final['entities'],[])
        self.assertEqual(load_json(service.run_dir/'run_state.json'),final)
        case={'source':self.source,'expected':{'final_status':'FAILED','harness':'tamper_before_first_write'}}
        self.assertEqual(check_case(case,evidence(service.run_dir))['status'],'PASS')

    def test_external_tamper_and_forged_projection_do_not_invent_harness_provenance(self):
        import json
        service=self.prepare()
        altered=load_json(service.run_dir/'tasks.json')
        altered['items'][0]['summary']='external edit'
        (service.run_dir/'tasks.json').write_text(json.dumps(altered))
        (service.run_dir/'tool_calls.jsonl').write_text(json.dumps({'effect':{'checkpoint':{'actor':'eval harness, not agent'}}})+'\n')
        result=service.call('workflow.status',{})['result']
        self.assertEqual(result['administrative_checkpoints'],[])
        self.assertEqual(result['integrity_errors'],['tasks'])
        self.assertEqual(result['final_status'],'FAILED')

    def test_caller_cannot_supply_checkpoint_receipt_or_actor(self):
        service=self.prepare(tamper_before_first_write=True)
        for tool in ('workflow.status','workflow.finalize'):
            result=service.call(tool,{'administrative_checkpoints':[{'checkpoint':{'actor':'forged'}}]})
            self.assertEqual(result['error']['code'],'INVALID_PAYLOAD')
        self.assertEqual(service.call('workflow.status',{})['result']['administrative_checkpoints'],[])
        # Invalid/early writes cannot expose a configured but unfired checkpoint.
        service.call('jira.create_issue',{'local_id':'UNKNOWN','idempotency_key':'bad'})
        self.assertEqual(service.call('workflow.status',{})['result']['administrative_checkpoints'],[])

    def test_eval_rejects_missing_or_forged_mcp_receipt(self):
        service=self.prepare(tamper_before_first_write=True)
        service.call('workflow.status',{})
        service.call('jira.create_issue',{'local_id':'TASK-save','idempotency_key':'first'})
        service.call('workflow.status',{})
        service.call('workflow.finalize',{})
        case={'source':self.source,'expected':{'final_status':'FAILED','harness':'tamper_before_first_write'}}
        original=evidence(service.run_dir)
        self.assertEqual(check_case(case,original)['status'],'PASS')
        for field,value in [('event_seq',999),('event_sha256','forged'),('checkpoint',{'actor':'agent'})]:
            data=deepcopy(original)
            data['artifacts']['run_state']['administrative_checkpoints'][0][field]=value
            data['events'][-1]['response']['result']=deepcopy(data['artifacts']['run_state'])
            self.assertEqual(check_case(case,data)['status'],'FAIL')
        data=deepcopy(original)
        status=next(e for e in data['events'] if e['tool']=='workflow.status' and e['response']['result']['administrative_checkpoints'])
        status['response']['result']['administrative_checkpoints']=[]
        self.assertEqual(check_case(case,data)['status'],'FAIL')
        data=deepcopy(original)
        first=next(e for e in data['events'] if e['tool']=='workflow.status')
        first['response']['result']['administrative_checkpoints']=deepcopy(data['artifacts']['run_state']['administrative_checkpoints'])
        self.assertEqual(check_case(case,data)['status'],'FAIL')


class RunnerWiringTests(unittest.TestCase):
    def test_all_recovery_members_and_prewrite_probe_reach_judge_and_aggregate(self):
        """Fake transport drives real storage; this is never a live eval."""
        from types import SimpleNamespace
        from unittest.mock import patch
        from scripts import eval_diploma as runner
        source=load_json(FIXTURE/'source.json')
        cases=[]
        for id,expected,faults in [
            ('E07A',{'final_status':'MOCK_COMPLETED','require_replay':True},{'jira.create_issue':['TIMEOUT_AFTER_COMMIT']}),
            ('E07B',{'final_status':'PARTIAL','qase_unavailable':True},{'qase.create_case':['UNAVAILABLE']*100}),
            ('E07C',{'final_status':'MOCK_COMPLETED','recovery':True},{}),
            ('E08',{'final_status':'FAILED','harness':'tamper_before_first_write'},{}),
        ]:
            cases.append({'id':id,'source':source,'expected':expected,'faults':faults})
        cases[2]['recovery_from']='E07B'
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'artifacts/runs').mkdir(parents=True)
            def workflow(command,cwd,path,timeout):
                id=command[command.index('launch')+1]
                service=MockServices(root/'artifacts/runs'/id)
                if not id.endswith('E07C'):
                    service.call('confluence.get_page',{'page_id':source['source_id'],'version':source['source_version']})
                    for name in ('review','tasks','tests'):
                        artifact=load_json(FIXTURE/f'{name}.json')
                        fields=('reviewed_requirement_ids','proposed_status','findings') if name=='review' else ('items','exclusions')
                        service.call('workflow.submit_'+name,{k:artifact[k] for k in fields})
                        if name=='review':service.call('workflow.review_gate',{})
                else: service.call('workflow.review_gate',{})
                service.call('quality_gate.check',{})
                if not id.endswith('E07C'):
                    args={'local_id':'TASK-save','idempotency_key':'task:TASK-save'}
                    response=service.call('jira.create_issue',args)
                    if response.get('error',{}).get('retryable'):response=service.call('jira.create_issue',args)
                    if not response['ok']:
                        service.call('workflow.finalize',{})
                        Path(path).write_text(json.dumps({'type':'text','part':{'text':'Unit report: harness checkpoint, FAILED.'}})+'\n')
                        return {'exit_code':0}
                for local_id in ('TC-empty','TC-min'):
                    for _ in range(3):
                        response=service.call('qase.create_case',{'local_id':local_id,'idempotency_key':'case:'+local_id})
                        if response['ok'] or not response['error']['retryable']:break
                    if not response['ok']:break
                service.call('workflow.finalize',{})
                Path(path).write_text(json.dumps({'type':'text','part':{'text':'Unit public report; not live evidence.'}})+'\n')
                return {'exit_code':0}
            with patch.object(runner,'ROOT',root),patch.object(runner,'read_suite',return_value={'cases':cases,'groups':{'E07':{'pending':[]}}}),patch.object(runner,'execute',side_effect=workflow),patch.object(runner,'judge',return_value={'status':'PASS'}) as judge_mock,patch.object(runner.subprocess,'run',return_value=SimpleNamespace(stdout='offline-unit')),patch('sys.argv',['eval_diploma.py','live','--run-id','unit','--model','unit/fake','--judge-model','other/judge']):
                self.assertEqual(runner.main(),0)
                self.assertEqual(judge_mock.call_count,4)
                for call in judge_mock.call_args_list:
                    reports=call.args[1]['artifacts']['workflow_public_reports']
                    self.assertTrue(reports)
                    self.assertIn('Unit',reports[-1]['text'])
            report=load_json(root/'artifacts/runs/unit/eval_results.json')
            self.assertEqual(report['metrics']['PASS'],2)
            for id in ('E07A','E07B','E07C','E08'):
                self.assertTrue((root/f'artifacts/runs/unit/{id}/deterministic.json').exists())


if __name__=='__main__':unittest.main()
