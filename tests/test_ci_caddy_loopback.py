"""Exercise the hosted-runner binding shim without invoking Caddy or systemd."""
import copy
import unittest

from unittest.mock import Mock, patch
import os
import socket
import ci_caddy_loopback as fixture
from ci_caddy_loopback import adapt


class RunnerCaddyFixture(unittest.TestCase):
    def test_only_wildcard_https_listeners_are_rewritten(self):
        original={'apps':{'http':{'servers':{
            'first':{'listen':[':443',':80','127.0.0.2:8082','127.0.0.1:443'],'routes':[{'id':'keep'}]},
            'imported':{'listen':['0.0.0.0:443','[::]:443']},
            'other':{'listen':['127.0.0.3:443']},
            'no_list':{'routes':[]},
        }},'tls':{'certificates':{'keep':True}}},'admin':{'listen':'localhost:2019'}}
        expected=copy.deepcopy(original)
        servers=expected['apps']['http']['servers']
        servers['first']['listen']=['127.0.0.1:443',':80','127.0.0.2:8082']
        servers['imported']['listen']=['127.0.0.1:443']
        self.assertEqual(adapt(original),expected)

    def test_selective_awg_address(self):
        def doc():
            return {'apps':{'http':{'servers':{'main':{'listen':[':443', ':80']},
                                                  'explicit':{'listen':['127.0.0.3:443']}}}}}
        first=adapt(doc())['apps']['http']['servers']
        self.assertEqual(first['main']['listen'],['127.0.0.1:443', ':80'])
        with_awg=adapt(doc(), awg=True)['apps']['http']['servers']
        self.assertEqual(with_awg['main']['listen'],['127.0.0.1:443','198.18.77.1:443', ':80'])
        self.assertEqual(with_awg['explicit']['listen'], ['127.0.0.3:443'])

    def test_only_exact_proxy_is_exempt(self):
        template='LISTEN 0 4096 {} 0.0.0.0:* users:(("{}",pid=2008,fd=4))'
        genuine=template.format('127.0.0.2:443','outbound-proxy')
        self.assertTrue(fixture.only_runner_proxy(genuine))
        for addr in ('127.0.0.1:443','0.0.0.0:443','*:443','[::]:443','[::1]:443','192.0.2.1:443'):
            unrelated=template.format(addr,'outbound-proxy')
            self.assertFalse(fixture.only_runner_proxy(unrelated))
            self.assertFalse(fixture.only_runner_proxy(genuine+'\n'+unrelated))
        self.assertFalse(fixture.only_runner_proxy(template.format('127.0.0.2:443','some-service')))
        self.assertFalse(fixture.only_runner_proxy(''))

    def test_preflight_retains_stock_checks(self):
        stock=Mock(side_effect=RuntimeError('stock busy')); check=fixture.fixture_port_checker(stock)
        with patch.dict(os.environ,GITHUB_ACTIONS='true'), patch.object(fixture,'DROPIN') as drop, \
             patch.object(fixture,'runner_listener') as known, patch.object(fixture,'bind_lab_port') as actual:
            drop.is_file.return_value=True; known.return_value=True
            with self.assertRaises(RuntimeError): check(8443)
            actual.assert_not_called(); known.assert_not_called()
            self.assertIs(check(443),actual.return_value); actual.assert_called_once_with(443)
            actual.side_effect=RuntimeError('real loopback already busy')
            with self.assertRaisesRegex(RuntimeError,'real loopback'): check(443)
            known.return_value=False
            with self.assertRaisesRegex(RuntimeError,'stock busy'): check(443)
            known.return_value=True; drop.is_file.return_value=False
            with self.assertRaisesRegex(RuntimeError,'stock busy'): check(443)
            stock.side_effect=None; stock.return_value='free'
            self.assertEqual('free',check(443))

    def test_bound_loopback_really_blocks_probe(self):
        with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as owned:
            owned.bind(('127.0.0.1',0)); owned.listen(1)
            with self.assertRaises(RuntimeError):
                fixture.bind_lab_port(owned.getsockname()[1])


if __name__=='__main__':
    unittest.main()
