"""Disposable Ubuntu GitHub runner only: migrate an installed exit and restart real WireGuard.

The peer is in its own local network namespace. The normal installer updates only
the sampler; real systemd jobs, nftables, WireGuard and production UDP are exercised.
"""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time

base = Path(__file__).resolve().parents[1]
root = Path('/etc/relay-cascade')
app = Path('/opt/relay-cascade')
exit_unit = Path('/etc/systemd/system/relay-cascade-exit.service')
monitor_unit = Path('/etc/systemd/system/relay-exit-monitor.service')
state = Path('/etc/relay-panel/install.json')
ns = 'relay-ci-monitor-peer'
host_link = 'rcm-host'
peer_link = 'rcm-peer'
if not (os.geteuid()==0 and os.getenv('GITHUB_ACTIONS')=='true') or any(
        p.exists() for p in (root,app,exit_unit,monitor_unit,state,Path('/sys/class/net/wg-cascade'),
                              Path('/sys/class/net')/host_link,Path('/run/netns')/ns)):
    raise SystemExit('Requires a clean GitHub runner')

sys.path[:0] = [str(base),str(base/'panel')]
import cascade_install
from cascade_network import exit_firewall, replace_table
import installer as setup


def run(*cmd, script=None, timeout=30):
    return subprocess.run(cmd, check=True, input=script, text=True, stdout=subprocess.PIPE,
                          timeout=timeout).stdout


def peer(*cmd):
    return run('ip','netns','exec',ns,*cmd)


def invocation(service='relay-cascade-exit'):
    return run('systemctl','show','-p','InvocationID','--value',service).strip()


def active(service):
    return subprocess.run(['systemctl','is-active','--quiet',service],check=False).returncode==0


def socket_ready():
    return '10.78.254.2%wg-cascade:53918' in run('ss','-lun')


def fetch_sample():
    # The same nonce and peer-bound query used by the actual entry collector.
    output = peer('/usr/bin/python3','-c',
                  'import sys,json; sys.path.insert(0,'+repr(str(base/'panel'))+'); '
                  'from host_metrics import remote; sample,rtt=remote(); print(json.dumps(sample))')
    return json.loads(output)


def wait_sample():
    for _ in range(45):
        if active('relay-exit-monitor') and socket_ready():
            try:
                sample = fetch_sample()
                # Allow the first sample to warm up its CPU counters.
                if sample['cpu'] is not None:
                    assert 0<=sample['cpu']<=100 and sample['ram'][1]>0 and sample['disk'][1]>0
                    return
            except subprocess.CalledProcessError:
                pass
        time.sleep(.25)
    raise AssertionError('No fresh exit telemetry from the real WireGuard peer')


def no_sample():
    assert not active('relay-exit-monitor')
    assert not socket_ready()
    result=subprocess.run(['systemctl','is-active','--quiet','relay-cascade-exit'],check=False)
    assert result.returncode!=0
    assert not Path('/sys/class/net/wg-cascade').exists()
    try:
        fetch_sample()
    except subprocess.CalledProcessError:
        pass
    else:
        raise AssertionError('The stopped tunnel still returned metrics')


root.mkdir(mode=0o700)
app.mkdir()
exit_private=run('wg','genkey')
peer_private=run('wg','genkey')
exit_public=run('wg','pubkey',script=exit_private).strip()
peer_public=run('wg','pubkey',script=peer_private).strip()
# Only a temporary, local peer; select an unused UDP socket in this runner.
with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as probe:
    probe.bind(('0.0.0.0',0))
    port=probe.getsockname()[1]
original_paths=[root/'exit.json',root/'private.key',exit_unit,
                app/'cascade_install.py',app/'cascade_network.py']
setup.json_write(root/'exit.json',{'schema':1,'ru_public_key':peer_public,'port':port},mode=0o600)
setup.write(root/'private.key',exit_private,mode=0o600)
setup.write(root/'ci-peer.key',peer_private,mode=0o600)
shutil.copyfile(base/'cascade_install.py',app/'cascade_install.py')
shutil.copyfile(base/'panel/cascade_network.py',app/'cascade_network.py')
exit_unit.write_text(cascade_install.EXIT_UNIT)
original={p:p.read_bytes() for p in original_paths}

try:
    run('ip','netns','add',ns)
    peer('ip','link','set','lo','up')
    run('ip','link','add',host_link,'type','veth','peer','name',peer_link)
    run('ip','link','set',peer_link,'netns',ns)
    run('ip','address','add','198.18.92.1/30','dev',host_link)
    run('ip','link','set',host_link,'up')
    peer('ip','address','add','198.18.92.2/30','dev',peer_link)
    peer('ip','link','set',peer_link,'up')
    peer('ip','link','add','wg-cascade','type','wireguard')
    peer('wg','set','wg-cascade','private-key',str(root/'ci-peer.key'),
         'peer',exit_public,'allowed-ips','10.78.254.2/32',
         'endpoint','198.18.92.1:'+str(port),'persistent-keepalive','1')
    peer('ip','address','add','10.78.254.1/30','dev','wg-cascade')
    peer('ip','link','set','wg-cascade','mtu','1280','up')

    run('systemctl','daemon-reload')
    run('systemctl','start','relay-cascade-exit')
    assert active('relay-cascade-exit')
    # Simulate both older firewall tables without the metric exception.
    replace_table('relay_cascade_exit','\n'.join(l for l in exit_firewall().splitlines()
                  if 'udp dport 53918 accept' not in l)+'\n')
    run('nft','-f','-',script='table inet relay_host_guard {\n chain input {\n'
        ' type filter hook input priority 0; policy accept;\n iifname "wg-cascade" drop\n }\n}\n')

    # An existing sampler with ONLY the old multi-user enable link, as in v0.8.0.
    cascade_install.install_sampler(setup,base)
    old=monitor_unit.read_text().replace('Requisite=relay-cascade-exit.service\n','').replace(
        'WantedBy=multi-user.target relay-cascade-exit.service','WantedBy=multi-user.target')
    monitor_unit.write_text(old)
    run('systemctl','daemon-reload')
    run('systemctl','enable','--now','relay-exit-monitor')
    wait_sample()
    assert 'relay-exit-monitor.service' not in run('systemctl','show','-p','Wants','relay-cascade-exit')
    run('systemctl','stop','relay-cascade-exit')
    no_sample()
    run('systemctl','start','relay-cascade-exit')
    assert active('relay-cascade-exit') and not active('relay-exit-monitor'), 'Legacy regression not reproduced'
    before=invocation()
    for _ in range(2):
        run('/usr/bin/python3',str(base/'installer.py'),'--source',str(base),'--update')
        wait_sample()
        assert before==invocation(), 'Monitoring upgrade restarted the exit tunnel'
        assert all(p.read_bytes()==value for p,value in original.items())
        assert 'relay-exit-monitor.service' in run('systemctl','show','-p','Wants','relay-cascade-exit')
        for table in ('relay_cascade_exit','relay_host_guard'):
            rules=run('nft','-nn','list','table','inet',table)
            assert rules.count('udp dport 53918 accept')==1, rules
            assert rules.index('10.78.254.1 ip daddr 10.78.254.2')<rules.index('iifname "wg-cascade" drop')
    for _ in range(2):
        old_monitor=invocation('relay-exit-monitor')
        run('systemctl','stop','relay-cascade-exit')
        no_sample()
        # Explicit monitor operation must not resurrect the tunnel.
        assert subprocess.run(['systemctl','start','relay-exit-monitor'],capture_output=True).returncode!=0
        assert not active('relay-cascade-exit')
        run('systemctl','start','relay-cascade-exit')
        wait_sample()
        assert invocation('relay-exit-monitor') and invocation('relay-exit-monitor')!=old_monitor
        assert all(p.read_bytes()==value for p,value in original.items())
    print('PASS: existing exit update preserves WG; real fresh metrics return after two stop/start cycles')
finally:
    for cmd in (['systemctl','stop','relay-cascade-exit','relay-exit-monitor'],
                ['ip','netns','delete',ns],['ip','link','delete',host_link],
                ['nft','delete','table','inet','relay_host_guard'],
                ['nft','delete','table','inet','relay_cascade_exit']):
        subprocess.run(cmd,capture_output=True,check=False)
