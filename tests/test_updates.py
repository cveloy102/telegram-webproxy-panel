import contextlib
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'panel'))
import updater as u


class Updates(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        for name, path in [('ROOT', self.root), ('KEY', self.root/'public.pem'), ('STATE', self.root/'state')]:
            stack.enter_context(patch.object(u, name, path))
        u.save('state', {'version': '0.7.0'})
        u.save('cache', {'tag':'v0.8.0', 'packaged':True, 'checked':int(time.time())})

    def test_select_latest_panel_only(self):
        def release(tag, draft=False, pre=False):
            return dict(tag_name=tag, draft=draft, prerelease=pre, assets=[])
        result = u.latest([release('desktop-v1.0.0'), release('v1.0.0', draft=True),
                           release('v0.11.0', pre=True), release('v0.9.0'), release('v0.10.0')])
        self.assertEqual(result['tag'], 'v0.10.0')
        self.assertFalse(result['packaged'])
        for bad in ['v0.1.0/path', 'main', 'v0.1.0-rc', 'v1.0.00']:
            with self.assertRaises(ValueError):
                u.version(bad)

    @patch.object(u, 'locked', contextlib.nullcontext)
    @patch('subprocess.run')
    def test_queue_checks_key_target_duplicate_and_downgrade(self, run):
        with self.assertRaises(ValueError):
            u.control('updates.start', 'v0.8.0')
        u.KEY.touch()
        with self.assertRaises(ValueError):
            u.control('updates.start', 'main')
        u.save('state', {'version':'0.9.0'})
        with self.assertRaises(ValueError):
            u.control('updates.start', 'v0.8.0')
        run.assert_not_called()
        u.save('state', {'version':'0.7.0'})
        self.assertEqual(u.control('updates.start', 'v0.8.0')['job']['status'], 'queued')
        with self.assertRaises(ValueError):
            u.control('updates.start', 'v0.8.0')
        run.assert_called_once_with(['systemctl','start','--no-block',u.SERVICE], check=True, timeout=10)
        u.progress(9)
        u.finish('rollback')
        self.assertEqual(u.status()['history'][0]['status'], 'rollback')

    @patch.object(u, 'locked', contextlib.nullcontext)
    def test_failed_check_preserves_cache_but_blocks_start(self):
        u.KEY.touch()
        with patch.object(u, 'download', side_effect=OSError), patch('time.time', return_value=time.time()+70):
            u.refresh()
        self.assertEqual(u.status()['tag'], 'v0.8.0')
        self.assertTrue(u.status()['error'])
        with self.assertRaises(ValueError):
            u.control('updates.start', 'v0.8.0')

    @patch.object(u, 'locked', contextlib.nullcontext)
    def test_worker_outcomes(self):
        for step, expected in [(7,'failed'), (8,'https'), (9,'rollback_failed'), (10,'rollback'), (0,'success')]:
            u.save('state', {'version':'0.7.0'})
            u.save('job', dict(started=int(time.time()), status='queued', target='v0.8.0'))
            def installer(args, **kwargs):
                self.assertIn('--signed-target',args)
                self.assertIn('v0.8.0',args)
                if step:
                    u.progress(step)
                    raise subprocess.CalledProcessError(1,args)
                u.save('state',dict(version='0.8.0',revision='a'*40,phase='complete'))
            with self.subTest(step=step), contextlib.ExitStack() as stack:
                stack.enter_context(patch('tempfile.TemporaryDirectory',return_value=contextlib.nullcontext(self.root)))
                stack.enter_context(patch.object(u,'unpack',return_value=(self.root,'a'*40)))
                stack.enter_context(patch('subprocess.run',side_effect=installer))
                stack.enter_context(patch('shutil.disk_usage')).return_value.free = 5 * 1024**3
                with self.assertRaises(subprocess.CalledProcessError) if step else contextlib.nullcontext():
                    u.run()
                self.assertEqual(u.status()['job']['status'], expected)

    def test_crashed_service(self):
        u.save('job', dict(started=time.time()-60, status='running'))
        with patch('subprocess.run', return_value=subprocess.CompletedProcess([],3)):
            self.assertEqual(u.status()['job']['status'], 'interrupted')

    @unittest.skipUnless(shutil.which('openssl'), 'OpenSSL required')
    def test_real_signature_and_corrupt_assets(self):
        key = str(self.root/'private')
        subprocess.run(['openssl','genpkey','-algorithm','ED25519','-out',key], check=True)
        subprocess.run(['openssl','pkey','-in',key,'-pubout','-out',str(u.KEY)], check=True)
        data = b'test package'
        manifest = json.dumps(dict(repository=u.REPO, tag='v0.8.0', revision='a'*40,
                                   sha256=hashlib.sha256(data).hexdigest())).encode()
        (self.root/'meta').write_bytes(manifest)
        sig = subprocess.check_output(['openssl','pkeyutl','-sign','-inkey',key,'-rawin','-in',str(self.root/'meta')])
        with patch.object(u,'download',side_effect=[manifest,sig,data]):
            self.assertEqual(u.verified_archive('v0.8.0',self.root)[0].read_bytes(),data)
        with patch.object(u,'download',side_effect=[manifest,sig,data+b'!']), self.assertRaises(ValueError):
            u.verified_archive('v0.8.0',self.root)
        with patch.object(u,'download',side_effect=[manifest,sig]), self.assertRaises(ValueError):
            u.verified_archive('v0.9.0',self.root)
        with patch.object(u,'download',side_effect=[manifest+b' ',sig]), self.assertRaises(subprocess.CalledProcessError):
            u.verified_archive('v0.8.0',self.root)
