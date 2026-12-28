"""Offline reporting tests; fixed transport files never represent a live run."""
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import eval_diploma_codex as runner


class CodexReportingTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def transport(self, path, role, diagnostics=None, **fields):
        path.parent.mkdir(parents=True)
        data = {'role': role, 'exit_code': 0, 'warnings': [], 'errors': [], 'opaque_code_mode_calls': [], **fields}
        if diagnostics is not None:
            data['stderr_diagnostics'] = diagnostics
        path.write_text(json.dumps(data))

    def test_report_preserves_stderr_warning_even_when_jsonl_is_clean(self):
        self.transport(self.root/'E01/01-orchestrator/transport.json', 'orchestrator',
                       {'warning_lines': 3, 'error_lines': 0})
        self.transport(self.root/'E01/judge/attempt-1/transport.json', None,
                       {'warning_lines': 1, 'error_lines': 1})
        metrics = runner.report(self.root, [{'id': 'E01', 'status': 'PASS'}], {}, {'E01'})
        saved = json.loads((self.root/'eval_results.json').read_text())
        summary = saved['transport_summary']
        self.assertEqual((summary['workflow_sessions'], summary['judge_sessions']), (1, 1))
        self.assertEqual((summary['workflow_completed_sessions'], summary['judge_completed_sessions']), (1, 1))
        self.assertEqual(summary['jsonl_warnings'], 0)
        self.assertEqual(summary['stderr_warning_lines'], 4)
        self.assertEqual(summary['stderr_error_lines'], 1)
        self.assertEqual(metrics['PASS'], 1)
        self.assertIn('stderr WARN/ERROR lines: 4/1', (self.root/'eval_report.md').read_text())

    def test_legacy_missing_diagnostics_are_unknown_and_malformed_files_visible(self):
        self.transport(self.root/'E01/01-orchestrator/transport.json', 'orchestrator')
        bad = self.root/'E01/judge/attempt-1/transport.json'
        bad.parent.mkdir(parents=True)
        bad.write_text('{bad JSON')
        summary = runner.transport_summary(self.root)
        self.assertEqual(summary['transport_files'], 2)
        self.assertEqual(summary['stderr_sessions_without_diagnostics'], 1)
        self.assertEqual(len(summary['unreadable_transport_files']), 1)
        self.assertEqual(summary['unreadable_transport_files'][0]['path'],
                         'E01/judge/attempt-1/transport.json')

    def test_not_run_report_does_not_claim_completed_sessions(self):
        metrics = runner.report(self.root, [{'id': 'E01', 'status': 'NOT_RUN'}], {}, {'E01'})
        report = (self.root/'eval_report.md').read_text()
        self.assertEqual(metrics['pass_rate'], 0)
        self.assertIn('Completed workflow/Judge CLI sessions: 0/0.', report)
        self.assertNotIn('Each case uses real isolated', report)

    def test_startup_failure_is_an_attempt_not_a_completed_model_session(self):
        for name, role in (('01-orchestrator', 'orchestrator'), ('judge/attempt-1', None)):
            self.transport(self.root/'E01'/name/'transport.json', role,
                           exit_code=1, errors=[{'type': 'missing_turn_completed'}])
        metrics = runner.report(self.root, [{'id': 'E01', 'status': 'ERROR'}], {}, {'E01'})
        summary = json.loads((self.root/'eval_results.json').read_text())['transport_summary']
        self.assertEqual((summary['workflow_sessions'], summary['judge_sessions']), (1, 1))
        self.assertEqual((summary['workflow_completed_sessions'], summary['judge_completed_sessions']), (0, 0))
        self.assertEqual((summary['workflow_failed_attempts'], summary['judge_failed_attempts']), (1, 1))
        self.assertEqual(metrics['ERROR'], 1)
        self.assertIn('Completed workflow/Judge CLI sessions: 0/0.', (self.root/'eval_report.md').read_text())

    def test_nonzero_timeout_and_error_events_cannot_count_as_completion(self):
        for index, fields in enumerate(({'exit_code': 1}, {'exit_code': None},
                                       {'exit_code': 0, 'errors': [{'type': 'turn.failed'}]})):
            self.transport(self.root/'E01'/str(index)/'transport.json', 'orchestrator', **fields)
        summary = runner.transport_summary(self.root)
        self.assertEqual(summary['workflow_failed_attempts'], 3)
        self.assertEqual(summary['workflow_completed_sessions'], 0)

    def test_missing_legacy_exit_code_is_unverified(self):
        path = self.root/'E01/01-orchestrator/transport.json'
        self.transport(path, 'orchestrator')
        data = json.loads(path.read_text())
        data.pop('exit_code')
        path.write_text(json.dumps(data))
        summary = runner.transport_summary(self.root)
        self.assertEqual(summary['workflow_unverified_attempts'], 1)
        self.assertEqual(summary['workflow_completed_sessions'], 0)
        self.assertEqual(summary['workflow_failed_attempts'], 0)

    def test_invalid_exit_code_is_visible_as_unreadable_transport(self):
        self.transport(self.root/'E01/01-orchestrator/transport.json', 'orchestrator', exit_code=False)
        summary = runner.transport_summary(self.root)
        self.assertEqual(len(summary['unreadable_transport_files']), 1)
        self.assertEqual(summary['workflow_sessions'], 0)
        self.assertEqual(summary['workflow_completed_sessions'], 0)

    def test_launch_manifest_pins_tests_scripts_and_raw_sha256_without_model(self):
        (self.root/'artifacts/runs').mkdir(parents=True)
        names = ['diploma/example.py', 'tests/test_example.py',
                 'profiles/diploma-judge/AGENTS.md']
        names += ['scripts/'+name for name in (
            'eval_diploma_codex.py', 'eval_diploma.py', 'diploma_mode.py', 'diploma_mcp.py')]
        for name in names:
            path = self.root/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('unit fixture\n')
        with (patch.object(runner, 'ROOT', self.root),
              patch.object(runner, 'read_suite', return_value={'cases': [{'id': 'E01'}], 'groups': {}}),
              patch.object(runner, 'run_case', return_value={'id': 'E01', 'status': 'NOT_RUN'}),
              patch.object(runner.subprocess, 'check_output', return_value='unit-offline'),
              patch('sys.argv', ['eval_diploma_codex.py', '--run-id', 'unit',
                                 '--model', 'unit/fake', '--judge-model', 'other/judge']),
              patch('sys.stdout', new_callable=io.StringIO)):
            self.assertEqual(runner.main(), 1)
        manifest = json.loads((self.root/'artifacts/runs/unit/manifest.json').read_text())
        self.assertEqual(set(manifest['source_sha256']), set(names))
        self.assertEqual(set(manifest['file_hashes']), set(names))
        for name in names:
            self.assertEqual(manifest['source_sha256'][name],
                             hashlib.sha256((self.root/name).read_bytes()).hexdigest())


if __name__ == '__main__':
    unittest.main()
