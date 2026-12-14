"""DNS add-on: owner policy, short leases, no route changes, staging and rollback."""
import base64
import contextlib
import json
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, call, patch

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))
sys.path.insert(0, str(SOURCE / 'panel'))
import cascade_control as control
import cascade_dns as dns
import cascade_dns_exit as addon
import cascade_dns_install as install
import cascade_network as net
import installer

PEER = base64.b64encode(b'e' * 32).decode()
STATE = dict(schema=1, enabled=True, name='Exit', host='93.184.216.34', port=51821, exit_public_key=PEER)
HELLO = dns.HELLO + bytes(range(16)) + bytes((0, 0, 2))


class EntryTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch('migration_state.ROOT', self.root / 'migration'))
        self.changed = stack.enter_context(patch('backup_notify.changed'))
        self.c = control.Controller(self.root, uids=[])
        control.atomic(self.c.path, STATE)
        (self.root / 'public.key').write_text(base64.b64encode(b'r' * 32).decode())
        stack.enter_context(patch.object(control, 'run', return_value=types.SimpleNamespace(stdout='')))

    def test_inactive_by_default_and_no_legacy_activation(self):
        self.assertEqual(self.c.status()['dns_filter'], dict(enabled=False, status='unavailable'))
        with self.assertRaises(ValueError):
            self.c.call({'op': 'dns_filter', 'enabled': True})
        self.assertEqual(self.c.read(), STATE)
        self.changed.assert_not_called()
        for bad in (None, 1, 'true', [], {}):
            with self.assertRaises(ValueError):
                net.validate_state(dict(STATE, dns_filter=bad))
            with self.assertRaises(ValueError):
                self.c.call({'op': 'dns_filter', 'enabled': bad})
        with self.assertRaises(ValueError):
            self.c.call({'op': 'dns_filter', 'enabled': False, 'url': 'https://invalid/'})

    def test_owner_switch_has_no_effect_on_clients_routes_or_keys(self):
        self.assertEqual(self.c.dns.reply(STATE, HELLO, net.EXIT), dns.ANSWER + HELLO[3:19] + b'\0')
        with patch.object(self.c, 'apply') as apply, patch.object(self.c, 'stop_clients') as stop:
            result = self.c.call({'op': 'dns_filter', 'enabled': True})
            self.assertTrue(result['dns_filter']['enabled'])
            self.assertEqual(result['dns_filter']['blocklist'], 'normal')
            self.assertEqual(self.c.read(), dict(STATE, dns_filter=True))
            self.assertEqual(self.c.dns.reply(self.c.read(), HELLO, net.EXIT)[-1], 1)
            self.c.dns.report = None
            self.c.call({'op': 'dns_filter', 'enabled': False})
            self.assertEqual(self.c.read(), dict(STATE, dns_filter=False))
            stop.assert_not_called()
            apply.assert_not_called()
            self.assertEqual(self.changed.call_count, 2)

    def test_migration_lock_and_peer_binding(self):
        (self.root / 'migration').mkdir()
        (self.root / 'migration' / 'blocked').touch()
        self.c.dns.reply(STATE, HELLO, net.EXIT)
        with self.assertRaises(ValueError):
            self.c.call({'op': 'dns_filter', 'enabled': True})
        other = dict(STATE, exit_public_key=base64.b64encode(b'v' * 32).decode())
        self.assertEqual(self.c.dns.status(other)['status'], 'unavailable')
        self.assertEqual(self.c.read(), STATE)

    def test_report_and_nonce_validation(self):
        for state, data, addr in [(STATE, HELLO, net.ENTRY), (STATE, HELLO + b'!', net.EXIT),
                (STATE, HELLO[:-1] + b'\xff', net.EXIT), (dict(STATE, enabled=False), HELLO, net.EXIT),
                (STATE, b'BAD' + HELLO[3:], net.EXIT), (STATE, b'', net.EXIT)]:
            self.assertIsNone(self.c.dns.reply(state, data, addr))
        self.assertIsNone(self.c.dns.report)
        with patch.object(dns.time, 'monotonic', return_value=1):
            self.c.dns.reply(STATE, HELLO, net.EXIT)
            self.assertEqual(self.c.dns.status(STATE)['status'], 'idle')
        with patch.object(dns.time, 'monotonic', return_value=1 + dns.LEASE):
            self.assertEqual(self.c.dns.reply(STATE, dns.QUERY + HELLO[3:19], net.EXIT),
                             dns.ANSWER + HELLO[3:19] + b'\0')
            self.assertEqual(self.c.dns.status(STATE)['status'], 'unavailable')
        with patch.object(dns, 'peer_socket') as factory:
            sock = factory.return_value.__enter__.return_value
            sock.recv.return_value = dns.ANSWER + b'x' * 16 + b'\1'
            self.assertFalse(dns.poll('idle', 'adguard', 'none'))
            sock.recv.side_effect = lambda _: dns.ANSWER + sock.send.call_args.args[0][3:19] + b'\1'
            self.assertTrue(dns.poll('idle', 'adguard', 'none'))
            sock.connect.assert_called_with((net.ENTRY, dns.POLICY_PORT))

    def test_readonly_peer_channel_requires_cascade_and_exact_endpoints(self):
        self.assertNotIn('dport ' + str(dns.POLICY_PORT), net.entry_firewall([123], False))
        rules = net.entry_firewall([123], True)
        self.assertIn(f'iifname "{net.INTERFACE}" ip saddr {net.EXIT} ip daddr {net.ENTRY} udp dport {dns.POLICY_PORT} accept', rules)
        self.assertIn('oifname != "wg-cascade" drop', rules)
        self.assertNotIn(str(dns.DNS_PORT), rules)

    def test_disable_and_repair_do_not_inherit_the_previous_peers_intent(self):
        control.atomic(self.c.path, dict(STATE, dns_filter=True))
        with patch.object(self.c, 'stop_clients', return_value=[]), patch.object(self.c, 'apply'):
            self.c.call({'op': 'disable', 'confirm': 'DIRECT'})
            self.assertNotIn('dns_filter', self.c.read())
            control.atomic(self.c.path, dict(STATE, enabled=False, dns_filter=True))
            new_key = base64.b64encode(b'n' * 32).decode()
            self.c.call({'op': 'pair', 'reply': {'schema': 1, 'exit_public_key': new_key}})
            self.assertNotIn('dns_filter', self.c.read())


class SmokePrerequisites(unittest.TestCase):
    @unittest.skipUnless(sys.platform == 'linux', 'Linux network namespaces')
    def test_missing_conntrack_stops_before_creating_network(self):
        command = [sys.executable, str(SOURCE / 'tests/smoke_cascade.py')]
        with tempfile.TemporaryDirectory() as folder:
            for name in ('ip', 'wg', 'nft', 'curl', 'sysctl', 'setpriv'):
                (Path(folder) / name).symlink_to('/bin/false')
            def run(*extra):
                return subprocess.run(command + list(extra), env={'PATH': folder}, capture_output=True, text=True)
            for args in ([], ['--check']):
                result = run(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('Missing smoke tools: conntrack. No test network created.', result.stderr)
            (Path(folder) / 'conntrack').symlink_to('/bin/false')
            result = run('--check')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('No test network created', result.stdout)


class WatchTests(unittest.TestCase):
    def test_only_bounded_targeted_rules_on_exit(self):
        rules = addon.transaction(True, {addon.BASE}, None, [])
        for protocol in ('udp', 'tcp'):
            self.assertIn(f'{protocol} dport 53 dnat ip to {net.EXIT}:{dns.DNS_PORT}', rules)
            self.assertIn(f'{protocol} dport {dns.DNS_PORT} ct status dnat ct original proto-dst 53', rules)
        self.assertEqual(rules.count('insert rule inet relay_cascade_exit input_guard'), 2)
        self.assertIn('ip saddr @healthy ip daddr { 1.1.1.1, 1.0.0.1, 8.8.8.8 }', rules)
        self.assertIn(f'{{ {net.ENTRY} timeout {dns.LEASE}s }}', rules)
        self.assertNotIn('flush ruleset', rules)
        self.assertNotIn('hook output', rules)
        self.assertNotIn('0.0.0.0', rules)
        self.assertNotIn('hook forward', rules)
        with self.assertRaises(RuntimeError):
            addon.transaction(True, set(), None, [])
        handles = [5, 8, 10]
        renew = addon.transaction(True, {addon.BASE}, [], handles)
        self.assertEqual(renew.count('dnat ip to'), 2)
        self.assertEqual(renew.count('insert rule'), 2)
        self.assertEqual(renew.count('delete rule'), 3)
        self.assertNotIn('delete table inet relay_cascade_exit', renew)
        revoke = addon.transaction(False, {addon.BASE}, [], handles)
        self.assertIn('delete table inet relay_dns_exit\n', revoke)
        self.assertNotIn('delete table inet relay_cascade_exit', revoke)
        self.assertIn('input_guard handle 5', revoke)
        self.assertEqual(addon.transaction(False, set(), None, []), '')

    def test_partial_rules_replaced_before_reporting_active(self):
        tables = [{'table': {'family': 'inet', 'name': name}}
                  for name in (addon.BASE, addon.GUARD, addon.TABLE)]
        replies = [tables, [{'chain': {'name': 'relay_dns_v1'}}],
                   [{'rule': {'comment': addon.OWNER + '-udp', 'handle': 7}}],
                   [{'chain': {'name': 'relay_dns_guard_v1'}}]]
        with patch.object(addon, 'nft', side_effect=[json.dumps({'nftables': r}) for r in replies]), \
                patch.object(addon, 'commit') as commit, patch.object(addon, 'clear_flows') as clear:
            addon.apply(True, switching=False)
            rules = commit.call_args.args[0]
            self.assertIn('input_guard handle 7', rules)
            self.assertEqual(rules.count('dnat ip to'), 2)
            self.assertEqual(rules.count('53053 drop'), 2)
            clear.assert_called_once_with(True)

    def test_atomic_check_before_mutation_foreign_rules_untouched(self):
        rows = [json.dumps({'nftables': [{'table': {'family': 'inet', 'name': name}}
                                        for name in (addon.BASE, addon.TABLE)]}),
                json.dumps({'nftables': [{'chain': {'name': 'other'}}]})]
        with patch.object(addon, 'nft', side_effect=rows) as nft, self.assertRaises(RuntimeError):
            addon.apply(False)
        self.assertFalse(any('script' in call.kwargs for call in nft.call_args_list))
        with patch.object(addon, 'snapshot', return_value=({addon.BASE}, None, [])), \
                patch.object(addon, 'clear_flows'), patch.object(addon, 'nft') as nft:
            addon.apply(True)
            self.assertEqual(nft.call_args_list[0].args, ('--check', '-f', '-'))
            self.assertEqual(nft.call_args_list[1].args, ('-f', '-'))
            self.assertEqual(nft.call_args_list[0].kwargs, nft.call_args_list[1].kwargs)

    def test_conntrack_cleanup_only_redirected_panel_dns(self):
        with patch.object(addon.subprocess, 'run', return_value=types.SimpleNamespace(returncode=0)) as run:
            addon.clear_flows(False)
        self.assertEqual(run.call_count, len(addon.TARGETS) * 2)
        for call in run.call_args_list:
            args = call.args[0]
            self.assertEqual(args[args.index('--orig-src') + 1], net.ENTRY)
            self.assertIn(args[args.index('--orig-dst') + 1], addon.TARGETS)
            self.assertEqual(args[args.index('--reply-src') + 1], net.EXIT)
            self.assertEqual(args[args.index('--reply-port-src') + 1], str(dns.DNS_PORT))
            self.assertEqual(args[args.index('--dport') + 1], '53')

    def test_direct_flows_only_on_activation(self):
        with patch.object(addon.subprocess, 'run', return_value=types.SimpleNamespace(returncode=0)) as run:
            self.assertTrue(addon.clear_flows(True))
        self.assertEqual(run.call_count, 6)
        for request in run.call_args_list:
            args = request.args[0]
            self.assertEqual(args[args.index('--orig-src') + 1], net.ENTRY)
            target = args[args.index('--orig-dst') + 1]
            self.assertIn(target, addon.TARGETS)
            self.assertEqual(args[args.index('--reply-src') + 1], target)
            self.assertEqual(args[args.index('--reply-port-src') + 1], '53')

    def test_failed_cleanup_retries_without_table(self):
        settings = {'provider': 'adguard', 'blocklist': 'normal'}
        failed = types.SimpleNamespace(returncode=1, stderr='failed')
        empty = types.SimpleNamespace(returncode=1, stderr='0 flow entries have been deleted.')
        with patch.object(addon, 'snapshot', side_effect=[({addon.BASE}, [], []), (set(), None, [])]), \
                patch.object(addon, 'commit') as commit, patch.object(addon, 'poll', return_value=False) as poll, \
                patch.object(addon.subprocess, 'run', side_effect=[failed, OSError()] + [empty]*10) as run:
            with self.assertLogs(level='WARNING'):
                self.assertEqual(addon.cycle('active', settings), 'cleanup')
            self.assertEqual(run.call_count, 6)
            self.assertEqual(poll.call_args.args[0], 'cleanup')
            self.assertEqual(addon.cycle('cleanup', settings), 'idle')
            self.assertEqual(run.call_count, 12)
            self.assertEqual(commit.call_count, 1)

    def test_no_lease_without_ack_and_proof(self):
        settings = {'provider': 'unfiltered', 'blocklist': 'normal'}
        with patch.object(addon, 'poll', return_value=False) as poll, patch.object(addon, 'healthy') as healthy, patch.object(addon, 'apply') as apply:
            self.assertEqual(addon.cycle('active', settings), 'idle')
            healthy.assert_not_called()
            apply.assert_called_once_with(False)
            poll.return_value = True
            healthy.return_value = False
            self.assertEqual(addon.cycle('idle', settings), 'degraded')
            apply.assert_called_with(False)
            self.assertEqual(poll.call_args.args[0], 'degraded')
            healthy.return_value = True
            self.assertEqual(addon.cycle('degraded', settings), 'active')
            self.assertTrue(apply.call_args.args[0])
            self.assertGreater(apply.call_args.args[1], 0)
            self.assertEqual(poll.call_args_list[-2:], [call(None, 'unfiltered', 'normal'),
                                                       call('active', 'unfiltered', 'normal')])
            poll.side_effect = [True, False, False]
            self.assertEqual(addon.cycle('active', settings), 'idle')
            apply.assert_called_with(False)

    def test_failed_check_reports_current_result(self):
        p = dns.Policy()
        def exchange(status, provider, blocklist):
            payload = (dns.QUERY + HELLO[3:19] if status is None else
                       HELLO[:19] + bytes([dns.STATES.index(status), 0, 2]))
            return p.reply(dict(STATE, dns_filter=True), payload, net.EXIT)[-1] == 1
        exchange('active', 'adguard', 'normal')
        with patch.object(addon, 'poll', exchange), patch.object(addon, 'healthy', return_value=False), \
                patch.object(addon, 'apply', return_value=True):
            addon.cycle('active', {'provider': 'adguard', 'blocklist': 'normal'})
        self.assertEqual(p.status(STATE)['status'], 'degraded')
        self.assertGreater(p.status(STATE)['reported_at'], 0)

    def test_slow_or_stalled_check_cannot_renew_old_grant(self):
        with patch.object(addon.time, 'monotonic', return_value=7), patch.object(addon, 'nft') as nft:
            with self.assertRaises(RuntimeError):
                addon.commit('rules', deadline=7)
            nft.assert_called_once_with('--check', '-f', '-', script='rules')

    def test_guard_drops_direct_and_non_tunnel_connections_only_on_its_listener(self):
        with patch.object(addon, 'inet_tables', return_value=set()), patch.object(addon, 'commit') as commit:
            addon.protect(True)
            rules = commit.call_args.args[0]
            self.assertIn('input priority -6', rules)
            self.assertNotIn('hook forward', rules)
            self.assertNotIn('hook output', rules)
            self.assertNotIn('policy drop', rules)
            for proto in ('tcp', 'udp'):
                target = f'ip daddr {net.EXIT} {proto} dport {dns.DNS_PORT}'
                self.assertIn(f'iifname "lo" ip saddr {net.EXIT} {target} return', rules)
                self.assertIn(addon.via_tunnel(proto) + ' return', rules)
                self.assertIn(target + ' drop', rules)
            commit.reset_mock()
            addon.protect(False)
            commit.assert_not_called()
        with patch.object(addon, 'inet_tables', return_value={addon.GUARD}), patch.object(addon, 'nft', return_value='{"nftables":[]}'):
            for enabled in (False, True):
                with self.assertRaises(RuntimeError):
                    addon.protect(enabled)

    def test_proof_and_upstream_are_independent(self):
        import ipaddress
        proof = [ipaddress.IPv4Address(addon.PROOF_IP)]
        with patch.object(addon, 'lookup', side_effect=[proof, proof, []]):
            self.assertFalse(addon.healthy())
        with patch.object(addon, 'lookup', side_effect=[proof, []]):
            self.assertFalse(addon.healthy())
        with patch.object(addon, 'lookup', side_effect=[proof, proof, [ipaddress.IPv4Address('93.184.216.34')]]) as lookup:
            self.assertTrue(addon.healthy())
            self.assertEqual(lookup.call_args_list[1].args, (addon.PROOF, True))

    def test_only_queried_owner_or_valid_cname_chain(self):
        q = struct.pack('!HHHHHH', 7, 0x100, 1, 0, 0, 0) + b'\1a\3org\0\0\1\0\1'
        def rr(owner, kind, value):
            return owner + struct.pack('!HHIH', kind, 1, 10, len(value)) + value
        def reply(*records):
            msg = q[:2] + struct.pack('!HHH', 0x8180, 1, len(records)) + q[8:] + b''.join(records)
            return list(map(str, addon.answers(msg, q)))
        a, b = b'\xc0\x0c', b'\1b\xc0\x0e'
        address = rr(b, 1, socket.inet_aton('1.2.3.4'))
        self.assertEqual(reply(address), [])
        self.assertEqual(reply(address, rr(a, 5, b)), ['1.2.3.4'])
        self.assertEqual(reply(rr(a, 5, b), rr(b, 5, a)), [])
        self.assertEqual(reply(rr(a, 5, b + b'\0'), address), [])
        self.assertEqual(reply(rr(b'\xc0\xff', 1, bytes(4))), [])

    def test_rejects_mismatched_truncated_servfail_and_nxdomain_health_replies(self):
        q = struct.pack('!HHHHHH', 7, 0x100, 1, 0, 0, 0) + b'\1a\0\0\1\0\1'
        rr = b'\xc0\x0c\0\1\0\1\0\0\0\x0a\0\4' + socket.inet_aton('1.2.3.4')
        answer = q[:2] + struct.pack('!HHH', 0x8180, 1, 1) + q[8:] + rr
        self.assertEqual(list(map(str, addon.answers(answer, q))), ['1.2.3.4'])
        for bad in (answer[:-1], answer[2:], answer.replace(b'\1a', b'\1b'), b''):
            self.assertEqual(addon.answers(bad, q), [])
        for flags in (0x8380, 0x8182, 0x8183, 0x0100):
            self.assertEqual(addon.answers(answer[:2] + struct.pack('!H', flags) + answer[4:], q), [])


class InstallerTests(unittest.TestCase):
    def test_exit_only_and_explicit_choices(self):
        with patch.object(sys, 'argv', ['installer.py', '--exit-dns']), patch.object(install, 'install') as run:
            installer.main()
            run.assert_called_once_with(installer, SOURCE)
        with patch.object(install.os, 'geteuid', return_value=1, create=True), self.assertRaises(RuntimeError):
            install.install(installer, SOURCE)
        for provider, blocklist in [('unfiltered', 'none'), ('fake', 'normal'), ('adguard', 'https://other.invalid')]:
            with self.assertRaises(ValueError):
                install.config(provider, blocklist)

    def test_no_public_listener_no_plaintext_client_upstream_no_implicit_feed(self):
        for blocklist in dns.LISTS:
            conf = install.config('adguard', blocklist)
            self.assertEqual(conf['dns']['bind_hosts'], [net.EXIT])
            self.assertEqual(conf['dns']['allowed_clients'], [net.ENTRY, net.EXIT])
            self.assertEqual(conf['dns']['upstream_dns'], ['https://dns.adguard-dns.com/dns-query'])
            self.assertFalse(conf['dns']['cache_enabled'])
            self.assertEqual(conf['dns']['fallback_dns'], [])
            self.assertTrue(conf['http']['address'].startswith('127.0.0.1:'))
            self.assertFalse(conf['querylog']['enabled'])
            self.assertFalse(conf['statistics']['enabled'])
            self.assertEqual(conf['filtering']['blocking_mode'], 'nxdomain')
            self.assertEqual(conf['filtering']['filters_update_interval'], 0)
            self.assertEqual(len(conf['filters']), int(blocklist != 'none'))
            if blocklist != 'none':
                self.assertEqual(len(install.FEEDS[blocklist][1]), 64)
                self.assertNotIn('/main/', conf['filters'][0]['url'])
        self.assertIn('unfiltered.adguard-dns.com', install.config('unfiltered', 'light')['dns']['upstream_dns'][0])

    def test_systemd_workers_are_independent_and_sandboxed(self):
        units = install.units()
        for unit in units.values():
            self.assertNotIn('Requires=', unit)
            self.assertNotIn('BindsTo=', unit)
            self.assertNotIn('PartOf=', unit)
            self.assertIn('ProtectSystem=strict', unit)
        self.assertIn('DynamicUser=yes', units[install.AGH])
        self.assertIn('CapabilityBoundingSet=\n', units[install.AGH])
        self.assertIn('--protect', units[install.AGH])
        self.assertIn('--unprotect', units[install.AGH])
        self.assertIn('--clear', units[install.WATCH])

    def test_prune_only_marked_inactive_releases(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(install, 'INSTALL', Path(folder)):
            root = Path(folder)
            current, previous, old, foreign = [root / ('release-' + name)
                                               for name in ('new', 'last', 'old', 'foreign')]
            for path in (current, previous, old, foreign):
                path.mkdir()
                if path != foreign:
                    (path / '.relay-dns-release').write_text(install.MARKER)
            (root / 'release-link').symlink_to(current, target_is_directory=True)
            install.prune_releases(current, previous)
            self.assertFalse(old.exists())
            self.assertTrue((root / 'release-link').is_symlink())
            self.assertTrue(all(path.is_dir() for path in (current, previous, foreign)))

    def test_full_disk_during_staging_does_not_stop_services(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.ExitStack() as stack:
            root = Path(folder)
            stack.enter_context(patch.object(install, 'INSTALL', root))
            stack.enter_context(patch.object(install, 'UNITS', root))
            stack.enter_context(patch.object(install.subprocess, 'run', return_value=types.SimpleNamespace(returncode=0)))
            previous = root / 'release-old'
            previous.mkdir()
            (root / 'current').symlink_to(previous, target_is_directory=True)
            for name in install.units():
                (root / name).write_text(install.MARKER + 'old')
            setup = types.SimpleNamespace(run=Mock(), write=Mock(side_effect=OSError('disk full')))
            with self.assertRaisesRegex(OSError, 'disk full'):
                install.activate(setup, root / 'release-new')
            setup.run.assert_not_called()
            self.assertEqual((root / 'current').resolve(), previous)
            self.assertEqual(setup.write.call_count, 1)

    @unittest.skipUnless(sys.platform == 'linux', 'Atomic Linux directory symlink replacement')
    def test_failed_upgrade_restores_previous_release_and_only_dns_services(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.ExitStack() as stack:
            root = Path(folder)
            stack.enter_context(patch.object(install, 'INSTALL', root))
            stack.enter_context(patch.object(install, 'UNITS', root))
            stack.enter_context(patch.object(install, 'verify_resolver', side_effect=RuntimeError('test failure')))
            stack.enter_context(patch.object(install.subprocess, 'run', return_value=types.SimpleNamespace(returncode=0)))
            previous = root / 'release-old'
            previous.mkdir()
            (root / 'current').symlink_to(previous, target_is_directory=True)
            (root / 'release-new').mkdir()
            for name in install.units():
                (root / name).write_text(install.MARKER + 'old')
            def write(path, value):
                if path.parent == root:
                    raise OSError('live rewrite forbidden')
                path.write_text(value)
            setup = types.SimpleNamespace(run=Mock(), write=write)
            with self.assertRaisesRegex(RuntimeError, 'test failure'):
                install.activate(setup, root / 'release-new')
            self.assertEqual((root / 'current').resolve(), previous)
            for name in install.units():
                self.assertEqual((root / name).read_text(), install.MARKER + 'old')
            self.assertNotIn('relay-cascade-exit.service', str(setup.run.call_args_list))
            for name in (install.AGH, install.WATCH):
                setup.run.assert_any_call('systemctl', 'start', name)
            def failing_reload(*args):
                if args[1] == 'daemon-reload':
                    raise RuntimeError('reload failed')
            setup.run = Mock(side_effect=failing_reload)
            with self.assertRaisesRegex(RuntimeError, 'Неполный откат DNS'):
                install.activate(setup, root / 'release-new')
            self.assertEqual((root / 'current').resolve(), previous)
            for name in (install.AGH, install.WATCH):
                setup.run.assert_any_call('systemctl', 'start', name)


if __name__ == '__main__':
    unittest.main()
