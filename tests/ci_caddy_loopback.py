"""CI-only: keep the runner's 127.0.0.2:443 listener and use 127.0.0.1 for test Caddy.

Never edit a checkout, production Caddyfile, proxy process or firewall. A transient
systemd drop-in adapts the real Caddyfile and narrows only wildcard HTTPS listeners.
"""
import json
import os
from pathlib import Path
import re
import socket
import shutil
import subprocess
import sys
import tempfile


def awg_test_endpoint():
    """Only expose the HTTPS fixture to its own disposable AWG client network."""
    dev = 'awgw-host'
    if not Path('/sys/class/net', dev).is_dir():
        return False
    info = json.loads(subprocess.check_output(['ip', '-j', '-4', 'address', 'show', 'dev', dev]))
    return any(item.get('ifname') == dev and any(
        addr.get('local') == '198.18.77.1' and addr.get('prefixlen') == 30
        for addr in item.get('addr_info', [])) for item in info)


def adapt(doc, awg=False):
    for server in doc.get('apps', {}).get('http', {}).get('servers', {}).values():
        if 'listen' not in server:
            continue
        listeners = []
        for address in server['listen']:
            if address in (':443', '0.0.0.0:443', '[::]:443'):
                listeners.append('127.0.0.1:443')
                if awg:
                    listeners.append('198.18.77.1:443')
            else:
                listeners.append(address)
        server['listen'] = list(dict.fromkeys(listeners))
    return doc


DROPIN = Path('/run/systemd/system/caddy.service.d/90-relay-panel-ci-loopback.conf')


def only_runner_proxy(sockets):
    rows = [line.split(None, 5) for line in sockets.splitlines() if line.strip()]
    return bool(len(rows) == 1 and len(rows[0]) == 6 and rows[0][0] == 'LISTEN'
                and rows[0][3] == '127.0.0.2:443'
                and re.fullmatch(r'users:\(\("outbound-proxy",pid=\d+,fd=\d+\)\)', rows[0][5]))


def runner_listener():
    return only_runner_proxy(subprocess.check_output(['ss','-H','-ltnp','sport = :443'], text=True))


def bind_lab_port(port):
    for family,address in ((socket.AF_INET,'127.0.0.1'),(socket.AF_INET6,'::')):
        try:
            with socket.socket(family,socket.SOCK_STREAM) as check:
                check.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
                if family==socket.AF_INET6:
                    check.setsockopt(socket.IPPROTO_IPV6,socket.IPV6_V6ONLY,1)
                check.bind((address,port))
        except OSError as error:
            if family==socket.AF_INET6 and error.errno in (97,99):
                continue  # same unsupported-family rule as installer.check_tcp_port
            raise RuntimeError(f'Port {port} is not available for the test Caddy listener') from error


def fixture_port_checker(stock):
    def check(port):
        try:
            return stock(port)
        except RuntimeError:
            if (port != 443 or os.environ.get('GITHUB_ACTIONS') != 'true'
                    or not DROPIN.is_file() or not runner_listener()):
                raise
            # Stock is right: wildcard IPv4 is busy. The test service actually binds
            # only loopback IPv4; preserve the real IPv6 bind check as well.
            return bind_lab_port(port)
    return check


def install():
    if os.environ.get('GITHUB_ACTIONS') != 'true' or os.geteuid() != 0:
        raise SystemExit('Disposable root GitHub Actions runner only')
    if not runner_listener():
        print('No runner proxy on 127.0.0.2:443; using unmodified Caddy service')
        return
    helper = Path('/run/relay-panel-ci-caddy-loopback.py')
    override = DROPIN
    override.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    shutil.copyfile(__file__, helper)
    helper.chmod(0o644)
    override.write_text('[Service]\nEnvironment=PANELTURN_CI_BIND_FIXTURE=1\n'
                        'ExecStart=\nExecStart=/usr/bin/python3 '+str(helper)+' run\n'
                        'ExecReload=\nExecReload=/usr/bin/python3 '+str(helper)+' reload\n')
    subprocess.run(['systemctl', 'daemon-reload'], check=True)


def service(verb):
    if os.environ.get('PANELTURN_CI_BIND_FIXTURE') != '1':
        raise SystemExit('Only the CI drop-in can run this fixture')
    binary = '/usr/bin/caddy'
    config = json.loads(subprocess.check_output([binary, 'adapt', '--config', '/etc/caddy/Caddyfile',
                                                 '--adapter', 'caddyfile']))
    # No persistent alternative config to drift from the real Caddyfile. exec keeps
    # Caddy as the systemd main PID (Type=notify); reload re-adapts the latest file.
    with tempfile.TemporaryFile() as document:
        document.write(json.dumps(adapt(config, awg=awg_test_endpoint())).encode())
        document.flush()
        document.seek(0)
        fd = document.fileno()
        os.set_inheritable(fd, True)
        os.execv(binary, [binary, verb, '--config', f'/proc/self/fd/{fd}'])


if __name__ == '__main__':
    mode = sys.argv[1]
    if mode == 'install':
        install()
    elif mode in ('run', 'reload'):
        service(mode)
    else:
        raise SystemExit('Expected install, run, or reload')
