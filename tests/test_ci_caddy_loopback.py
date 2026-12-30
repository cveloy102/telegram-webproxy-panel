"""Exercise the hosted-runner binding shim without invoking Caddy or systemd."""
import copy
import unittest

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


if __name__=='__main__':
    unittest.main()
