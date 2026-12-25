import hashlib
import ipaddress
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'panel'))
import awg_ru_beta
from test_amnezia_export import CONF


class RuBetaTests(unittest.TestCase):
    def test_matches_tested_preset_and_only_changes_allowed_ips(self):
        data = {'conf': CONF, 'filename': 'Pavel.conf'}
        output = awg_ru_beta.export(data)
        self.assertEqual(data['conf'], CONF)
        self.assertEqual(output['filename'], 'Pavel-RU-Beta.conf')
        line, = [s for s in output['conf'].splitlines() if s.startswith('AllowedIPs')]
        self.assertEqual(output['conf'].replace(line, 'AllowedIPs = 0.0.0.0/0, ::/0'), CONF)
        # Fingerprint of the original Android preset's public route line only.
        self.assertEqual(hashlib.sha256(line.encode()).hexdigest(),
                         '8112157e742d72296cd91efe3c7bd58d197144c01e7f47884a0f4a5b3b7c42e9')
        routes = line.removeprefix('AllowedIPs = ').split(', ')
        self.assertEqual(routes.pop(), '::/0')
        vpn = [ipaddress.IPv4Network(s) for s in routes]
        self.assertEqual(len(vpn), 1802)
        path = Path(awg_ru_beta.__file__).with_name('ru_beta_ipv4.txt')
        direct = [ipaddress.IPv4Network(s) for s in path.read_text('ascii').splitlines()]
        self.assertEqual(sum(r.num_addresses for r in direct), 15531)
        cursor = 0
        for network in sorted(vpn + direct):
            self.assertEqual(int(network.network_address), cursor)
            cursor = int(network.broadcast_address) + 1
        self.assertEqual(cursor, 2**32)
        for address in ('1.1.1.1', '1.0.0.1', '160.79.104.10'):
            self.assertTrue(any(ipaddress.ip_address(address) in r for r in vpn))
        for address in ('185.62.202.4', '185.73.195.136', '213.180.199.9'):
            self.assertTrue(any(ipaddress.ip_address(address) in r for r in direct))

    def test_refuses_unexpected_input(self):
        for conf in (CONF.replace('0.0.0.0/0', '10.0.0.0/8'), CONF + CONF, ''):
            with self.assertRaises(ValueError):
                awg_ru_beta.export({'conf': conf, 'filename': 'Pavel.conf'})
