"""CI-only: keep the runner's 127.0.0.2:443 listener and use 127.0.0.1 for test Caddy.

Never edit a checkout, production Caddyfile, proxy process or firewall. A transient
systemd drop-in adapts the real Caddyfile and narrows only wildcard HTTPS listeners.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def adapt(doc):
    for server in doc.get('apps', {}).get('http', {}).get('servers', {}).values():
        if 'listen' not in server:
            continue
        server['listen'] = list(dict.fromkeys(
            '127.0.0.1:443' if address in (':443', '0.0.0.0:443', '[::]:443')
            else address for address in server['listen']
        ))
    return doc


def install():
    if os.environ.get('GITHUB_ACTIONS') != 'true' or os.geteuid() != 0:
        raise SystemExit('Disposable root GitHub Actions runner only')
    sockets = subprocess.check_output(['ss','-H','-ltn','sport = :443'], text=True)
    if not any('127.0.0.2:443' in line.split() for line in sockets.splitlines()):
        print('No runner proxy on 127.0.0.2:443; using unmodified Caddy service')
        return
    helper = Path('/run/relay-panel-ci-caddy-loopback.py')
    override = Path('/run/systemd/system/caddy.service.d/90-relay-panel-ci-loopback.conf')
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
        document.write(json.dumps(adapt(config)).encode())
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
