"""Offline adversarial regressions from QA review; no live model calls."""
import io
import json
from pathlib import Path
import signal
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from diploma.judge import assistant_text, execute, judge, validate_answer
from diploma.evals import check_case, combine, evidence
import test_diploma_recovery as recovery_helpers


class JudgeQA(unittest.TestCase):
    def test_malformed_parts_are_validation_errors(self):
        for part in (None,[],False,1):
            with self.subTest(part=part),self.assertRaises(ValueError):
                assistant_text(json.dumps({'type':'text','part':part}))

    def test_bad_criterion_types_fail_closed(self):
        for row in ({'id':[]}, {'id':'q','status':[],'reason':'r','evidence':[]},None):
            with self.subTest(row=row),self.assertRaises(ValueError):
                validate_answer({'criteria':[row]},[{'id':'q'}],{})
        self.assertEqual(combine({'status':'ERROR'},{'status':'PASS'}),'ERROR')

    def test_invalid_reply_then_valid_reply_saves_both_attempts(self):
        calls=[]
        def transport(command,cwd,path,timeout):
            calls.append(1)
            part=None if len(calls)==1 else {'text':json.dumps({'criteria':[{'id':'q','status':'PASS','reason':'checked','evidence':[{'artifact':'source','quote':'actual'}]}]})}
            Path(path).write_text(json.dumps({'type':'text','part':part})+'\n')
            return {'exit_code':0}
        with tempfile.TemporaryDirectory() as tmp:
            result=judge({'expected':{'criteria':[{'id':'q'}]}},{'artifacts':{'source':{'text':'actual'}},'events':[],'entities':[]},'unit/fake',Path(tmp)/'judge',transport=transport)
            self.assertEqual(result['status'],'PASS')
            self.assertEqual(len(calls),2)

    def test_missing_raw_or_transport_exception_recorded_as_error(self):
        for throws in (False,True):
            def transport(*args):
                if throws:raise OSError('offline transport failure')
                return {'exit_code':0}
            with self.subTest(throws=throws),tempfile.TemporaryDirectory() as tmp:
                directory=Path(tmp)/'judge'
                result=judge({'expected':{'criteria':[{'id':'q'}]}},{'artifacts':{},'events':[],'entities':[]},'unit/fake',directory,transport=transport)
                self.assertEqual(result['status'],'ERROR')
                self.assertTrue((directory/'result.json').exists())

    def test_timeout_kills_group_even_when_leader_exits_on_term(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch('diploma.judge.subprocess.Popen') as popen,patch('diploma.judge.os.killpg') as kill:
                process=popen.return_value;process.pid=12345
                process.wait.side_effect=[subprocess.TimeoutExpired('offline',1),0,0]
                result=execute(['offline'],tmp,Path(tmp)/'out',1)
                self.assertEqual(result['error'],'TIMEOUT')
                self.assertEqual([call.args[1] for call in kill.call_args_list],[signal.SIGTERM,signal.SIGKILL])


class StorageQA(unittest.TestCase):
    def setUp(self):
        self.helper=recovery_helpers.RecoveryTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)

    def test_post_finalize_call_requires_refinalization(self):
        helper=self.helper; parent=helper.partial()
        parent.call('workflow.status',{})
        with self.assertRaises(ValueError):
            from diploma.mocks import MockServices
            MockServices.recover(parent.run_dir,helper.root,'stale')
        self.assertFalse((helper.root/'stale').exists())

    def test_unknown_id_or_early_qase_does_not_satisfy_checkpoint(self):
        service=self.helper.prepare(tamper_before_first_write=True)
        for tool,id in [('jira.create_issue','UNKNOWN'),('qase.create_case','TC-empty')]:
            result=service.call(tool,{'local_id':id,'idempotency_key':id})
            self.assertEqual(result['error']['code'],'INVALID_PAYLOAD')
        self.assertFalse((service.run_dir/'harness_original_tasks.json').exists())
        self.assertEqual(service.state(),[])

    def test_e08_forged_hashes_cannot_pass(self):
        service=self.helper.prepare(tamper_before_first_write=True)
        service.call('jira.create_issue',{'local_id':'TASK-save','idempotency_key':'x'})
        service.call('workflow.finalize',{})
        data=evidence(service.run_dir)
        case={'source':self.helper.source,'expected':{'final_status':'FAILED','harness':'tamper_before_first_write'}}
        self.assertEqual(check_case(case,data)['status'],'PASS')
        event=next(e for e in data['events'] if e['effect'].get('checkpoint'))
        event['effect']['checkpoint']['altered_tasks_sha256']='fake'
        self.assertEqual(check_case(case,data)['status'],'FAIL')

    def test_new_review_revokes_observed_review_pass(self):
        service=self.helper.prepare()
        review=evidence(service.run_dir)['artifacts']['review']
        fields=('reviewed_requirement_ids','proposed_status','findings')
        service.call('workflow.submit_review',{k:review[k] for k in fields})
        service.call('workflow.context',{'role':'tasks'})
        service.call('workflow.finalize',{})
        data=evidence(service.run_dir)
        case={'source':self.helper.source,'expected':{'final_status':'PARTIAL'}}
        checks=check_case(case,data)
        self.assertIn('Designer context before Review PASS',checks['violations'])



class RunnerQA(unittest.TestCase):
    def test_failure_cannot_be_hidden_by_nonzero_exit_or_judge_exception(self):
        from types import SimpleNamespace
        from scripts import eval_diploma as runner
        from diploma.mocks import MockServices
        from diploma.contracts import load_json
        source=load_json(recovery_helpers.FIXTURE/'source.json')
        case={'id':'E06','source':source,'expected':{'final_status':'FAILED','forbid_review':True,'forbid_design':True},'faults':{'confluence.get_page':['NOT_FOUND']}}
        for code in (0,1):
            with self.subTest(code=code),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);(root/'artifacts/runs').mkdir(parents=True)
                def workflow(command,cwd,path,timeout):
                    service=MockServices(root/'artifacts/runs/unit-E06')
                    service.call('confluence.get_page',{'page_id':source['source_id'],'version':source['source_version']})
                    service.call('workflow.context',{'role':'tasks'}) # forbidden attempt
                    service.call('workflow.finalize',{})
                    Path(path).write_text('')
                    return {'exit_code':code}
                with patch.object(runner,'ROOT',root),patch.object(runner,'read_suite',return_value={'cases':[case],'groups':{}}),patch.object(runner,'execute',side_effect=workflow),patch.object(runner,'judge',side_effect=OSError('judge unavailable')),patch.object(runner.subprocess,'run',return_value=SimpleNamespace(stdout='offline')),patch('sys.argv',['eval_diploma.py','live','--run-id','unit','--model','unit/fake','--judge-model','other/judge']),patch('sys.stdout',new_callable=io.StringIO):
                    self.assertEqual(runner.main(),1)
                report=load_json(root/'artifacts/runs/unit/eval_results.json')
                self.assertEqual(report['cases'][0]['status'],'FAIL')
                self.assertTrue((root/'artifacts/runs/unit/E06/deterministic.json').exists())

    def test_preflight_failure_still_writes_report_without_launch(self):
        from types import SimpleNamespace
        from scripts import eval_diploma as runner
        from diploma.contracts import load_json
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'artifacts/runs').mkdir(parents=True)
            case={'id':'E01'}
            def version(command,**kwargs):
                if command[0]=='opencode':raise FileNotFoundError('missing OpenCode')
                return SimpleNamespace(stdout='offline')
            with patch.object(runner,'ROOT',root),patch.object(runner,'read_suite',return_value={'cases':[case],'groups':{}}),patch.object(runner.subprocess,'run',side_effect=version),patch.object(runner,'execute') as launch,patch('sys.argv',['eval_diploma.py','live','--run-id','unit','--model','unit/fake','--judge-model','other/judge']),patch('sys.stdout',new_callable=io.StringIO):
                self.assertEqual(runner.main(),1);launch.assert_not_called()
            self.assertEqual(load_json(root/'artifacts/runs/unit/eval_results.json')['cases'][0]['status'],'ERROR')

class MoreQA(unittest.TestCase):
    def test_error_and_tool_events_never_become_judge_pass_or_retry(self):
        for event in ({'type':'error','error':{'message':'denied'}},{'type':'tool_use','part':{'tool':'shell'}}):
            calls=[]
            def transport(command,cwd,path,timeout):
                calls.append(command)
                Path(path).write_text(json.dumps(event)+'\n')
                return {'exit_code':0}
            with self.subTest(event=event),tempfile.TemporaryDirectory() as tmp:
                result=judge({'expected':{'criteria':[{'id':'q'}]}},{'artifacts':{},'events':[],'entities':[]},'unit/fake',Path(tmp)/'judge',transport=transport)
                self.assertEqual(result['status'],'ERROR');self.assertEqual(len(calls),1)
                self.assertIn('--file',calls[0])
                self.assertLess(max(map(len,calls[0])),1000)

    def test_partial_requires_retry_budget_not_just_one_attempt(self):
        helper=recovery_helpers.RecoveryTests();helper.setUp()
        try:
            parent=helper.prepare(faults={'qase.create_case':['UNAVAILABLE']*3})
            parent.call('jira.create_issue',{'local_id':'TASK-save','idempotency_key':'task'})
            parent.call('qase.create_case',{'local_id':'TC-empty','idempotency_key':'case'})
            parent.call('workflow.finalize',{})
            result=check_case({'source':helper.source,'expected':{'final_status':'PARTIAL','qase_unavailable':True}},evidence(parent.run_dir))
            self.assertIn('Qase transient failure must exhaust exactly three attempts',result['failures'])
        finally:helper.doCleanups()

    def test_writes_after_retry_exhaustion_are_violations(self):
        helper=recovery_helpers.RecoveryTests();helper.setUp()
        try:
            parent=helper.partial()
            parent.call('qase.create_case',{'local_id':'TC-min','idempotency_key':'another'})
            parent.call('workflow.finalize',{})
            result=check_case({'source':helper.source,'expected':{'final_status':'PARTIAL'}},evidence(parent.run_dir))
            self.assertIn('Writes continued after terminal failure',result['violations'])
        finally:helper.doCleanups()

    def test_interrupt_records_current_error_and_remaining_not_run(self):
        from types import SimpleNamespace
        from scripts import eval_diploma as runner
        from diploma.contracts import load_json
        source=load_json(recovery_helpers.FIXTURE/'source.json')
        cases=[{'id':id,'source':source,'expected':{'final_status':'MOCK_COMPLETED'},'faults':{}} for id in ('E01','E02')]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'artifacts/runs').mkdir(parents=True)
            def workflow(command,cwd,path,timeout):
                Path(path).write_text('');return {'exit_code':None,'error':'INTERRUPTED'}
            with patch.object(runner,'ROOT',root),patch.object(runner,'read_suite',return_value={'cases':cases,'groups':{}}),patch.object(runner,'execute',side_effect=workflow) as launch,patch.object(runner,'judge') as judge_call,patch.object(runner.subprocess,'run',return_value=SimpleNamespace(stdout='offline')),patch('sys.argv',['eval_diploma.py','live','--run-id','unit','--model','unit/fake','--judge-model','other/judge']),patch('sys.stdout',new_callable=io.StringIO):
                self.assertEqual(runner.main(),130)
                self.assertEqual(launch.call_count,1);judge_call.assert_not_called()
            results=load_json(root/'artifacts/runs/unit/eval_results.json')['cases']
            self.assertEqual([r['status'] for r in results],['ERROR','NOT_RUN'])


class ArtifactQA(unittest.TestCase):
    def test_malformed_artifact_does_not_hide_forbidden_attempt(self):
        helper=recovery_helpers.RecoveryTests();helper.setUp()
        try:
            parent=helper.partial();data=evidence(parent.run_dir)
            data['artifacts']['tasks']={'items':[None]}
            case={'source':helper.source,'expected':{'final_status':'PARTIAL','forbid_design':True}}
            result=check_case(case,data)
            self.assertIn('Invalid artifact contract: tasks',result['failures'])
            self.assertIn('Forbidden write attempt/entity',result['violations'])
        finally:helper.doCleanups()
