"""End-to-end supervisor tests using only temporary files and the local fake CLI.

Run from the supervisor root with `python -B -m unittest discover -s tests -v`.
No test invokes real Codex, guest controls, or network.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from fixture import create_fixture

PROJECT = Path(__file__).resolve().parents[1]
AGENCY = PROJECT / 'agency.py'


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='supervisor test ')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = create_fixture(self.root)
        self.source = self.root / 'source'
        self.state_path = self.root / 'state' / 'state.json'
        self.control_path = self.root / 'fake-control.json'
        self.trace_path = self.root / 'fake-trace.jsonl'
        self.control()
        self.env = os.environ.copy()
        self.env.update(FAKE_CODEX_CONTROL=str(self.control_path),
                        FAKE_CODEX_TRACE=str(self.trace_path), PYTHONDONTWRITEBYTECODE='1')

    def control(self, **values):
        self.control_path.write_text(json.dumps(values), encoding='utf-8')

    def update_config(self, **values):
        config = json.loads(self.config.read_text(encoding='utf-8'))
        config.update(values)
        self.config.write_text(json.dumps(config, indent=2), encoding='utf-8')

    def command(self, *args):
        return [sys.executable, '-B', str(AGENCY), '--config', str(self.config), *args]

    def cli(self, *args, timeout=90, check=False):
        result = subprocess.run(self.command(*args), cwd=PROJECT, env=self.env,
                                capture_output=True, text=True, timeout=timeout)
        if check:
            self.assertEqual(result.returncode, 0, result.stdout + '\n' + result.stderr)
        return result

    def state(self):
        return json.loads(self.state_path.read_text(encoding='utf-8'))

    def trace(self):
        if not self.trace_path.exists():
            return []
        return [json.loads(line) for line in self.trace_path.read_text(encoding='utf-8').splitlines()]

    @staticmethod
    def packet(entry):
        return json.loads(entry['prompt'].split('BEGIN_PACKET\n', 1)[1].split('\nEND_PACKET', 1)[0])

    def check_task(self, task):
        env = dict(self.env, AGENCY_TASK_ID=task)
        return subprocess.run([sys.executable, '-B', str(self.root / 'check.py'), str(self.source)],
                              env=env, capture_output=True, text=True, timeout=20)

    def wait_for_role(self, proc, role, timeout=30):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if any(entry['role'] == role for entry in self.trace()):
                return
            if proc.poll() is not None:
                out, err = proc.communicate()
                self.fail(f'run exited before {role}: {proc.returncode}\n{out}\n{err}')
            time.sleep(0.05)
        self.fail(f'timed out waiting for {role}')

    def start_owned(self, *args):
        proc = subprocess.Popen(self.command(*args), cwd=PROJECT, env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        def cleanup():
            if proc.poll() is None:
                proc.kill()  # Only the exact test-owned supervisor process.
            proc.communicate(timeout=15)
        self.addCleanup(cleanup)
        return proc

    def test_fresh_cycles_carry_only_durable_evidence_and_bounded_packets(self):
        self.assertNotEqual(self.check_task('T-ADD').returncode, 0)
        self.assertNotEqual(self.check_task('T-MUL').returncode, 0)
        self.cli('run', '--cycles', '1', check=True)
        self.assertEqual(self.check_task('T-ADD').returncode, 0)
        self.assertNotEqual(self.check_task('T-MUL').returncode, 0)
        # Raw history is deliberately large and contains a unique sentinel.
        large = self.root / 'state' / 'raw-history.jsonl'
        large.write_text('DO-NOT-INJECT-RAW-HISTORY\n' * 100_000, encoding='utf-8')
        self.cli('resume', '--cycles', '1', check=True)
        self.assertEqual(self.check_task('T-MUL').returncode, 0)
        entries = self.trace()
        plans = [entry for entry in entries if entry['role'] == 'plan']
        self.assertEqual(len(plans), 2, entries)
        self.assertNotEqual(plans[0]['thread_id'], plans[1]['thread_id'])
        self.assertEqual(len({e['thread_id'] for e in entries}), len(entries))
        roles = [e['role'] for e in entries]
        for offset in (0, 9):
            self.assertEqual(roles[offset], 'plan')
            self.assertEqual(set(roles[offset + 1:offset + 3]), {'research', 'review'})
            self.assertEqual(roles[offset + 3:offset + 9],
                             ['synthesize', 'repair', 'preflight', 'integrate', 'verify', 'close'])
        second = self.packet(plans[1])
        second_text = plans[1]['prompt']
        self.assertIn('T-MUL', second_text)
        self.assertIn('T-ADD', second_text)
        self.assertNotIn('DO-NOT-INJECT-RAW-HISTORY', second_text)
        previous = second['project']['decisions'][0]
        self.assertEqual(previous['test_id'], 'T-ADD')
        check = previous['validation']['validation_commands']
        self.assertEqual(check['exit_codes'], [0])
        self.assertTrue(Path(check['evidence_path']).is_file())
        for entry in entries:
            self.assertLessEqual(len(entry['prompt'].encode('utf-8')), 20000)
            self.assertNotIn('transient-private-marker-', entry['prompt'])
            self.assertNotIn('resume', entry['args'])
            self.assertNotIn('fork', entry['args'])
        self.assertLess(abs(len(plans[0]['prompt']) - len(plans[1]['prompt'])), 6000)
        state = self.state()
        self.assertIn('T-ADD', json.dumps(state['decisions']))
        self.assertIn('T-MUL', json.dumps(state['decisions']))
        self.assertTrue(state['checkpoint'])
        self.assertIn('identity', second)

    def test_invalid_and_duplicate_results_never_promote(self):
        for phase, kind in [('review', 'invalid_json'), ('review', 'duplicate_finding'),
                            ('plan', 'extra_field'), ('repair', 'wrong_ids'),
                            ('research', 'unlisted_source'), ('synthesize', 'wrong_task'),
                            ('synthesize', 'wrong_ids'), ('preflight', 'wrong_ids'),
                            ('integrate', 'wrong_ids'), ('close', 'wrong_ids'),
                            ('verify', 'wrong_ids'), ('review', 'exit'),
                            ('review', 'duplicate_thread'), ('review', 'missing_thread'),
                            ('review', 'malformed_event'), ('review', 'missing_complete'),
                            ('plan', 'duplicate_key')]:
            with self.subTest(phase=phase, kind=kind):
                # Each scenario has an independent fixture and state.
                with tempfile.TemporaryDirectory(prefix='bad output ') as directory:
                    old_config, old_state = self.config, self.state_path
                    self.config = create_fixture(directory)
                    self.state_path = Path(directory) / 'state' / 'state.json'
                    self.control(bad_phase=phase, bad_kind=kind)
                    self.cli('run', '--cycles', '1')
                    state = self.state()
                    self.assertFalse(state.get('decisions'), state)
                    self.config, self.state_path = old_config, old_state

    def test_deferred_or_rejected_wave_never_promotes(self):
        for phase, kind, last in [('synthesize', 'defer', 'synthesize'),
                                  ('preflight', 'reject', 'preflight'),
                                  ('integrate', 'reject', 'integrate'),
                                  ('close', 'reject', 'close')]:
            with self.subTest(phase=phase), tempfile.TemporaryDirectory(prefix='wave reject ') as directory:
                old_config, old_state = self.config, self.state_path
                self.config = create_fixture(directory)
                self.state_path = Path(directory) / 'state' / 'state.json'
                self.control(bad_phase=phase, bad_kind=kind)
                self.cli('run', '--cycles', '1', check=True)
                self.assertEqual(self.trace()[-1]['role'], last)
                self.assertFalse(self.state()['decisions'])
                self.assertNotEqual(self.check_task('T-ADD').returncode, 0)
                self.config, self.state_path = old_config, old_state

    def test_reused_coordinator_thread_across_cycles_is_rejected(self):
        self.control(plan_thread_id='same-coordinator-thread')
        self.cli('run', '--cycles', '1', check=True)
        self.cli('resume', '--cycles', '1')
        self.assertEqual(self.check_task('T-ADD').returncode, 0)
        self.assertNotEqual(self.check_task('T-MUL').returncode, 0)
        self.assertNotIn('T-MUL', {d.get('task_id') for d in self.state()['decisions']})

    def test_three_distinct_failed_fixes_escalate_and_other_work_continues(self):
        self.control(repair_fail=['T-ADD'])
        self.cli('run', '--cycles', '4', check=True)
        state = self.state()
        attempts = state['attempts']['T-ADD']
        self.assertEqual(len(attempts), 3, state)
        self.assertEqual(len({a['hypothesis'] for a in attempts}), 3)
        plans = [self.packet(e) for e in self.trace() if e['role'] == 'plan']
        rejected = plans[-1]['project']['recent_rejections']
        self.assertEqual([r['task_id'] for r in rejected], ['T-ADD'] * 3)
        self.assertEqual(len(state['rejections']), 3)
        self.assertNotEqual(self.check_task('T-ADD').returncode, 0)
        self.assertEqual(self.check_task('T-MUL').returncode, 0)
        self.assertIn('T-ADD', json.dumps(state).lower().upper())

    def test_repeated_identical_hypothesis_does_not_spin(self):
        self.control(repair_fail=['T-ADD'], same_hypothesis=True)
        self.cli('run', '--cycles', '5')
        entries = [e for e in self.trace() if e['role'] == 'repair']
        self.assertLess(len(entries), 5, 'identical failed hypotheses should be blocked')
        self.assertNotEqual(self.check_task('T-ADD').returncode, 0)
        self.assertEqual(self.check_task('T-MUL').returncode, 0)

    def test_stop_active_work_and_resume_with_new_context(self):
        self.control(sleep_phase='review', sleep_seconds=45)
        proc = self.start_owned('run', '--cycles', '2')
        self.wait_for_role(proc, 'review')
        self.cli('stop', check=True)
        proc.communicate(timeout=20)
        self.assertFalse(any(e['role'] == 'repair' for e in self.trace()))
        before = len(self.trace())
        time.sleep(0.2)
        self.assertEqual(len(self.trace()), before)
        self.assertFalse(self.state().get('decisions'))
        self.control()
        self.cli('resume', '--cycles', '1', check=True)
        self.assertEqual(self.check_task('T-ADD').returncode, 0)
        self.assertEqual(len({e['thread_id'] for e in self.trace()}), len(self.trace()))

    def test_parallel_investigators_stop_and_resume_safely(self):
        self.control(sleep_phases=['research', 'review'], sleep_seconds=45)
        proc = self.start_owned('run', '--cycles', '1')
        self.wait_for_role(proc, 'research')
        self.wait_for_role(proc, 'review')
        status = json.loads(self.cli('status', check=True).stdout)
        self.assertEqual(status['phase'], 'investigate')
        self.assertEqual(set(status['workers']), {'research', 'review'})
        self.cli('stop', check=True)
        proc.communicate(timeout=20)
        self.assertEqual(json.loads(self.cli('status', check=True).stdout)['status'], 'stopped')
        self.assertFalse(self.state()['decisions'])
        self.assertFalse(any(e['role'] == 'repair' for e in self.trace()))
        self.control()
        self.cli('resume', '--cycles', '1', check=True)
        self.assertEqual(self.check_task('T-ADD').returncode, 0)

    def test_duplicate_parallel_worker_threads_are_rejected(self):
        self.control(shared_worker_thread_id='same-worker-thread')
        result = self.cli('run', '--cycles', '1')
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(self.state()['decisions'])
        registry = (self.root / 'state' / 'threads.jsonl').read_text(encoding='utf-8').splitlines()
        ids = [json.loads(line)['thread_id'] for line in registry]
        self.assertEqual(len(ids), len(set(ids)))

    def test_interrupt_signal_stops_owned_workers(self):
        self.control(sleep_phases=['research', 'review'], sleep_seconds=45)
        # Deliver Python's SIGINT to this exact test-owned supervisor process.
        script = '''
import _thread, json, pathlib, sys, threading, time
import agency
trace = pathlib.Path(sys.argv[2])
def interrupt_when_workers_start():
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if trace.exists() and '"review"' in trace.read_text(encoding='utf-8'):
            _thread.interrupt_main()
            return
        time.sleep(.05)
threading.Thread(target=interrupt_when_workers_start, daemon=True).start()
raise SystemExit(agency.main(['--config', sys.argv[1], 'run', '--cycles', '2']))
'''
        result = subprocess.run([sys.executable, '-B', '-c', script, str(self.config), str(self.trace_path)],
                                cwd=PROJECT, env=self.env, capture_output=True, text=True, timeout=25)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.state()['status'], 'stopped')
        self.assertFalse(self.state()['decisions'])
        self.assertEqual(json.loads((self.root / 'state/control.json').read_text(encoding='utf-8'))['signal'], 'stop')

    def test_lock_excludes_second_supervisor_and_pause(self):
        self.control(sleep_phase='review', sleep_seconds=45)
        proc = self.start_owned('run', '--cycles', '2')
        self.wait_for_role(proc, 'review')
        # The concurrent researcher may start after the reviewer. A second
        # coordinator would add a plan, regardless of worker start order.
        count = sum(e['role'] == 'plan' for e in self.trace())
        second = self.cli('run', '--cycles', '1', timeout=15)
        self.assertNotEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual(sum(e['role'] == 'plan' for e in self.trace()), count)
        self.cli('pause', check=True)
        proc.communicate(timeout=20)
        self.assertFalse(self.state().get('decisions'))
        self.cli('status', check=True)

    def test_crashed_supervisor_releases_lock_and_preserves_trace(self):
        self.control(sleep_phase='review', sleep_seconds=2)
        proc = self.start_owned('run', '--cycles', '1')
        self.wait_for_role(proc, 'review')
        proc.kill()  # Simulate a crash of this test's exact owned supervisor.
        proc.communicate(timeout=20)
        time.sleep(2.2)  # The fake read-only child has a finite lifetime.
        self.control()
        self.cli('resume', '--cycles', '1', check=True)
        self.assertEqual(self.check_task('T-ADD').returncode, 0)
        self.assertGreater(len(self.trace()), 4)

    def test_changed_source_requires_explicit_reconciliation(self):
        self.cli('run', '--cycles', '1', check=True)
        with (self.source / 'calc.py').open('a', encoding='utf-8') as f:
            f.write('\n# external change\n')
        old_count = len(self.trace())
        result = self.cli('resume', '--cycles', '1')
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.trace()), old_count)
        self.cli('reconcile', '--acknowledge', check=True)
        self.cli('resume', '--cycles', '1', check=True)
        self.assertEqual(self.check_task('T-MUL').returncode, 0)

    def test_scope_and_identity_changes_cannot_promote(self):
        for phase, filename in [('review', 'calc.py'), ('repair', 'unowned.py'),
                                ('verify', 'calc.py')]:
            with self.subTest(phase=phase):
                with tempfile.TemporaryDirectory(prefix='scope violation ') as directory:
                    old_config, old_state = self.config, self.state_path
                    self.config = create_fixture(directory)
                    self.state_path = Path(directory) / 'state' / 'state.json'
                    original = (Path(directory) / 'source' / 'calc.py').read_bytes()
                    self.control(mutate_phase=phase, mutate_file=filename)
                    self.cli('run', '--cycles', '1')
                    self.assertFalse(self.state().get('decisions'))
                    self.assertEqual((Path(directory) / 'source' / 'calc.py').read_bytes(), original)
                    self.assertFalse((Path(directory) / 'source' / 'unowned.py').exists())
                    self.config, self.state_path = old_config, old_state

    def test_concurrent_external_edit_is_never_overwritten(self):
        self.control(sleep_phase='review', sleep_seconds=1)
        proc = self.start_owned('run', '--cycles', '1')
        self.wait_for_role(proc, 'review')
        with (self.source / 'calc.py').open('a', encoding='utf-8') as stream:
            stream.write('\n# user edit while candidate was staged\n')
        edited = (self.source / 'calc.py').read_bytes()
        proc.communicate(timeout=30)
        self.assertEqual((self.source / 'calc.py').read_bytes(), edited)
        self.assertFalse(self.state().get('decisions'))

    def test_validator_cannot_change_the_candidate_it_validates(self):
        original = (self.source / 'calc.py').read_bytes()
        # A test that mutates source after the check must invalidate its own proof.
        mutation = "from pathlib import Path; p=Path('calc.py'); p.write_text(p.read_text()+'\\n# changed after validation\\n')"
        self.update_config(validation_commands=[[sys.executable, '-B', '-c', mutation]])
        self.cli('run', '--cycles', '1')
        self.assertFalse(self.state().get('decisions'))
        self.assertEqual((self.source / 'calc.py').read_bytes(), original)

    def test_known_blocker_is_skipped_without_spinning(self):
        self.update_config(blockers=[{'id': 'T-ADD', 'reason': 'fixture prerequisite unavailable'}])
        self.cli('run', '--cycles', '2', check=True)
        plans = [self.packet(e) for e in self.trace() if e['role'] == 'plan']
        self.assertEqual(len(plans), 1)
        self.assertEqual([t['id'] for t in plans[0]['project']['ready_tasks']], ['T-MUL'])
        self.assertNotEqual(self.check_task('T-ADD').returncode, 0)
        self.assertEqual(self.check_task('T-MUL').returncode, 0)
        self.assertIn('fixture prerequisite unavailable', json.dumps(self.state()))





    def test_all_blocked_work_starts_no_model(self):
        self.update_config(blockers=[{'id': 'T-ADD', 'reason': 'missing prerequisite'},
                                     {'id': 'T-MUL', 'reason': 'missing prerequisite'}])
        self.cli('run', '--cycles', '5', check=True)
        self.assertEqual(self.trace(), [])

    def test_existing_attempt_budget_escalates_without_repeating(self):
        tasks_path = self.root / 'tasks.json'
        tasks = json.loads(tasks_path.read_text(encoding='utf-8'))
        tasks[0]['prior_attempts'] = 3
        tasks_path.write_text(json.dumps(tasks), encoding='utf-8')
        self.cli('run', '--cycles', '2', check=True)
        plans = [self.packet(e) for e in self.trace() if e['role'] == 'plan']
        self.assertEqual(len(plans), 1)
        self.assertEqual([t['id'] for t in plans[0]['project']['ready_tasks']], ['T-MUL'])
        self.assertNotEqual(self.check_task('T-ADD').returncode, 0)
        self.assertEqual(self.check_task('T-MUL').returncode, 0)

    def test_verification_only_task_requires_independent_evidence(self):
        tasks_path = self.root / 'tasks.json'
        tasks = json.loads(tasks_path.read_text(encoding='utf-8'))[:1]
        tasks[0]['verification_only'] = True
        tasks_path.write_text(json.dumps(tasks), encoding='utf-8')
        source = self.source / 'calc.py'
        source.write_text(source.read_text(encoding='utf-8').replace('return a - b', 'return a + b'),
                          encoding='utf-8')
        self.cli('run', '--cycles', '1', check=True)
        roles = [e['role'] for e in self.trace()]
        self.assertEqual(roles[0], 'plan')
        self.assertEqual(set(roles[1:3]), {'research', 'review'})
        self.assertEqual(roles[3:], ['synthesize', 'preflight', 'integrate', 'verify', 'close'])
        self.assertEqual(self.check_task('T-ADD').returncode, 0)
        self.assertEqual(self.state()['decisions'][0]['task_id'], 'T-ADD')


if __name__ == '__main__':
    unittest.main()
