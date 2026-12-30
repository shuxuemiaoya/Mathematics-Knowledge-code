"""Regression tests for wrong-vault prevention, resumability and measured costs."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from pipeline_runner import (_execute, add_steps, approve_step, invalidate, rebase_tools, resume,
                             run_lock, set_limits, start, status)
from pipeline_state import STAGES, _atomic_write_json, advance_stage, load_state
from quality_gate import evaluate_gate2_linker, evaluate_gate3_final
from runtime_guard import contract, create_lock, digest, inspect_lock, remote_identity
from runtime_metrics import append_event, record_usage, summarize
from intake_triage import triage_source
from test_series_workflow import submit_fixture


class TestPipelineRuntime(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.source = self.root / 'source.md'
        self.source.write_text('人教版 教科书 第一章 集合\n一般地，集合是对象的全体。\n')
        self.vault = self.root / 'vault'
        self.remote = str(self.root / 'origin.git')
        self.vault.mkdir()
        subprocess.run(['git', 'init', '-b', 'main', str(self.vault)], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(self.vault), 'remote', 'add', 'origin', self.remote], check=True)
        self.tools = self.root / 'agents'
        for name in contract()['agent_stage_dependencies']:
            folder = self.tools / name / 'scripts'
            folder.mkdir(parents=True)
            (folder / 'worker.py').write_text('version = 1\n')
        self.run = self.root / 'run'
        start(self.run, self.source, vault=self.vault, expected_remote=self.remote, project_root=self.tools)

    def tearDown(self):
        self.tmp.cleanup()

    def state(self):
        return load_state(self.run)

    def save(self, state):
        _atomic_write_json(self.run / 'state.json', state)

    def finish_triage(self):
        self.assertNotEqual(resume(self.run)['status'], 'failed')
        self.assertEqual(self.state()['stages'][STAGES[0]]['status'], 'passed')
        submit_fixture(self.run, "pilot")

    def command(self, ident='review', code=None, **extra):
        output = self.root / (ident + '.json')
        code = code or "import pathlib; pathlib.Path(%r).write_text('{}')" % str(output)
        return {'id': ident, 'stage': STAGES[1], 'argv': [sys.executable, '-c', code],
                'inputs': [str(self.source)], 'outputs': [str(output)], 'result': str(output), **extra}

    def test_start_records_actual_source_target_and_canvas_roles(self):
        s = self.state()
        self.assertEqual(s['runtime_lock']['target']['path'], str(self.vault.resolve()))
        self.assertTrue(inspect_lock(s['runtime_lock'])['ok'])
        default_roles = triage_source(self.source)['dispatch_plan']
        self.assertEqual(default_roles['stage1_upstream_agent'], 'book-cardification-agent')
        self.assertTrue(default_roles['canvas_eligible'])
        self.assertEqual(default_roles['canvas_owner'], 'book-cardification')
        legacy_roles = triage_source(self.source, upstream_engine='legacy')['dispatch_plan']
        self.assertEqual(legacy_roles['canvas_owner'], 'book-llmwiki-chunks-agent')
        self.assertEqual(legacy_roles['canvas_migrator'], 'mathmap-linker-agent')
        self.assertEqual(legacy_roles['master_canvas_owner'], 'mathmap-linker-agent')

    def test_contract_uses_canonical_plugin_names_and_tracks_exam_paper(self):
        deps = contract()['agent_stage_dependencies']
        self.assertEqual(deps['book-cardification'], 'stage1_upstream_cut')
        self.assertEqual(deps['exam-paper-parser'], 'stage1_upstream_cut')
        self.assertNotIn('book-llmwiki-chunks-agent', deps)
        self.assertNotIn('question-type-graph', deps)
        self.assertNotIn('Question Type Graph', deps)
        tools = self.state()['runtime_lock']['tools']
        self.assertIn('book-cardification/scripts/worker.py', tools)
        self.assertIn('exam-paper-parser/scripts/worker.py', tools)

    def test_nondefault_vault_requires_explicit_expected_remote(self):
        with self.assertRaisesRegex(ValueError, 'expected-remote'):
            create_lock(self.source, self.vault, project_root=self.tools)
        with self.assertRaisesRegex(ValueError, 'expected remote'):
            create_lock(self.source, self.vault, expected_remote='https://github.com/a/wrong.git', project_root=self.tools)
        self.assertEqual(remote_identity('git@github.com:a/b.git'), remote_identity('https://github.com/a/b.git'))

    def test_state_target_edit_and_force_do_not_bypass_guard(self):
        s = self.state()
        s['target_vault'] = str(self.root)
        self.save(s)
        with self.assertRaisesRegex(RuntimeError, 'locked target'):
            advance_stage(self.run, STAGES[0], force=True)

    def test_source_and_remote_changes_block_execution(self):
        self.source.write_text('Changed mathematics')
        with self.assertRaisesRegex(RuntimeError, 'source_changed'):
            resume(self.run)
        subprocess.run(['git', '-C', str(self.vault), 'remote', 'set-url', 'origin', 'https://github.com/a/other.git'], check=True)
        self.assertIn('target_identity_changed', str(inspect_lock(self.state()['runtime_lock'])))

    def test_wrong_repository_is_rejected_before_gate_scans(self):
        wrong = self.root / 'wrong'
        wrong.mkdir()
        subprocess.run(['git', 'init', '-b', 'main', str(wrong)], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(wrong), 'remote', 'add', 'origin', self.remote], check=True)
        for result in (evaluate_gate2_linker(self.root/'missing.json', wrong, 'book', run_dir=self.run),
                       evaluate_gate3_final(wrong, system_name='book', run_dir=self.run)):
            self.assertFalse(result['passed'])
            self.assertEqual(result['score'], 0)
            self.assertEqual(result['blocking_issues'][0]['code'], 'run_identity_guard_failed')

    def test_gate_score_cannot_be_reused_for_another_lock(self):
        evidence = self.root / 'gate.json'
        evidence.write_text(json.dumps({'passed': True, 'target_identity': self.state()['runtime_lock']['target'],
                                        'run_lock_sha256': 'stale'}))
        with self.assertRaisesRegex(RuntimeError, 'Gate evidence'):
            advance_stage(self.run, STAGES[4], artifact=str(evidence), force=True)

    def test_resume_reuses_unchanged_command_and_saves_full_log(self):
        self.finish_triage()
        step = self.command(code="import pathlib; print('x'*12000); pathlib.Path(%r).write_text('{}')" % str(self.root/'review.json'))
        add_steps(self.run, [step])
        first = resume(self.run)
        self.assertEqual(first['metrics']['commands'], 2)
        second = resume(self.run)
        self.assertEqual(second['metrics']['commands'], 2)
        self.assertGreater(second['metrics']['cache_hits'], 0)
        self.assertLess(len(json.dumps(second)), 4000)
        self.assertGreater((self.run/'runtime/logs/review-1.log').stat().st_size, 12000)
        self.assertEqual(self.state()['route'], 'textbook-knowledge')

    def test_changed_cached_evidence_requires_review(self):
        self.finish_triage()
        step = self.command()
        add_steps(self.run, [step])
        resume(self.run)
        Path(step['outputs'][0]).write_text('{"unreviewed":true}')
        self.assertEqual(resume(self.run)['status'], 'evidence_changed')

    def test_curator_update_preserves_completed_source_stages(self):
        self.finish_triage()
        s = self.state()
        for stage in STAGES[1:7]:
            s['stages'][stage].update(status='passed', artifact='reviewed-evidence')
        self.save(s)
        worker = self.tools/'mathmap-curator-agent/scripts/worker.py'
        worker.write_text('version = 2\n')
        self.assertEqual(status(self.run)['guard']['first_affected_stage'], STAGES[5])
        with self.assertRaises(RuntimeError):
            resume(self.run)
        rebase_tools(self.run, 'Reviewed the requested Curator update')
        s = self.state()
        self.assertTrue(all(s['stages'][k]['status']=='passed' for k in STAGES[:5]))
        self.assertTrue(all(s['stages'][k]['status']=='pending' for k in STAGES[5:7]))
        self.assertEqual(s['stages'][STAGES[5]]['previous_evidence']['artifact'], 'reviewed-evidence')

    def test_approval_binds_source_inputs_command_and_destination(self):
        self.finish_triage()
        step = self.command(requires_approval={'action':'upload OCR','destination':'configured-service','scope':'selected source'})
        add_steps(self.run, [step])
        self.assertEqual(resume(self.run)['status'], 'awaiting_approval')
        approve_step(self.run, 'review', 'User explicitly approved this source and destination')
        resume(self.run)
        self.assertEqual(self.state()['execution']['results']['review']['status'], 'passed')

    def test_timeout_has_no_automatic_retry(self):
        self.finish_triage()
        add_steps(self.run, [self.command(code='import time; time.sleep(5)', timeout_seconds=0.15)])
        result = resume(self.run)
        self.assertEqual(result['status'], 'failed')
        self.assertIn('timeout', result['error'])
        count = summarize(self.run)['commands']
        self.assertEqual(resume(self.run)['status'], 'failed')
        self.assertEqual(summarize(self.run)['commands'], count)

    def test_zero_exit_with_failed_gate_is_not_success(self):
        self.finish_triage()
        path = str(self.root/'review.json')
        add_steps(self.run, [self.command(code="import pathlib; pathlib.Path(%r).write_text('{\"passed\":false}')" % path)])
        self.assertEqual(resume(self.run)['status'], 'failed')
        self.assertEqual(self.state()['stages'][STAGES[1]]['status'], 'pending')

    def test_attempt_limits_survive_explicit_invalidation(self):
        self.finish_triage()
        add_steps(self.run, [self.command(code='raise SystemExit(1)')])
        for _ in range(3):
            self.assertEqual(resume(self.run, retry=True)['status'], 'failed')
            invalidate(self.run, STAGES[1], 'Reviewed failure; retain the total attempt counter')
        self.assertEqual(resume(self.run, retry=True)['status'], 'attempt_limit')

    def test_usage_is_unknown_until_reported_and_never_double_counted(self):
        self.assertIsNone(summarize(self.run)['total_measured_tokens'])
        usage = dict(request_id='request-1', provider='fixture', stage=STAGES[1], input_tokens=100,
                     output_tokens=20, cached_input_tokens=60, reasoning_output_tokens=10)
        record_usage(self.run, **usage)
        record_usage(self.run, **usage)
        self.assertEqual(summarize(self.run)['total_measured_tokens'], 120)
        self.assertEqual(summarize(self.run)['measured_llm_requests'], 1)
        with self.assertRaises(ValueError):
            record_usage(self.run, **{**usage, 'input_tokens':101})
        with self.assertRaises(ValueError):
            record_usage(self.run, **{**usage, 'cached_input_tokens':101})

    def test_command_budget_stops_before_the_next_command(self):
        self.finish_triage()
        add_steps(self.run, [self.command()])
        append_event(self.run, {'kind':'command','step':'previous','outcome':'passed','elapsed_seconds':2,'output_bytes':0})
        set_limits(self.run, max_active_seconds=1)
        self.assertEqual(resume(self.run)['status'], 'budget_exhausted')
        self.assertFalse((self.root/'review.json').exists())

    def test_provider_receipts_survive_unparseable_answers_and_repeated_delivery(self):
        driver = Path(__file__).resolve().parents[3] / '弃用/book-llmwiki-chunks-agent/scripts'
        code = f"""import sys
sys.path.insert(0, {str(driver)!r})
from llm_driver import LLMConfig, invoke_llm_json
responses = [
    ('openai', {{'id': 'a', 'usage': {{'prompt_tokens': 100, 'completion_tokens': 17,
                                     'prompt_tokens_details': {{'cached_tokens': 40}}}}}}),
    ('gemini', {{'responseId': 'b', 'usageMetadata': {{'promptTokenCount': 30, 'cachedContentTokenCount': 5,
                     'candidatesTokenCount': 10, 'thoughtsTokenCount': 3}}}}),
    ('openai', {{'id': 'missing'}})]
for provider, response in responses:
    try:
        invoke_llm_json('lint', {{}}, cfg=LLMConfig(provider, 'fixture', 'fixture', 'https://fixture.invalid'),
                        transport=lambda *_: response)
    except ValueError:
        pass
"""
        for attempt in (1, 2):
            self.assertEqual(_execute(self.command(code=code), self.run, attempt)['returncode'], 0)
        counts = summarize(self.run)
        self.assertEqual(counts['measured_llm_requests'], 2)
        self.assertEqual(counts['by_stage'][STAGES[1]]['uncached_input_tokens'], 85)
        self.assertEqual(counts['output_tokens'], 30)
        record_usage(self.run, request_id='a', provider='openai', stage=STAGES[1],
                     input_tokens=100, output_tokens=17, cached_input_tokens=40)
        self.assertEqual(summarize(self.run)['measured_llm_requests'], 2)
        record_usage(self.run, request_id='c', provider='host', stage='review', input_tokens=5, output_tokens=2)
        self.assertIsNone(summarize(self.run)['uncached_input_tokens'])

    def test_executor_excludes_another_active_executor(self):
        with run_lock(self.run):
            with self.assertRaisesRegex(RuntimeError, 'active executor'):
                resume(self.run)

    def test_optional_stages_require_concrete_approval_payload(self):
        step = self.command()
        step['stage'] = STAGES[8]
        with self.assertRaisesRegex(ValueError, 'approval'):
            add_steps(self.run, [step])

    def test_review_handoff_does_not_fail_or_complete_the_semantic_stage(self):
        self.finish_triage()
        path = str(self.root/'review.json')
        code = "import pathlib; pathlib.Path(%r).write_text('{}'); raise SystemExit(2)" % path
        add_steps(self.run, [self.command(code=code, handoff_codes=[2], review_action='Fill the structure review JSON')])
        result = resume(self.run)
        self.assertEqual(result['status'], 'review_required')
        self.assertEqual(result['next_action'], 'Fill the structure review JSON')
        self.assertEqual(self.state()['stages'][STAGES[1]]['status'], 'pending')
        count = summarize(self.run)['commands']
        resume(self.run)
        self.assertEqual(summarize(self.run)['commands'], count)

    def test_stale_result_cannot_complete_a_stage(self):
        self.finish_triage()
        (self.root/'review.json').write_text('{}')
        add_steps(self.run, [self.command(code='pass', complete_stage=True)])
        result = resume(self.run)
        self.assertEqual(result['status'], 'failed')
        self.assertIn('not refreshed', result['error'])

    def test_excess_output_is_detected_even_when_the_command_exits_quickly(self):
        self.finish_triage()
        add_steps(self.run, [self.command(code="print('x'*10000)", max_log_bytes=100)])
        self.assertIn('output_limit', resume(self.run)['error'])

    def test_late_publish_tool_change_preserves_cached_upstream_commands(self):
        folder = self.tools/'plugins/mathmap/mathmap-pipeline-orchestrator/scripts'
        folder.mkdir(parents=True)
        worker = folder/'github_worklog.py'
        worker.write_text('version = 1\n')
        rebase_tools(self.run, 'Bind the newly installed publisher')
        self.finish_triage()
        worker.write_text('version = 2\n')
        self.assertEqual(status(self.run)['guard']['first_affected_stage'], STAGES[8])
        rebase_tools(self.run, 'Reviewed publication-only update')
        result = resume(self.run)
        self.assertEqual(result['guard']['ok'], True)
        self.assertEqual(result['metrics']['commands'], 1)

    def test_missing_program_is_a_logged_failure_not_a_running_checkpoint(self):
        self.finish_triage()
        step = self.command()
        step['argv'] = [str(self.root/'missing-program')]
        add_steps(self.run, [step])
        result = resume(self.run)
        self.assertEqual(result['status'], 'failed')
        self.assertIn('spawn_failed', result['error'])
        self.assertTrue(Path(result['log']).is_file())
        self.assertEqual(resume(self.run)['status'], 'failed')

    def test_legacy_run_cannot_silently_resume_through_the_new_executor(self):
        s = self.state()
        s.pop('runtime_lock')
        self.save(s)
        with self.assertRaisesRegex(ValueError, 'Legacy run'):
            resume(self.run)

    def test_review_next_action_survives_a_status_only_read(self):
        self.finish_triage()
        path = str(self.root/'review.json')
        code = "import pathlib; pathlib.Path(%r).write_text('{}'); raise SystemExit(2)" % path
        add_steps(self.run, [self.command(code=code, handoff_codes=[2], review_action='Review the prepared source boundaries')])
        resume(self.run)
        self.assertEqual(status(self.run)['next_action'], 'Review the prepared source boundaries')


    def test_live_gate_rechecks_current_vault_instead_of_reusing_a_passed_report(self):
        self.finish_triage()
        s = self.state()
        for stage in STAGES[1:4]:
            s['stages'][stage]['status'] = 'passed'
        self.save(s)
        source_record = self.vault/'Mathmap/.mathmap-linker/sources/fixture.json'
        source_record.parent.mkdir(parents=True)
        source_record.write_text('{"source_id":"fixture","source_format":"exercise-tree"}')
        imported = self.root/'import.json'
        imported.write_text('{"source_format":"exercise-tree","canvas_generated":false}')
        output = self.root/'gate2.json'
        scripts = str(Path(__file__).resolve().parents[1]/'scripts')
        code = ("import sys,json; from pathlib import Path; sys.path.insert(0,%r); "
                "from quality_gate import evaluate_gate2_linker; "
                "r=evaluate_gate2_linker(Path(%r),Path(%r),'fixture',run_dir=Path(%r)); "
                "Path(%r).write_text(json.dumps(r))") % (scripts,str(imported),str(self.vault),str(self.run),str(output))
        add_steps(self.run,[{'id':'gate2','stage':STAGES[4],'argv':[sys.executable,'-c',code],
                            'inputs':[str(imported)],'outputs':[str(output)],'result':str(output),'complete_stage':True}])
        first = resume(self.run)
        self.assertNotEqual(first['status'],'failed',first)
        self.assertTrue(json.loads(output.read_text())['passed'])
        source_record.unlink()
        second = resume(self.run)
        self.assertEqual(second['status'],'failed',second)
        self.assertFalse(json.loads(output.read_text())['passed'])
        self.assertEqual(self.state()['stages'][STAGES[4]]['status'],'pending')


if __name__ == '__main__':
    unittest.main()
