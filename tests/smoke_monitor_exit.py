"""Disposable GitHub runner only. Upgrade an already running exit twice."""
import os
from pathlib import Path
import subprocess
import time

base = Path(__file__).resolve().parents[1]
root = Path('/etc/relay-cascade')
app = Path('/opt/relay-cascade')
unit = Path('/etc/systemd/system/relay-cascade-exit.service')
if not (os.geteuid()==0 and os.getenv('GITHUB_ACTIONS')=='true') or any(p.exists() for p in (root,app,unit)):
    raise SystemExit('Requires a clean GitHub runner')


def run(*cmd, script=None):
    return subprocess.run(cmd, check=True, input=script, text=True, stdout=subprocess.PIPE).stdout


root.mkdir(mode=0o700)
app.mkdir()
original = {root/'exit.json':'{"schema":1}',root/'private.key':'fixture',app/'cascade_install.py':'# old exit'}
for path, value in original.items():
    path.write_text(value)
unit.write_text('[Service]\nType=oneshot\nRemainAfterExit=yes\nExecStart=/bin/true\n')
run('systemctl','daemon-reload')
run('systemctl','start','relay-cascade-exit')
def invocation():
    return run('systemctl','show','-p','InvocationID','relay-cascade-exit')
before=invocation()
run('ip','link','add','wg-cascade','type','dummy')
run('ip','addr','add','10.78.254.2/30','dev','wg-cascade')
run('ip','link','set','wg-cascade','up')
for table,chain in [('relay_cascade_exit','input_guard'),('relay_host_guard','input')]:
    run('nft','-f','-',script=f'table inet {table} {{\n chain {chain} {{\n iifname "wg-cascade" drop\n }}\n}}\n')
for _ in range(2):
    run('/usr/bin/python3',str(base/'installer.py'),'--update')
    for attempt in range(30):
        if '10.78.254.2%wg-cascade:53918' in run('ss','-lun'):break
        time.sleep(.2)
    else:
        raise AssertionError('Exit sampler is not bound to the tunnel')
    assert before==invocation()
    assert all(p.read_text()==value for p,value in original.items())
    for table in ('relay_cascade_exit','relay_host_guard'):
        rules=run('nft','-nn','list','table','inet',table)
        assert rules.count('udp dport 53918 accept')==1, rules
        assert rules.index('10.78.254.1 ip daddr 10.78.254.2')<rules.index('iifname "wg-cascade" drop')
print('Exit upgrade and repeat installation passed')
