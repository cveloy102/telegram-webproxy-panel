"""Opt-in module for an EXISTING exit. Never reconfigure WireGuard or the entry."""
import json
import logging
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import time

from cascade_dns import DNS_PORT, LISTS, PROVIDERS
from cascade_dns_exit import PROOF, PROOF_IP, healthy
from cascade_network import ENTRY, EXIT, ROOT

INSTALL = Path('/opt/relay-cascade-dns')
UNITS = Path('/etc/systemd/system')
AGH = 'relay-cascade-dns.service'
WATCH = 'relay-cascade-dns-watch.service'
BINARY_URL = 'https://github.com/AdguardTeam/AdGuardHome/releases/download/v1.0.2/AdGuardHome_linux_amd64.tar.gz'
BINARY_SHA = '65272303eebdbf85f12a752e3c6e779c2761aa77f98ee03f9ff20134314fec2c'
FEED = 'https://raw.githubusercontent.com/hagezi/dns-blocklists/5762b9e986cafb3bb7131de60af5bfaa2629e531/adblock/'
FEEDS = {
    'light': ('light.txt', 'f1c480a24a4648fe3b8678775b27268b33ef357748fb6d0cafdc4d7615425b67'),
    'normal': ('multi.txt', '407cff4eaaae77bfc9116ed76f1b3ed62bf656b5fb74c29e8bd9e7841cee8ede'),
    'pro': ('pro.txt', '47db64f8ad909cdbbdcb23f8e47b7c9c2286b10a7400382213719b7dbf98ecb6'),
    'pro-plus': ('pro.plus.txt', '743e48ec82d68e8f5ee73cc3718ba49ed1eb80d39a80c55a63355f7606863202'),
    'ultimate': ('ultimate.txt', 'efc366cd7932ac50181cc450399a52c4d863abbd76e0198933dfad8fc38f3a4d'),
}
MARKER = '# Managed by Relay Panel: cascade DNS v1\n'


def config(provider, blocklist):
    if provider not in PROVIDERS or blocklist not in LISTS or (provider, blocklist) == ('unfiltered', 'none'):
        raise ValueError('Выбери фильтрующий DNS или список HaGeZi.')
    endpoint = 'dns.adguard-dns.com' if provider == 'adguard' else 'unfiltered.adguard-dns.com'
    # Disable AGH's built-in list downloads. The installer pre-seeds exactly
    # the pinned list below. A missing file also removes the health proof.
    return {
        'schema_version': 35,
        'http': {'address': '127.0.0.1:18587'},
        'users': [{'name': 'disabled', 'password': '!'}],  # no valid bcrypt login
        'log': {'enabled': False},
        'dns': {
            'bind_hosts': [EXIT], 'port': DNS_PORT, 'allowed_clients': [ENTRY, EXIT],
            'upstream_dns': ['https://' + endpoint + '/dns-query'],
            'bootstrap_dns': ['94.140.14.14', '94.140.15.15'], 'fallback_dns': [],
            'upstream_timeout': '2s', 'cache_enabled': False,
            'ratelimit': 300, 'ratelimit_whitelist': [EXIT],  # ENTRY represents all clients
            'use_private_ptr_resolvers': False, 'hostsfile_enabled': False, 'handle_ddr': False,
        },
        'clients': {'runtime_sources': {name: False for name in ('arp', 'dhcp', 'hosts', 'rdns', 'whois')}},
        'querylog': {'enabled': False, 'file_enabled': False},
        'statistics': {'enabled': False},
        'filtering': {'protection_enabled': True, 'filtering_enabled': True,
                      'blocking_mode': 'nxdomain', 'filters_update_interval': 0},
        'filters': [] if blocklist == 'none' else [{
            'enabled': True, 'name': 'HaGeZi ' + blocklist, 'id': 1, 'url': FEED + FEEDS[blocklist][0],
        }],
        'user_rules': [proof_rule()] if blocklist == 'none' else [],
    }


def proof_rule():
    return f'||{PROOF}^$dnsrewrite=NOERROR;A;{PROOF_IP}'


def units():
    base = MARKER + """[Unit]
After=network-online.target relay-cascade-exit.service
StartLimitIntervalSec=0
[Service]
Restart=on-failure
RestartSec=5
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
ProtectKernelTunables=yes
ProtectControlGroups=yes
PrivateTmp=yes
PrivateDevices=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_NETLINK
UMask=0077
"""
    current = INSTALL / 'current'
    directory = '/run/relay-cascade-dns'
    # AGH normalizes the config at startup. Give it a new, ephemeral copy
    # each time, never write to the verified release or the VPN state.
    # Only the two fixed root-owned firewall helpers run with privileges.
    # AGH itself and its writable runtime stay unprivileged.
    resolver = base + f"""DynamicUser=yes
CapabilityBoundingSet=
RuntimeDirectory=relay-cascade-dns
RuntimeDirectoryMode=0700
WorkingDirectory={directory}
ExecStartPre=+/usr/bin/python3 -B {current}/cascade_dns_exit.py --protect
ExecStartPre=/usr/bin/mkdir -p {directory}/data/filters
ExecStartPre=/usr/bin/cp {current}/1.txt {directory}/data/filters/1.txt
ExecStartPre=/usr/bin/cp {current}/AdGuardHome.yaml {directory}/AdGuardHome.yaml
ExecStartPre=/usr/bin/test -s {directory}/AdGuardHome.yaml
ExecStart={current}/AdGuardHome --no-check-update --no-permcheck -c {directory}/AdGuardHome.yaml -w {directory}
ExecStopPost=+/usr/bin/python3 -B {current}/cascade_dns_exit.py --unprotect
StandardOutput=null
StandardError=null
MemoryMax=384M
"""
    watchdog = base + f"""CapabilityBoundingSet=CAP_NET_ADMIN CAP_NET_RAW
ExecStart=/usr/bin/python3 -B {current}/cascade_dns_exit.py --watch
ExecStopPost=/usr/bin/python3 -B {current}/cascade_dns_exit.py --clear
TimeoutStopSec=30
"""
    return {name: unit + '[Install]\nWantedBy=multi-user.target\n'
            for name, unit in ((AGH, resolver), (WATCH, watchdog))}


def prepare(setup, source, release, work, provider, blocklist):
    """No live changes until all inputs passed digest and binary config checks."""
    conf = config(provider, blocklist)
    archive = work / 'AdGuardHome.tar.gz'
    setup.download(BINARY_URL, archive, BINARY_SHA)
    folder = setup.extract(archive, work / 'agh')
    for name in ('AdGuardHome', 'LICENSE.txt'):
        shutil.copyfile(folder / name, release / name)
        (release / name).chmod(0o755 if name == 'AdGuardHome' else 0o644)
    for name in ('cascade_network.py', 'cascade_dns.py', 'cascade_dns_exit.py'):
        shutil.copyfile(source / 'panel' / name, release / name)
        (release / name).chmod(0o644)
    rules = release / '1.txt'
    if blocklist != 'none':
        filename, digest = FEEDS[blocklist]
        setup.download(FEED + filename, rules, digest)
        with rules.open('a') as file:
            file.write('\n' + proof_rule() + '\n')
    else:
        rules.write_text('! No local list\n')
    rules.chmod(0o644)
    setup.json_write(release / 'settings.json', {'provider': provider, 'blocklist': blocklist})
    setup.json_write(release / 'AdGuardHome.yaml', conf)
    setup.run(str(release / 'AdGuardHome'), '--check-config', '--no-check-update', '--no-permcheck',
              '-c', str(release / 'AdGuardHome.yaml'), '-w', str(work))


def prune_releases(current, previous):
    """Keep the live release, its rollback target and any unrecognized directories."""
    for path in INSTALL.glob('release-*'):
        if path in (current, previous) or path.is_symlink() or not path.is_dir():
            continue
        marker = path / '.relay-dns-release'
        try:
            if marker.is_file() and not marker.is_symlink() and marker.read_text() == MARKER:
                shutil.rmtree(path)
        except OSError as error:
            logging.warning('Не удалось удалить старую версию DNS %s: %s', path, error)


def verify_resolver():
    for _ in range(10):
        try:
            if healthy():
                return
        except OSError:
            pass
        time.sleep(1)
    raise RuntimeError('Проверка DNS не прошла. Проверь доступность AdGuard DNS, туннель и порты 53053/18587.')


def activate(setup, release):
    link = INSTALL / 'current'
    previous = link.resolve(strict=True) if link.is_symlink() else None
    if (previous and previous.parent != INSTALL) or (link.exists() and not previous):
        raise RuntimeError('Путь модуля DNS занят другой установкой.')
    old = {}
    desired = units()
    for name in desired:
        path = UNITS / name
        if path.is_symlink() or (path.exists() and not path.read_text().startswith(MARKER)):
            raise RuntimeError('Чужая служба ' + name + ' не изменена.')
        if path.exists():
            old[name] = path.read_text()
    if previous and set(old) != {AGH, WATCH}:
        raise RuntimeError('Неполная установка DNS: проверь файлы служб.')
    if not previous and old:
        raise RuntimeError('Конфликт прежней установки DNS. Проверь файлы служб.')
    def ctl(*args):
        setup.run('systemctl', *args)
    enabled = [name for name in old if subprocess.run(['systemctl', 'is-enabled', '--quiet', name]).returncode == 0]
    active = [name for name in old if subprocess.run(['systemctl', 'is-active', '--quiet', name]).returncode == 0]
    # Stage on each target filesystem. Rollback uses rename, not a second write
    # to a possibly full disk. Do not stop a working service until staging succeeds.
    stage = Path(tempfile.mkdtemp(prefix='.relay-dns-', dir=UNITS))
    failures = []
    try:
        with tempfile.TemporaryDirectory(prefix='.switch-', dir=INSTALL) as folder:
            pending, original = Path(folder) / 'new', Path(folder) / 'old'
            pending.symlink_to(release, target_is_directory=True)
            if previous:
                original.symlink_to(previous, target_is_directory=True)
            for name, unit in desired.items():
                setup.write(stage / name, unit)
                if name in old:
                    os.link(UNITS / name, stage / (name + '.old'))
            try:
                if previous:
                    ctl('stop', WATCH)
                    ctl('stop', AGH)
                pending.replace(link)
                for name in desired:
                    (stage / name).replace(UNITS / name)
                ctl('daemon-reload')
                ctl('start', AGH)
                verify_resolver()
                ctl('start', WATCH)
                ctl('is-active', '--quiet', WATCH)
                ctl('enable', AGH, WATCH)
            except BaseException as error:
                def attempt(fn, *args, **kwargs):
                    try:
                        fn(*args, **kwargs)
                    except Exception as failure:
                        failures.append(f'{fn.__name__} {args}: {failure}')

                for name in (WATCH, AGH):
                    attempt(ctl, 'stop', name)
                    if name not in enabled:
                        attempt(ctl, 'disable', name)
                if previous:
                    attempt(original.replace, link)
                else:
                    attempt(link.unlink, missing_ok=True)
                for name in desired:
                    if name in old:
                        attempt((stage / (name + '.old')).replace, UNITS / name)
                    else:
                        attempt((UNITS / name).unlink, missing_ok=True)
                attempt(ctl, 'daemon-reload')
                for name in enabled:
                    attempt(ctl, 'enable', name)
                for name in active:
                    attempt(ctl, 'start', name)
                if failures:
                    raise RuntimeError(f'{error}. Неполный откат DNS. Каталог {stage}. ' +
                                       ' / '.join(failures)) from error
                raise
    finally:
        if not failures:
            shutil.rmtree(stage, ignore_errors=True)
    prune_releases(release, previous)


def install(setup, source):
    if (os.geteuid() != 0 or platform.machine() != 'x86_64' or not (ROOT / 'exit.json').is_file()
            or (ROOT / 'state.json').exists() or setup.STATE.exists()):
        raise RuntimeError('Это дополнение ставится под root только на настроенный выходной VPS каскада.')
    if json.loads((ROOT / 'exit.json').read_text())['port'] == DNS_PORT:
        raise RuntimeError('Порт модуля уже занят транспортом каскада. Настройки не изменены.')
    print('DNS на выходе каскада. При первом запуске блокировка выключена. Обновление сохраняет выбор в панели.')
    print('Выбери публичный DNS: для личного профиля с секретной ссылкой этот режим не подходит.')
    upstream = setup.choose([('1', 'AdGuard DNS (с блокировкой)'), ('2', 'AdGuard DNS без блокировки, фильтр только локально')])
    provider = PROVIDERS[int(upstream) - 1]
    choices = [(str(index), name) for index, name in enumerate(LISTS) if index or provider == 'adguard']
    print('Локальный список HaGeZi (none — не добавлять второй список):')
    blocklist = LISTS[int(setup.choose(choices))]
    if setup.ask('Установить или обновить модуль DNS? да / нет', 'нет', setup.yes_no) != 'да':
        return
    import fcntl
    with setup.open_install_lock() as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        setup.run('systemctl', 'is-active', '--quiet', 'relay-cascade-exit')
        if INSTALL.is_symlink() or (INSTALL.exists() and not (INSTALL / 'current').is_symlink() and any(INSTALL.iterdir())):
            raise RuntimeError('Каталог модуля DNS занят другой установкой.')
        if not (INSTALL / 'current').is_symlink():
            setup.check_udp_port(DNS_PORT)
            setup.check_tcp_port(DNS_PORT)
            setup.check_tcp_port(18587)
        setup.directory(INSTALL)
        if not shutil.which('conntrack'):
            setup.run('apt-get', 'update')
            setup.run('apt-get', 'install', '-y', '--no-install-recommends', 'conntrack')
        with tempfile.TemporaryDirectory(prefix='relay-dns-') as temporary:
            release = Path(tempfile.mkdtemp(prefix='release-', dir=INSTALL))
            try:
                prepare(setup, source, release, Path(temporary), provider, blocklist)
                (release / '.relay-dns-release').write_text(MARKER)
                release.chmod(0o755)
                activate(setup, release)
            except BaseException:
                if (INSTALL / 'current').resolve() != release:
                    shutil.rmtree(release)
                raise
    print('Модуль DNS установлен. В панели RU открой «Каскад» и проверь состояние фильтра.')
