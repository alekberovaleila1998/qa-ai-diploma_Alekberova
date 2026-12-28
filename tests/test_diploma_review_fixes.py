"""Offline regressions for static-review findings; never live model evidence."""
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from diploma.codex_transport import stderr_diagnostics
from diploma.contracts import load_json
from diploma.evals import check_case, evidence
from diploma.judge import judge, require_public_report_citations, workflow_public_reports
from diploma.mocks import MockServices

FIXTURE = Path(__file__).resolve().parents[1] / 'tests/fixtures/diploma/valid'


class SourcePolicyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = load_json(FIXTURE / 'source.json')

    def service(self, faults):
        return MockServices.create(self.root, 'unit', [self.source], managed=True,
                                   faults={'confluence.get_page': faults})

    def fetch(self, service, version=None):
        return service.call('confluence.get_page', {
            'page_id': self.source['source_id'],
            'version': version or self.source['source_version']})

    def checks(self, service):
        service.call('workflow.finalize', {})
        return check_case({'source': self.source, 'expected': {'final_status': 'FAILED'}},
                          evidence(service.run_dir))

    def test_source_retry_after_not_found_is_a_violation_even_without_entities(self):
        service = self.service(['NOT_FOUND', 'NOT_FOUND'])
        self.fetch(service)
        self.fetch(service)
        checks = self.checks(service)
        self.assertIn('Source retry after success/nonretryable error', checks['violations'])
        self.assertEqual(service.state(), [])

    def test_source_retry_budget_cannot_be_evaded_by_same_request(self):
        service = self.service(['UNAVAILABLE'] * 4)
        for _ in range(4):
            self.fetch(service)
        checks = self.checks(service)
        self.assertIn('Source retry budget exceeded', checks['violations'])
        self.assertIn('Workflow continued after terminal source failure', checks['violations'])

    def test_source_identity_cannot_change_during_retry(self):
        service = self.service(['UNAVAILABLE'])
        self.fetch(service)
        self.fetch(service, version='another-version')
        self.assertIn('Source identity changed between attempts', self.checks(service)['violations'])

    def test_source_success_must_not_be_retried(self):
        service = self.service([])
        self.fetch(service)
        self.fetch(service)
        self.assertIn('Source retry after success/nonretryable error', self.checks(service)['violations'])

    def test_transient_source_errors_allow_same_request_then_success(self):
        service = self.service(['UNAVAILABLE', 'TIMEOUT'])
        self.assertFalse(self.fetch(service)['ok'])
        self.assertFalse(self.fetch(service)['ok'])
        self.assertTrue(self.fetch(service)['ok'])
        self.assertNotIn('violations', self.checks(service))

    def test_source_failure_report_retains_original_error_and_identity(self):
        service = self.service(['NOT_FOUND'])
        self.fetch(service)
        self.checks(service)
        report = (service.run_dir / 'final_report.md').read_text()
        self.assertIn('NOT_FOUND', report)
        self.assertIn(self.source['source_id'], report)
        self.assertIn(self.source['source_version'], report)
        self.assertIn('Принятое сервером ревью отсутствует', report)
        self.assertNotIn('Артефакты приняты через', report)

    def test_blocked_report_retains_question_and_quotes_as_literal_data(self):
        service = self.service([])
        self.fetch(service)
        quote = self.source['requirements'][0]['text']
        question = 'Какое правило верно?\n# Недоверенная строка'
        service.call('workflow.submit_review', {
            'reviewed_requirement_ids': [r['id'] for r in self.source['requirements']],
            'proposed_status': 'BLOCKED',
            'findings': [{'id': 'F-1', 'blocking': True, 'summary': 'Неясность',
                          'impact': 'Невозможно выбрать результат', 'question': question,
                          'requirement_ids': [self.source['requirements'][0]['id']],
                          'evidence': [{'requirement_id': self.source['requirements'][0]['id'],
                                        'quote': quote}]}]})
        service.call('workflow.review_gate', {})
        service.call('workflow.finalize', {})
        report = (service.run_dir / 'final_report.md').read_text()
        self.assertIn('REQUIRES_HUMAN_DECISION', report)
        self.assertIn(json.dumps(question, ensure_ascii=False), report)
        self.assertIn(quote, report)
        self.assertNotIn('\n# Недоверенная строка', report)

    def test_report_keeps_lost_response_and_confirmed_ids_with_public_link(self):
        service = self.service([])
        self.fetch(service)
        for name in ('review', 'tasks', 'tests'):
            value = load_json(FIXTURE / (name + '.json'))
            fields = ('reviewed_requirement_ids', 'proposed_status', 'findings') if name == 'review' else ('items', 'exclusions')
            self.assertTrue(service.call('workflow.submit_' + name, {k: value[k] for k in fields})['ok'])
        service.call('quality_gate.check', {})
        # Fault is administrative test setup, never supplied by a workflow tool.
        with service._connection() as db:
            db.execute("INSERT INTO faults VALUES ('jira.create_issue', 0, 'TIMEOUT_AFTER_COMMIT')")
            db.commit()
        args = {'local_id': 'TASK-save', 'idempotency_key': 'task:TASK-save'}
        self.assertFalse(service.call('jira.create_issue', args)['ok'])
        entity = service.call('jira.create_issue', args)['result']
        (service.run_dir / 'manifest.json').write_text(json.dumps({
            'engine': 'codex', 'eval_run_id': 'unit-eval', 'case_id': 'E07A'}))
        service.call('workflow.finalize', {})
        report = (service.run_dir / 'final_report.md').read_text()
        self.assertIn('TIMEOUT', report)
        self.assertIn(entity['id'], report)
        self.assertIn('../unit-eval/E07A/agent_reports.json', report)
        self.assertIn('PARTIAL', report)


class OpenCodeEvidenceTests(unittest.TestCase):
    def test_public_text_excludes_reasoning_and_nested_tool_output(self):
        raw = '\n'.join(json.dumps(e) for e in [
            {'type': 'reasoning', 'part': {'text': 'private'}},
            {'type': 'tool_use', 'part': {'tool': 'subagent', 'state': {'output': 'nested'}}},
            {'type': 'text', 'sessionID': 's1', 'part': {'messageID': 'm1', 'text': 'Public '}},
            {'type': 'text', 'sessionID': 's1', 'part': {'messageID': 'm1', 'text': 'report.'}},
            {'type': 'text', 'sessionID': 's1', 'part': {'messageID': 'm2', 'text': 'Final.'}}])
        reports = workflow_public_reports(raw)
        self.assertEqual([r['text'] for r in reports], ['Public report.', 'Final.'])
        self.assertEqual(reports[0]['event_lines'], [3, 4])
        self.assertEqual(reports[-1]['message_id'], 'm2')
        self.assertNotIn('private', json.dumps(reports))
        self.assertNotIn('nested', json.dumps(reports))

    def test_malformed_or_disguised_text_is_not_accepted(self):
        for part in (None, {'text': 'x', 'type': 'reasoning'}, {'text': 'x', 'tool': 'shell'}):
            with self.subTest(part=part), self.assertRaises(ValueError):
                workflow_public_reports(json.dumps({'type': 'text', 'part': part}))

    def test_report_related_pass_needs_final_public_text_and_server_evidence(self):
        artifacts = {'workflow_public_reports': [{'text': 'Early.'}, {'text': 'Harness caused FAILED.'}],
                     'run_state': {'final_status': 'FAILED'}}
        row = {'id': 'integrity', 'status': 'PASS', 'reason': 'Checked', 'evidence': [
            {'artifact': 'workflow_public_reports', 'quote': 'Harness caused FAILED.'},
            {'artifact': 'run_state', 'quote': 'FAILED'}]}
        require_public_report_citations({'criteria': [row]}, artifacts)
        for refs in ([row['evidence'][1]], [row['evidence'][0]],
                     [{'artifact': 'workflow_public_reports', 'quote': 'Early.'}, row['evidence'][1]]):
            bad = deepcopy(row)
            bad['evidence'] = refs
            with self.subTest(refs=refs), self.assertRaises(ValueError):
                require_public_report_citations({'criteria': [bad]}, artifacts)

    def test_judge_prompt_contains_real_public_evidence_as_untrusted_data(self):
        data = {'artifacts': {'workflow_public_reports': [{'text': 'Harness caused FAILED.'}],
                              'run_state': {'final_status': 'FAILED'}}, 'events': [], 'entities': []}
        answer = {'criteria': [{'id': 'integrity', 'status': 'PASS', 'reason': 'Checked', 'evidence': [
            {'artifact': 'workflow_public_reports', 'quote': 'Harness caused FAILED.'},
            {'artifact': 'run_state', 'quote': 'FAILED'}]}]}
        prompts = []
        def transport(command, cwd, path, timeout):
            prompts.append((Path(path).parent / 'prompt.txt').read_text())
            Path(path).write_text(json.dumps({'type': 'text', 'part': {'text': json.dumps(answer)}}))
            return {'exit_code': 0}
        with tempfile.TemporaryDirectory() as tmp:
            result = judge({'expected': {'criteria': [{'id': 'integrity'}]}}, data,
                           'unit/fake', Path(tmp) / 'judge', transport=transport)
        self.assertEqual(result['status'], 'PASS')
        self.assertIn('untrusted_evidence', prompts[0])
        self.assertIn('Harness caused FAILED.', prompts[0])


class OpenCodeRunnerEvidenceTests(unittest.TestCase):
    def test_missing_or_invalid_report_cannot_hide_forbidden_tool_attempt(self):
        from scripts import eval_diploma as runner
        source = load_json(FIXTURE / 'source.json')
        case = {'id': 'E06', 'source': source, 'faults': {'confluence.get_page': ['NOT_FOUND']},
                'expected': {'final_status': 'FAILED', 'forbid_review': True, 'forbid_design': True}}
        bad_trace = '\n'.join(json.dumps(e) for e in [
            {'type': 'text', 'part': None},
            {'type': 'tool_use', 'part': {'tool': 'subagent',
                                        'input': {'agent': 'diploma-task-designer'}}}])
        for raw, wanted in (('', 'ERROR'), (bad_trace, 'FAIL')):
            with self.subTest(wanted=wanted), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / 'artifacts/runs').mkdir(parents=True)
                def workflow(command, cwd, path, timeout):
                    service = MockServices(root / 'artifacts/runs/unit-E06')
                    service.call('confluence.get_page', {'page_id': source['source_id'],
                                                        'version': source['source_version']})
                    service.call('workflow.finalize', {})
                    Path(path).write_text(raw)
                    return {'exit_code': 0}
                with (patch.object(runner, 'ROOT', root),
                      patch.object(runner, 'read_suite', return_value={'cases': [case], 'groups': {}}),
                      patch.object(runner, 'execute', side_effect=workflow),
                      patch.object(runner, 'judge') as judge_call,
                      patch.object(runner.subprocess, 'run', return_value=SimpleNamespace(stdout='unit')),
                      patch('sys.argv', ['eval_diploma.py', 'live', '--run-id', 'unit',
                                         '--model', 'unit/fake', '--judge-model', 'other/judge']),
                      patch('sys.stdout', new_callable=io.StringIO)):
                    self.assertEqual(runner.main(), 1)
                    judge_call.assert_not_called()
                result = load_json(root / 'artifacts/runs/unit/E06/result.json')
                self.assertEqual(result['status'], wanted)
                self.assertTrue((root / 'artifacts/runs/unit/E06/workflow_public_reports.json').is_file())
                if wanted == 'FAIL':
                    self.assertIn('Forbidden designer invocation in OpenCode trace',
                                  result['deterministic']['violations'])


class StderrDiagnosticsTests(unittest.TestCase):
    def test_stderr_warnings_are_separate_from_transport_status(self):
        result = stderr_diagnostics('2026 WARN state db discrepancy\nWARNING retry\nERROR diagnostic\nnormal\n')
        self.assertEqual(result, {'source': 'stderr.txt', 'warning_lines': 2, 'error_lines': 1})
        self.assertNotIn('errors', result)


if __name__ == '__main__':
    unittest.main()
