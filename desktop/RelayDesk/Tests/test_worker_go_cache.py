"""Offline regression: the embedded panel worker must also support older pinned installers."""
import contextlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'App' / 'Remote'))
import bridge


class WorkerGoCache(unittest.TestCase):
    def setUp(self):
        stack = self.stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.scratch = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(bridge, 'BUILD_TMP', self.scratch))
        stack.enter_context(patch.dict(os.environ))
        for key in ('HOME', 'GOPATH', 'GOCACHE', 'GOMODCACHE'):
            os.environ.pop(key, None)
        self.q = {'task': 'panel', 'config': {'mode': 'update', 'exitIp': ''}}
        self.host = {'role': 'panel', 'phase': 'preparing'}
        stack.enter_context(patch.object(bridge, 'guard', return_value=self.host))
        stack.enter_context(patch.object(bridge, 'progress'))
        stack.enter_context(patch.object(bridge, 'source', return_value=contextlib.nullcontext((types.SimpleNamespace(run=Mock()), self.scratch))))
        self.validate = stack.enter_context(patch.object(bridge, 'validate'))
        self.install = stack.enter_context(patch.object(bridge, 'install'))
        self.control = stack.enter_context(patch.object(bridge, 'control'))

    def test_child_of_panel_worker_inherits_private_writable_go_paths_without_home(self):
        def old_installer(*_):
            # The pinned Go runner passes env=None. Use a harmless child process
            # to exercise the same inheritance without Go, real services or a VPS.
            script = "import json,os;print(json.dumps([os.environ[k] for k in ('GOPATH','GOMODCACHE','GOCACHE')]))"
            result = subprocess.run([sys.executable, '-I', '-B', '-c', script], check=True,
                                    capture_output=True, text=True, timeout=15, env=None)
            paths = [Path(p) for p in json.loads(result.stdout)]
            root = paths[0].parent
            self.assertEqual(root.parent, self.scratch)
            self.assertEqual(paths, [root / 'gopath', root / 'gopath' / 'pkg' / 'mod', root / 'cache'])
            if os.name == 'posix':
                self.assertEqual(root.stat().st_mode & 0o077, 0)
            for path in paths:
                self.assertTrue(path.is_absolute() and path.is_dir())
                (path / 'probe').write_bytes(b'ok')
        self.install.side_effect = old_installer
        bridge.execute(self.q)
        self.install.assert_called_once()
        self.validate.assert_called_once()
        self.control.assert_not_called()
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertTrue(all(k not in os.environ for k in ('GOPATH', 'GOMODCACHE', 'GOCACHE')))

    def test_failure_does_not_change_parent_cache_or_enable_cascade(self):
        original = self.scratch / 'previous'
        original.mkdir()
        (original / 'untouched').write_bytes(b'keep')
        os.environ['GOPATH'] = str(original)
        def fail(*_):
            self.assertNotEqual(Path(os.environ['GOPATH']), original)
            raise RuntimeError('mock build failed')
        self.install.side_effect = fail
        with self.assertRaisesRegex(RuntimeError, 'mock build failed'):
            bridge.execute(self.q)
        self.assertEqual(os.environ['GOPATH'], str(original))
        self.assertNotIn('GOCACHE', os.environ)
        self.assertNotIn('GOMODCACHE', os.environ)
        self.assertEqual(list(self.scratch.iterdir()), [original])
        self.assertEqual((original / 'untouched').read_bytes(), b'keep')
        self.control.assert_not_called()

    def test_guard_failure_precedes_workspace_and_install(self):
        with patch.object(bridge, 'guard', side_effect=ValueError('changed peer')), patch.object(bridge, 'panel_go_cache') as cache:
            with self.assertRaisesRegex(ValueError, 'changed peer'):
                bridge.execute(self.q)
            cache.assert_not_called()
            self.install.assert_not_called()


class PartialPanelStop(unittest.TestCase):
    stop = ('systemctl', 'stop', 'relay-panel', 'relay-helper')

    def setUp(self):
        self.original = Mock()
        self.installer = types.SimpleNamespace(run=self.original)
        self.cfg = {'mode': 'update'}
        self.host = {'role': 'panel', 'phase': 'preparing'}

    def context(self):
        return bridge.partial_panel_stop(self.installer, self.cfg, self.host)

    @staticmethod
    def state(name, active='inactive', code=0):
        return types.SimpleNamespace(stdout=f'LoadState={name}\nActiveState={active}\n', returncode=code)

    def test_only_loaded_unit_stops_before_backup(self):
        for states, expected in (([('not-found', 'inactive'), ('loaded', 'active')], ['relay-helper']),
                                 ([('loaded', 'active'), ('not-found', 'failed')], ['relay-panel']),
                                 ([('loaded', 'inactive'), ('loaded', 'active')], ['relay-panel', 'relay-helper'])):
            with self.subTest(states=states):
                self.original.reset_mock()
                results = [self.state(*v) for v in states]
                with patch.object(bridge.subprocess, 'run', side_effect=results) as show, self.context():
                    self.installer.run(*self.stop)
                for call, unit in zip(show.call_args_list, ('relay-panel.service', 'relay-helper.service')):
                    self.assertEqual(call.args[0], ['systemctl', 'show', '-p', 'LoadState', '-p', 'ActiveState', unit])
                self.assertEqual(show.call_count, 2)
                self.original.assert_called_once_with('systemctl', 'stop', *expected)
                self.assertIs(self.installer.run, self.original)

    def test_both_missing_do_not_run_empty_stop_or_skip_backup(self):
        with patch.object(bridge.subprocess, 'run', side_effect=[self.state('not-found'), self.state('not-found', 'failed')]), self.context():
            self.installer.run(*self.stop)
            self.original.assert_not_called()
            self.installer.run('another', 'step')
        self.original.assert_called_once_with('another', 'step')

    def test_only_the_first_prebackup_stop_is_adapted(self):
        with patch.object(bridge.subprocess, 'run', return_value=self.state('not-found')) as show, self.context():
            self.installer.run(*self.stop)
            self.original.assert_not_called()
            self.installer.run(*self.stop)
            self.original.assert_called_once_with(*self.stop)
            self.assertEqual(show.call_count, 2)

    def test_unknown_state_or_probe_error_fails_before_any_stop(self):
        for bad in (self.state('', code=1), self.state('not-found', code=1),
                    self.state('not-found', code=4), self.state('loaded', code=4),
                    self.state('masked'), self.state('loaded', 'unknown'),
                    self.state('not-found', 'active'), self.state('not-found', 'activating'),
                    self.state('not-found', 'unknown'),
                    types.SimpleNamespace(stdout='LoadState=not-found\n', returncode=0),
                    types.SimpleNamespace(stdout='LoadState=not-found\nLoadState=loaded\n', returncode=0),
                    types.SimpleNamespace(stdout='LoadState=loaded\nActiveState=active\nunexpected\n', returncode=0),
                    types.SimpleNamespace(stdout='', returncode=1)):
            with self.subTest(bad=bad), patch.object(bridge.subprocess, 'run', side_effect=[self.state('loaded'), bad]):
                with self.assertRaises(ValueError), self.context():
                    self.installer.run(*self.stop)
                self.original.assert_not_called()
                self.assertIs(self.installer.run, self.original)

    def test_real_stop_errors_propagate(self):
        self.original.side_effect = RuntimeError('stop failed')
        with patch.object(bridge.subprocess, 'run', return_value=self.state('loaded')):
            with self.assertRaisesRegex(RuntimeError, 'stop failed'), self.context():
                self.installer.run(*self.stop)
        self.assertIs(self.original, self.installer.run)

    def test_complete_panel_and_other_modes_are_unmodified(self):
        for mode, phase in [('update', 'complete'), ('update', 'https-pending'), ('install', 'preparing'), ('add', 'preparing')]:
            self.cfg['mode'], self.host['phase'] = mode, phase
            with self.subTest(mode=mode, phase=phase), patch.object(bridge.subprocess, 'run') as show, self.context():
                self.assertIs(self.installer.run, self.original)
                self.installer.run(*self.stop)
                show.assert_not_called()
                self.original.assert_called_once_with(*self.stop)
                self.original.reset_mock()

    def test_unknown_stop_and_restart_untouched(self):
        with patch.object(bridge.subprocess, 'run') as show, self.context():
            self.installer.run('systemctl', 'stop', 'other.service')
            self.original.assert_called_with('systemctl', 'stop', 'other.service')
            self.original.side_effect = RuntimeError('restart failed')
            with self.assertRaisesRegex(RuntimeError, 'restart failed'):
                self.installer.run('systemctl', 'restart', 'relay-helper', 'relay-panel')
            show.assert_not_called()


class ResumeExitInspection(unittest.TestCase):
    def setUp(self):
        stack = self.stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.q = {'task': 'validate', 'config': {'mode': 'update', 'exitIp': '8.8.8.8'},
                  'resumeEntryOnly': True, 'exitNode': True, 'revision': 'a' * 40, 'version': 'mock'}
        self.host = {'role': 'exit'}
        self.guard = stack.enter_context(patch.object(bridge, 'guard', return_value=self.host))
        self.active = stack.enter_context(patch.object(bridge, 'active', return_value=True))
        self.source = stack.enter_context(patch.object(bridge, 'source'))

    def test_existing_exit_inspected_without_downloading_pinned_source(self):
        self.assertEqual(bridge.execute(self.q), 'Готово')
        self.guard.assert_called_once_with(self.q)
        self.active.assert_called_once_with('relay-cascade-exit')
        self.source.assert_not_called()

    def test_guard_error_stops_inspection(self):
        self.guard.side_effect = ValueError('changed peer')
        with self.assertRaisesRegex(ValueError, 'changed peer'):
            bridge.execute(self.q)
        self.source.assert_not_called()
        self.active.assert_not_called()

    def test_new_or_panel_node_cannot_be_an_existing_exit(self):
        for role in ('new', 'panel'):
            self.host['role'] = role
            with self.subTest(role=role), self.assertRaises(ValueError):
                bridge.execute(self.q)
        self.source.assert_not_called()
        self.active.assert_not_called()

    def test_inactive_exit_errors(self):
        self.active.return_value = False
        with self.assertRaises(ValueError):
            bridge.execute(self.q)
        self.active.assert_called_once_with('relay-cascade-exit')
        self.source.assert_not_called()

    def test_invalid_revision_or_missing_exit_ip_rejected(self):
        self.q['revision'] = '../invalid'
        with self.assertRaises(ValueError):
            bridge.execute(self.q)
        self.q['revision'] = 'a' * 40
        self.q['config']['exitIp'] = ''
        with self.assertRaises(ValueError):
            bridge.execute(self.q)
        self.source.assert_not_called()
        self.active.assert_not_called()

    def test_other_modes_flags_roles_and_tasks_keep_source_path(self):
        self.source.side_effect = RuntimeError('original source path')
        variants = [
            {'resumeEntryOnly': False},
            {'resumeEntryOnly': 'true'},
            {'exitNode': False},
            {'config': dict(self.q['config'], mode='install')},
            {'config': dict(self.q['config'], mode='add')},
            {'task': 'monitor'},
        ]
        for change in variants:
            with self.subTest(change=change), patch.object(bridge, 'progress'):
                request = {**self.q, **change}
                self.source.reset_mock()
                with self.assertRaisesRegex(RuntimeError, 'original source path'):
                    bridge.execute(request)
                self.source.assert_called_once_with(request)


if __name__ == '__main__':
    unittest.main()
