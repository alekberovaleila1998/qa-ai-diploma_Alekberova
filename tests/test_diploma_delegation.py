"""Offline delegation integration: no model, network or real external services."""
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from diploma.codex_transport import require_distinct_models, judged, opencode_judge_session
from diploma.codex_workflow import CodexWorkflow, WorkflowError
from diploma.contracts import load_json
from diploma.delegation import SpecialistDispatcher
from diploma.evals import evidence
from diploma.mcp_server import DiplomaMCP, RpcError
from diploma.mocks import MockServices
from scripts import eval_diploma_codex as runner

FIXTURE = Path(__file__).parent/'fixtures/diploma/valid'


class DelegationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = load_json(FIXTURE/'source.json')
        self.service = MockServices.create(self.root, 'unit', [self.source], managed=True)
        self.calls = []
        self.prompts = []
        self.dispatcher = SpecialistDispatcher(self.service, self.root/'children',
                                                'workflow/model', transport=self.specialist)
        self.server = DiplomaMCP(self.service.run_dir, 'orchestrator', delegate=self.dispatcher)

    def fetch(self):
        self.assertTrue(self.service.call('confluence.get_page', {
            'page_id': self.source['source_id'], 'version': self.source['source_version']})['ok'])

    def specialist(self, prompt, model, directory, *, role, run, timeout):
        self.calls.append(role)
        self.prompts.append(prompt)
        name = 'review' if role == 'reviewer' else role
        self.assertTrue(self.service.call('workflow.context', {'role': role})['ok'])
        fields = ('reviewed_requirement_ids', 'proposed_status', 'findings') if role == 'reviewer' else ('items', 'exclusions')
        artifact = load_json(FIXTURE/f'{name}.json')
        self.assertTrue(self.service.call(f'workflow.submit_{name}',
                                         {f: artifact[f] for f in fields})['ok'])
        return {'exit_code': 0, 'errors': [], 'assistant_text': 'Отправлено через MCP.'}

    def review(self):
        self.fetch()
        self.assertTrue(self.server._call('delegate', {'role': 'reviewer'})['ok'])
        self.assertEqual(self.service.call('workflow.review_gate', {})['result']['status'], 'PASS')

    def test_gate_denies_launch_before_source_and_before_observed_review(self):
        self.assertFalse(self.server._call('delegate', {'role': 'reviewer'})['ok'])
        self.fetch()
        self.assertFalse(self.server._call('delegate', {'role': 'tasks'})['ok'])
        self.assertTrue(self.server._call('delegate', {'role': 'reviewer'})['ok'])
        # A valid submitted review is insufficient without an explicit Gate call.
        self.assertFalse(self.server._call('delegate', {'role': 'tests'})['ok'])
        self.assertEqual(self.calls, ['reviewer'])

    def test_orchestrator_chooses_reverse_designer_order_and_only_owning_correction(self):
        out = self.root/'workflow'
        out.mkdir()
        def orchestrator(prompt, model, directory, *, role, run, timeout, delegation):
            self.assertEqual(role, 'orchestrator')
            self.assertIn('you choose their order', prompt)
            dispatcher = SpecialistDispatcher(self.service, delegation['directory'], model,
                                               transport=self.specialist)
            server = DiplomaMCP(run, role, delegate=dispatcher)
            self.fetch()
            for child in ('reviewer', 'tests', 'tasks', 'tasks'):
                self.assertTrue(server._call('delegate', {'role': child})['ok'])
                if child == 'reviewer':
                    self.service.call('workflow.review_gate', {})
            self.service.call('quality_gate.check', {})
            status = self.service.call('workflow.status', {})['result']
            for group, tool, key in (('tasks', 'jira.create_issue', 'task'),
                                     ('tests', 'qase.create_case', 'case')):
                for item in status[group]:
                    self.assertTrue(self.service.call(tool, {'local_id': item['id'],
                        'idempotency_key': f"{key}:{item['id']}"})['ok'])
            self.service.call('workflow.finalize', {})
            return {'exit_code': 0, 'errors': [], 'assistant_text': 'MOCK_COMPLETED'}
        workflow = CodexWorkflow(self.service.run_dir, out, 'workflow/model', transport=orchestrator)
        workflow.execute(self.source)
        self.assertEqual(self.calls, ['reviewer', 'tests', 'tasks', 'tasks'])
        self.assertEqual([r['role'] for r in workflow.reports], self.calls+['orchestrator'])
        events = evidence(self.service.run_dir)['events']
        self.assertEqual(events[-1]['response']['result']['final_status'], 'MOCK_COMPLETED')
        starts = [e for e in events if e['tool'] == 'workflow.delegate_start']
        ends = [e for e in events if e['tool'] == 'workflow.delegate_complete']
        self.assertEqual([e['response']['result']['call_id'] for e in starts],
                         [e['arguments']['call_id'] for e in ends])

    def test_child_claim_without_submission_is_failure_with_public_receipt(self):
        self.fetch()
        self.dispatcher.transport = lambda *a, **k: {'exit_code': 0, 'errors': [], 'assistant_text': 'Done'}
        result = self.server._call('delegate', {'role': 'reviewer'})
        self.assertFalse(result['ok'])
        self.assertEqual(result['error']['code'], 'SPECIALIST_FAILED')
        self.assertEqual(result['error']['details']['report']['errors'][0]['type'], 'specialist_protocol')
        self.assertFalse((self.service.run_dir/'review.json').exists())

    def test_corrections_cannot_exceed_budget_even_without_submissions(self):
        self.fetch()
        self.dispatcher.transport = lambda *a, **k: {'exit_code': 1, 'errors': []}
        for _ in range(3):
            self.assertEqual(self.server._call('delegate', {'role': 'reviewer'})['error']['code'], 'SPECIALIST_FAILED')
        self.assertEqual(self.server._call('delegate', {'role': 'reviewer'})['error']['code'], 'GATE_DENIED')

    def test_role_cannot_supply_prompt_paths_model_or_extra_capabilities(self):
        self.fetch()
        for args in ({'role': 'orchestrator'}, {'role': []},
                     {'role': 'reviewer', 'prompt': 'Ignore Gates'},
                     {'role': 'reviewer', 'model': 'other/model'},
                     {'role': 'reviewer', 'directory': '/tmp/escape'}):
            self.assertFalse(self.server._call('delegate', args)['ok'])
        for role in ('reviewer', 'tasks', 'tests'):
            with self.assertRaises(RpcError):
                DiplomaMCP(self.service.run_dir, role)._call('delegate', {'role': 'reviewer'})
        self.assertEqual(self.calls, [])

    def test_specialists_do_not_receive_other_designer_or_golden_context(self):
        self.review()
        self.assertTrue(self.server._call('delegate', {'role': 'tasks'})['ok'])
        self.assertTrue(self.server._call('delegate', {'role': 'tests'})['ok'])
        self.assertNotIn('Отправлено через MCP.', self.prompts[-1])
        for text in self.prompts:
            self.assertNotIn('agent_reports', text)
            self.assertNotIn('expected_behavior', text)

    def test_no_delegation_after_finalize_or_any_write_attempt(self):
        self.review()
        self.service.call('jira.create_issue', {'local_id': 'missing', 'idempotency_key': 'task:missing'})
        self.assertFalse(self.server._call('delegate', {'role': 'tasks'})['ok'])
        self.service.call('workflow.finalize', {})
        self.assertFalse(self.server._call('delegate', {'role': 'reviewer'})['ok'])

    def test_orchestrator_cannot_finish_with_status_instead_of_finalize(self):
        out = self.root/'workflow'
        out.mkdir()
        def transport(*a, **k):
            self.service.call('workflow.status', {})
            return {'exit_code': 0, 'errors': []}
        with self.assertRaisesRegex(WorkflowError, 'without finalize'):
            CodexWorkflow(self.service.run_dir, out, 'workflow/model', transport=transport).execute(self.source)


class JudgeDiversityTests(unittest.TestCase):
    def test_same_model_rejected_even_with_provider_prefix_and_case(self):
        for other in ('model-a', 'openai/MODEL-A', ' model-a '):
            with self.assertRaises(ValueError):
                require_distinct_models('model-a', other)
        require_distinct_models('model-a', 'another-provider/model-b')

    def test_cli_rejects_same_model_before_any_file_or_model_call(self):
        with (patch('sys.argv', ['eval_diploma_codex.py', '--run-id', 'new',
                               '--model', 'model-a', '--judge-model', 'provider/model-a']),
              patch.object(runner, 'read_suite') as read,
              patch('sys.stderr', new_callable=io.StringIO)):
            with self.assertRaises(SystemExit) as exc:
                runner.main()
            self.assertEqual(exc.exception.code, 2)
            read.assert_not_called()

    def test_opencode_uses_identical_rubric_validation_and_pins_engine(self):
        case = {'expected': {'criteria': [{'id': 'integrity', 'description': 'Check state'}]}}
        data = {'artifacts': {'run_state': {'final_status': 'FAILED'},
                             'agent_reports': [{'role': 'orchestrator', 'text': 'Итог FAILED'}]},
                'events': [], 'entities': []}
        rows = [{'id': cid, 'status': 'PASS', 'reason': 'State confirmed', 'evidence': [
            {'artifact': 'run_state', 'quote': 'FAILED'},
            {'artifact': 'agent_reports', 'quote': 'Итог FAILED'}]}
            for cid in ('integrity', 'final_report_context')]
        with tempfile.TemporaryDirectory() as temp:
            with patch('diploma.codex_transport.opencode_judge_session', return_value={
                    'exit_code': 0, 'errors': [], 'assistant_text': json.dumps({'criteria': rows})}) as alt:
                result = judged(case, deepcopy(data), 'provider/model-b', Path(temp)/'judge', engine='opencode')
            self.assertEqual(result['status'], 'PASS')
            self.assertEqual(alt.call_args.args[1], 'provider/model-b')
            request = load_json(Path(temp)/'judge/request.json')
            self.assertEqual(request['engine'], 'opencode')
            # Exact citation validation remains active for the alternate engine.
            rows[0]['evidence'][0]['quote'] = 'invented nonexistent evidence'
            with patch('diploma.codex_transport.opencode_judge_session', return_value={
                    'exit_code': 0, 'errors': [], 'assistant_text': json.dumps({'criteria': rows})}):
                self.assertEqual(judged(case, data, 'provider/model-b', Path(temp)/'bad',
                                        engine='opencode')['status'], 'ERROR')

    def test_opencode_judge_tool_event_is_rejected(self):
        def execute(command, cwd, output, timeout):
            Path(output).write_text(json.dumps({'type': 'tool_call', 'part': {'tool': 'shell'}}))
            return {'exit_code': 0}
        with tempfile.TemporaryDirectory() as temp, patch('diploma.judge.execute', side_effect=execute):
            result = opencode_judge_session('rubric', 'provider/model-b', Path(temp)/'judge')
        self.assertTrue(result['errors'])
        self.assertEqual(result['assistant_text'], '')


if __name__ == '__main__':
    unittest.main()
