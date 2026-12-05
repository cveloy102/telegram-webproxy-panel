"""qWDTT component without a real wdtt-server: controller, installer pieces, cascade rules and backups."""
import io
import json
import os
import shutil
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import urllib.parse

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'panel'), str(ROOT)]
import qwdtt_control as control
import qwdtt_install
import cascade_network


class FakeAdmin:
    """The upstream admin API semantics the panel relies on, in memory."""
    def __init__(self):
        self.rows = {}
        self.calls = []

    def view(self, password):
        return {'password': password, **self.rows[password]}

    def call(self, action='', data=None):
        self.calls.append((action, dict(data or {})))
        if action == '' and data is None:
            return {'passwords': [self.view(p) for p in self.rows]}
        if action == '':
            password = 'pw%04d' % len(self.rows)
            self.rows[password] = {'label': data['label'], 'vk_hash': data['vk_hash'], 'max_devices': data['max_devices'],
                                   'device_ids': [], 'expires_at': int(time.time()) + data['days'] * 86400,
                                   'is_deactivated': False, 'down_bytes': 0, 'up_bytes': 0, 'active_devices': 0}
            return self.view(password)
        password = data['password']
        if password not in self.rows:raise ValueError('Профиль уже удалён или истёк. Обнови список.')
        row = self.rows[password]
        if action == 'delete':
            del self.rows[password];return {'deleted': True}
        if action == 'deactivate':row['is_deactivated'] = True
        if action == 'activate':row['is_deactivated'] = False
        if action == 'unbind-device':row['device_ids'].remove(data['device_id'])
        if action == 'update':
            for key in ('label', 'vk_hash', 'max_devices'):
                if key in data:row[key] = data[key]
            if 'days' in data:row['expires_at'] = int(time.time()) + data['days'] * 86400
        return self.view(password)


class ControllerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for target, value in (('migration_state.ROOT', self.root / 'migration'), ('backup_notify.changed', lambda reason='': None),
                              ('qwdtt_control.cascade_state', lambda: {'exit_public_key': 'x', 'enabled': True})):
            guard = patch(target, value);guard.start();self.addCleanup(guard.stop)
        self.c = control.Controller(self.root / 'qwdtt', test=True)
        self.c.client = self.admin = FakeAdmin()
        self.c.save_settings({'host': 'qwdtt.example.com', 'port': 56000, 'routing': 'cascade'})

    def create(self, name='Папа'):
        return self.c.call({'op': 'create', 'name': name, 'hash': 'https://vk.com/call/join/AbCdEfGh12345678', 'days': '30', 'devices': '1'})['profile']

    def test_profile_lifecycle_and_export(self):
        profile = self.create()
        self.assertEqual(profile['label'], 'Папа');self.assertNotIn('password', profile)
        self.assertEqual(self.admin.calls[-1][1]['ports'], '56000,56001,9000')
        uri = self.c.call({'op': 'export', 'id': profile['id']})['uri']
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(uri).query)
        self.assertEqual(query['peer'], ['qwdtt.example.com:56000']);self.assertEqual(query['pass'], ['pw0000'])
        self.assertEqual(query['hashes'], ['AbCdEfGh12345678'])
        self.assertTrue(self.c.call({'op': 'deactivate', 'id': profile['id']})['profile']['is_deactivated'])
        self.assertFalse(self.c.call({'op': 'activate', 'id': profile['id']})['profile']['is_deactivated'])
        changed = self.c.call({'op': 'update', 'id': profile['id'], 'name': 'Отец', 'hash': 'AbCdEfGh12345678,ZyXwVuTs87654321', 'devices': 2})['profile']
        self.assertEqual((changed['label'], changed['max_devices'], changed['vk_hash']), ('Отец', 2, 'AbCdEfGh12345678,ZyXwVuTs87654321'))
        with self.assertRaises(ValueError):self.c.call({'op': 'delete', 'id': profile['id'], 'confirm_name': 'Папа'})
        self.assertEqual(self.c.call({'op': 'delete', 'id': profile['id'], 'confirm_name': 'Отец'}), {'deleted': True})
        self.assertEqual(self.c.call({'op': 'status'})['profiles'], [])
        actions = [e['action'] for e in self.c.events()]
        self.assertEqual(actions, ['Создан профиль', 'Доступ отключён', 'Доступ включён', 'Изменён профиль', 'Удалён профиль'])

    def test_extend_keeps_remaining_days_and_caps_total(self):
        profile = self.create()
        self.c.call({'op': 'extend', 'id': profile['id'], 'days': 10})
        self.assertEqual(self.admin.calls[-1], ('update', {'days': 40, 'password': 'pw0000'}))
        with self.assertRaises(ValueError):self.c.call({'op': 'extend', 'id': profile['id'], 'days': 340})

    def test_unbind_frees_every_device(self):
        profile = self.create('Брат')
        with self.assertRaises(ValueError):self.c.call({'op': 'unbind', 'id': profile['id']})
        self.admin.rows['pw0000']['device_ids'] = ['8dddff60', '9d96f593']
        result = self.c.call({'op': 'unbind', 'id': profile['id']})['profile']
        self.assertEqual(result['bound_devices'], 0)
        self.assertEqual([c for c in self.admin.calls if c[0] == 'unbind-device'],
                         [('unbind-device', {'password': 'pw0000', 'device_id': '8dddff60'}),
                          ('unbind-device', {'password': 'pw0000', 'device_id': '9d96f593'})])

    def test_validation_happens_before_any_write(self):
        bad = [{'name': '', 'hash': 'AbCdEfGh12345678', 'days': 30, 'devices': 1},
               {'name': 'A', 'hash': 'https://evil.example/call/AbCdEfGh12345678', 'days': 30, 'devices': 1},
               {'name': 'A', 'hash': 'short', 'days': 30, 'devices': 1},
               {'name': 'A', 'hash': 'AbCdEfGh12345678', 'days': 0, 'devices': 1},
               {'name': 'A', 'hash': 'AbCdEfGh12345678', 'days': 30, 'devices': 101},
               {'name': 'A', 'hash': ','.join(['AbCdEfGh1234567%d' % i for i in range(5)]), 'days': 30, 'devices': 1},
               {'name': 'A\nB', 'hash': 'AbCdEfGh12345678', 'days': 30, 'devices': 1}]
        for payload in bad:
            with self.subTest(payload=payload), self.assertRaises(ValueError):self.c.call({'op': 'create', **payload})
        self.assertEqual(self.admin.calls, [])
        with self.assertRaises(ValueError):self.c.call({'op': 'export', 'id': 'unknown'})
        with self.assertRaises(ValueError):self.c.call({'op': 'shell'})

    def test_routing_switch_is_saved_and_logged(self):
        self.assertEqual(self.c.call({'op': 'routing', 'routing': 'ru_split'})['mode'], 'ru_split')
        self.assertEqual(self.c.settings()['routing'], 'ru_split')
        self.assertEqual(self.c.call({'op': 'routing', 'routing': 'ru_split'})['mode'], 'ru_split')
        self.assertEqual(len(self.c.events()), 1)
        with self.assertRaises(ValueError):self.c.call({'op': 'routing', 'routing': 'everything'})

    def test_identity_is_stable_and_not_the_password(self):
        profile = self.create()
        again = control.Controller(self.root / 'qwdtt', test=True);again.client = self.admin
        self.assertEqual(again.call({'op': 'status'})['profiles'][0]['id'], profile['id'])
        self.assertNotIn('pw0000', json.dumps(self.c.call({'op': 'status'})))

    def test_unreachable_server_is_reported_not_raised(self):
        class Down:
            def call(self, *args, **kwargs):raise OSError('Нет ответа от qWDTT.')
        self.c.client = Down()
        state = self.c.call({'op': 'status'})
        self.assertFalse(state['online']);self.assertEqual(state['profiles'], []);self.assertIn('qWDTT', state['error'])


class NetworkTests(unittest.TestCase):
    def test_routing_table(self):
        off = control.routing_table(False, ['5.0.0.0/8'])
        self.assertIn('iifname "wdtt0" meta mark set 0', off);self.assertNotIn('ru_ipv4', off)
        on = control.routing_table(True, ['5.0.0.0/8', '31.0.0.0/16'])
        self.assertIn('elements = { 5.0.0.0/8, 31.0.0.0/16 }', on)
        self.assertIn('ip daddr @ru_ipv4 meta mark set ' + cascade_network.AWG_RU_MARK, on)
        with self.assertRaises(ValueError):control.routing_table(True, ['5.0.0.0/8; drop'])

    def test_cascade_sends_qwdtt_clients_through_exit_and_fails_closed(self):
        rules = cascade_network.entry_firewall([1001], True)
        for line in ('iifname "wdtt0" meta nfproto ipv4 meta mark set ' + cascade_network.MARK,
                     'iifname "wdtt0" meta mark ' + cascade_network.AWG_RU_MARK + ' return',
                     'iifname "wdtt0" oifname != "wg-cascade" drop',
                     'iifname "wdtt0" meta nfproto ipv6 drop',
                     'iifname "wg-cascade" oifname != { "awg-relay", "wdtt0" } drop'):
            self.assertIn(line, rules)
        self.assertNotIn('wdtt0', cascade_network.entry_firewall([1001], False))

    def test_guard_and_units(self):
        guard = qwdtt_install.guard(56000)
        for line in ('iifname != "lo" udp dport 56001 drop', 'iifname != "lo" tcp dport 56443 drop',
                     'ip saddr 10.66.0.0/16 oifname != { "wdtt0", "wg-cascade" } masquerade', 'iifname "wdtt0" drop'):
            self.assertIn(line, guard)
        units = qwdtt_install.units(57000)
        server = units['qwdtt-server.service']
        self.assertIn('-listen 0.0.0.0:57000 -wg-port 56001', server)
        self.assertIn('-admin-listen 127.0.0.1:56443', server)
        self.assertIn('migration_state.py --can-start', server)
        self.assertIn('ConditionPathExists=!/var/lib/relay-migration/blocked', server)
        self.assertNotIn('-bot-token', server)
        self.assertIn('IPAddressAllow=localhost', units['relay-qwdtt.service'])
        self.assertIn('func enableBBR()', qwdtt_install.OPTIMIZATION)
        self.assertEqual(len(qwdtt_install.SOURCE_SHA256), 64)

    # Excerpt of upstream a296c57 server/connections.go, handleConn: the client -> WG and WG -> client loops.
    PROXY_LOOPS = ('\t\tfor {\n'
                   '\t\t\tclientConn.SetReadDeadline(time.Now().Add(30 * time.Minute))\n'
                   '\t\t\tnn, err := clientConn.Read(*b)\n'
                   '\t\t\t// Skip keepalive packets: первый байт 0xFF\n'
                   '\t\t}\n'
                   '\t\tfor {\n'
                   '\t\t\twgConn.SetReadDeadline(time.Now().Add(30 * time.Minute))\n'
                   '\t\t\tnn, err := wgConn.Read(*b)\n'
                   '\t\t}\n')

    def upstream_tree(self, connections):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        (root / 'server').mkdir()
        (root / 'server/connections.go').write_text(connections, encoding='utf-8')
        (root / 'server/optimization.go').write_text('package main\n', encoding='utf-8')
        return root

    def test_dead_client_stream_is_dropped_after_90_seconds(self):
        root = self.upstream_tree(self.PROXY_LOOPS)
        qwdtt_install.patch_source(root)
        patched = (root / 'server/connections.go').read_text(encoding='utf-8')
        self.assertIn('clientConn.SetReadDeadline(time.Now().Add(90 * time.Second))\n\t\t\tnn, err := clientConn.Read(*b)', patched)
        self.assertNotIn('clientConn.SetReadDeadline(time.Now().Add(30 * time.Minute))', patched)
        # Only the client side changes: WireGuard may stay silent while the client keeps the stream alive.
        self.assertIn('wgConn.SetReadDeadline(time.Now().Add(30 * time.Minute))', patched)
        self.assertIn('первый байт 0xFF', patched)
        self.assertIn('func enableBBR()', (root / 'server/optimization.go').read_text(encoding='utf-8'))
        # Keepalives come every 10 s: the limit must leave several of them, and stay well under the old 30 min.
        self.assertGreaterEqual(qwdtt_install.CLIENT_IDLE, 60)
        self.assertLessEqual(qwdtt_install.CLIENT_IDLE, 180)

    def test_changed_upstream_stops_the_build(self):
        changed = self.PROXY_LOOPS.replace('30 * time.Minute))\n\t\t\tnn, err := clientConn', '20 * time.Minute))\n\t\t\tnn, err := clientConn')
        for text in (changed, self.PROXY_LOOPS * 2):
            root = self.upstream_tree(text)
            with self.assertRaisesRegex(RuntimeError, 'connections.go'):
                qwdtt_install.patch_source(root)
            self.assertEqual((root / 'server/connections.go').read_text(encoding='utf-8'), text)

    def test_settings_validation(self):
        control.validate_settings({'host': 'qwdtt.example.com', 'port': 56000, 'routing': 'ru_split'})
        for bad in ({'host': 'Bad Host', 'port': 56000}, {'host': 'a.example.com', 'port': 56001},
                    {'host': 'a.example.com', 'port': 80}, {'host': 'a.example.com', 'port': 56000, 'routing': 'x'},
                    {'host': 'a.example.com', 'port': 56000, 'extra': 1}, {'host': 'a.example.com', 'port': '56000'}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):control.validate_settings(bad)


class InstallerTests(unittest.TestCase):
    def test_component_listed_and_port_rules(self):
        import installer
        self.assertIn(('qwdtt_domain', 'qWDTT', 'VPN через звонки VK, для AutoTurn', 'qwdtt_install'), installer.COMPONENTS)
        self.assertEqual(installer.OWNED['qwdtt_domain'], ('qwdtt_domain', 'qwdtt_port'))
        self.assertIn('qwdtt-server', installer.SERVICES)
        answers = iter(['qwdtt.example.com', '56001', '24443', '56000'])
        options = {'domain': 'tg.example.com', 'hy2_port': 24443}
        printed = []
        class Setup:
            bold = dim = staticmethod(lambda text: text)
            domain_name = staticmethod(installer.domain_name)
            suggested_domain = staticmethod(installer.suggested_domain)
            @staticmethod
            def ask(prompt, default=None, validate=None):
                while True:
                    value = next(answers)
                    try:return validate(value) if validate else value
                    except ValueError as error:printed.append(str(error))
        with patch('qwdtt_install.port_free'):qwdtt_install.ask_options(Setup, options)
        self.assertEqual((options['qwdtt_domain'], options['qwdtt_port']), ('qwdtt.example.com', 56000))
        self.assertEqual(len(printed), 2)

    def test_summary_lists_tcp_and_udp(self):
        import installer
        output = io.StringIO()
        with patch('sys.stdout', output):
            installer.summary({'domain': 'tg.example.com', 'qwdtt_domain': 'qwdtt.example.com', 'qwdtt_port': 56000})
        self.assertIn('TCP 80, 443, 56000', output.getvalue());self.assertIn('UDP 56000', output.getvalue())


class BackupTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        import migration_state
        guard = patch.object(migration_state, 'ROOT', self.root / 'migration');guard.start();self.addCleanup(guard.stop)
        env = patch.dict(os.environ, {'RELAY_BACKUP_TMP': str(self.root)});env.start();self.addCleanup(env.stop)
        self.paths = {k: self.root / k for k in ('users', 'owner', 'hy2', 'usage', 'site', 'hy2config', 'hy2cover', 'qwdtt')}
        for k in ('owner', 'site', 'hy2cover'):self.paths[k].mkdir()
        self.paths['users'].write_text(json.dumps({'host': 'proxy.example.com', 'users': [{'id': 'default', 'secret': 'a' * 32, 'enabled': True}]}))
        (self.paths['owner'] / 'auth.json').write_text(json.dumps({'host': 'proxy.example.com'}))
        with sqlite3.connect(self.paths['owner'] / 'panel.sqlite3') as c:c.executescript('CREATE TABLE owner(salt,hash,totp,verified); CREATE TABLE recovery(hash); CREATE TABLE settings(k,v);')
        q = self.paths['qwdtt'];(q / 'wdtt').mkdir(parents=True)
        (q / 'settings.json').write_text(json.dumps({'host': 'qwdtt.example.com', 'port': 56000, 'routing': 'ru_split'}))
        (q / 'id.key').write_text('ab' * 32)
        self.database = {'passwords': {'secret-pw': {'label': 'Папа', 'down_bytes': 1, 'up_bytes': 2}}, 'devices': {'d1': {'priv_key': 'k', 'down_bytes': 5}}}
        (q / 'wdtt/passwords.json').write_text(json.dumps(self.database))
        (q / 'wdtt/wg-keys.dat').write_text('a\nb\nc\nd\n')
        for name in ('owner-password', 'admin-token', 'admin.crt', 'admin.key'):(q / 'wdtt' / name).write_text('synthetic-' + name)
        (q / 'wdtt/server.log').write_text('not copied')

    def build(self):
        from backup_archive import build_tar
        target = self.root / 'copy.tar.gz'
        with target.open('wb') as output:manifest = build_tar(output, self.paths)
        return target, manifest

    def test_roundtrip_restores_keys_and_profiles(self):
        from backup_archive import inspect_tar
        target, metadata = self.build()
        self.assertEqual((metadata['qwdtt'], metadata['qwdtt_domain'], metadata['qwdtt_port']), (True, 'qwdtt.example.com', 56000))
        self.assertNotIn('qwdtt/wdtt/server.log', metadata['files'])
        manifest = inspect_tar(target, self.root / 'restored')
        self.assertTrue(manifest['qwdtt'])
        self.assertEqual(json.loads((self.root / 'restored/qwdtt/wdtt/passwords.json').read_text()), self.database)
        self.assertEqual((self.root / 'restored/qwdtt/wdtt/admin-token').read_text(), 'synthetic-admin-token')

    def test_incomplete_copy_is_rejected(self):
        import tarfile, hashlib
        from backup_archive import inspect_tar
        target, _ = self.build()
        broken = self.root / 'broken.tar.gz'
        with tarfile.open(target) as source, tarfile.open(broken, 'w:gz') as output:
            manifest = json.load(source.extractfile('manifest.json'))
            for item in source.getmembers():
                if item.name in ('qwdtt/wdtt/wg-keys.dat', 'manifest.json'):continue
                output.addfile(item, source.extractfile(item))
            manifest['files'].pop('qwdtt/wdtt/wg-keys.dat')
            body = json.dumps(manifest).encode();info = tarfile.TarInfo('manifest.json');info.size = len(body)
            output.addfile(info, io.BytesIO(body))
        with self.assertRaises(ValueError):inspect_tar(broken, self.root / 'bad')

    def test_signature_ignores_counters_but_sees_profiles(self):
        from backup_control import Controller
        controller = Controller(self.root / 'backup', self.paths)
        before = controller.signature()
        self.database['passwords']['secret-pw']['down_bytes'] = 999;self.database['devices']['d1']['down_bytes'] = 777
        (self.paths['qwdtt'] / 'wdtt/passwords.json').write_text(json.dumps(self.database))
        self.assertEqual(before, controller.signature())
        self.database['passwords']['new-pw'] = {'label': 'Брат'}
        (self.paths['qwdtt'] / 'wdtt/passwords.json').write_text(json.dumps(self.database))
        self.assertNotEqual(before, controller.signature())

    def test_restore_requires_same_domain(self):
        import restore
        restore.validate_qwdtt({'qwdtt': False}, {})
        restore.validate_qwdtt({'qwdtt': True, 'qwdtt_domain': 'qwdtt.example.com'}, {'qwdtt_domain': 'qwdtt.example.com'})
        for current in ({}, {'qwdtt_domain': 'other.example.com'}):
            with self.subTest(current=current), self.assertRaises(ValueError):
                restore.validate_qwdtt({'qwdtt': True, 'qwdtt_domain': 'qwdtt.example.com'}, current)

    def test_wizard_options_and_https_skip(self):
        import recovery_wizard
        manifest = {'telegram_domain': 'tg.example.com', 'hysteria': False, 'qwdtt': True, 'qwdtt_domain': 'qwdtt.example.com', 'qwdtt_port': 56000}
        options = recovery_wizard.options_from_manifest(manifest, '1.1.1.1')
        self.assertEqual((options['qwdtt_domain'], options['qwdtt_port']), ('qwdtt.example.com', 56000))
        data = {'options': options}
        self.assertIn('qwdtt.example.com', recovery_wizard.domains(data))
        self.assertFalse(recovery_wizard.needs_https(data, 'qwdtt.example.com'))
        self.assertTrue(recovery_wizard.needs_https(data, 'tg.example.com'))
        with self.assertRaises(ValueError):recovery_wizard.options_from_manifest({**manifest, 'qwdtt_port': 56443}, '1.1.1.1')


if __name__ == '__main__':
    unittest.main()
