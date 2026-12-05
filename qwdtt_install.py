"""Optional qWDTT server: VPN through VK call (TURN) servers, built from pinned upstream sources.

Clients (AutoTurn, qWDTT for Android) reach this server only through VK's TURN relays; the profiles live in
the server's own database and the panel manages them through relay-qwdtt (panel/qwdtt_control.py).
"""
import os
from pathlib import Path
import secrets
import shutil
import socket
from units import CURRENT,HARDEN

# github.com/SpaceNeuroX/proxy-turn-vk-android, release 1.4.4 (GPL-3.0).
SOURCE_VERSION='1.4.4'
SOURCE_COMMIT='a296c57eaba69bb9479a24f9157856490890e47d'
SOURCE_SHA256='3db2ecb5873bc080fc2805bcef1ed09bdfb9151fa6f9d9deed805fd4c622c715'
ROOT=Path('/var/lib/relay-qwdtt')
DATA=ROOT/'wdtt'
BINARY='/usr/local/bin/wdtt-server'
# Upstream switches the whole host to BBR and rewrites TCP buffers at every start. Keep the host's TCP policy;
# the UDP buffers it needs are set once in /etc/sysctl.d by this installer.
OPTIMIZATION='''package main

import "log"

// Host TCP policy is managed by the relay panel installer.
func enableBBR() {
	log.Println("[SYS] Keeping host TCP congestion control unchanged")
}
'''
# Upstream keeps a silent client stream for 30 minutes before it drops it, so every reconnect (app update,
# Wi-Fi <-> mobile) leaves dead sessions holding goroutines and a WireGuard socket. AutoTurn and qWDTT clients
# send a keepalive (first byte 0xFF, read in this same loop) every 10 seconds: 90 seconds of silence means
# the stream is dead. Pinned to the exact upstream text: a changed source fails the build instead of
# silently keeping the old timeout.
CLIENT_IDLE=90
CLIENT_DEADLINE_UPSTREAM='\t\t\tclientConn.SetReadDeadline(time.Now().Add(30 * time.Minute))\n\t\t\tnn, err := clientConn.Read(*b)\n'
CLIENT_DEADLINE=f'\t\t\tclientConn.SetReadDeadline(time.Now().Add({CLIENT_IDLE} * time.Second))\n\t\t\tnn, err := clientConn.Read(*b)\n'
BUFFERS=25165824


def patch_source(source):
    """Apply the panel's changes to the unpacked upstream tree; raise if upstream no longer matches."""
    (source/'server/optimization.go').write_text(OPTIMIZATION)
    connections=source/'server/connections.go'
    text=connections.read_text(encoding='utf-8')
    if text.count(CLIENT_DEADLINE_UPSTREAM)!=1:
        raise RuntimeError('qWDTT: исходник server/connections.go не совпадает с ожидаемым, патч таймаута не применён')
    connections.write_text(text.replace(CLIENT_DEADLINE_UPSTREAM,CLIENT_DEADLINE),encoding='utf-8')


def port_free(port):
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as probe:
        try:probe.bind(('0.0.0.0',port))
        except OSError:raise ValueError('UDP-порт уже занят. Выбери другой порт.') from None
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        try:probe.bind(('0.0.0.0',port))
        except OSError:raise ValueError('TCP-порт уже занят. Выбери другой порт.') from None


def ask_options(setup,options):
    """Details of an addition the person already chose; the choice itself is the installer's component list."""
    if options.get('qwdtt_domain'):return
    print('\n  '+setup.bold('qWDTT'))
    print(setup.dim('  Адрес сервера в ссылках подключения. Сертификат для него не нужен: подойдёт и отдельное имя, и домен панели.'))
    host=setup.ask('  Домен qWDTT (без https://)',setup.suggested_domain('qwdtt',options['domain']),setup.domain_name)
    def port(value):
        if not value.isascii() or not value.isdecimal() or not 1024<=int(value)<=65535:raise ValueError('Введи номер порта от 1024 до 65535 или нажми Enter для 56000.')
        value=int(value)
        if value in (56001,56443):raise ValueError('Порты 56001 и 56443 qWDTT использует внутри сервера. Выбери другой.')
        if value in (options.get('hy2_port'),options.get('awg_port')):raise ValueError('Этот UDP-порт уже выбран для другого VPN.')
        port_free(value)
        return value
    number=setup.ask('  Порт qWDTT, UDP и TCP (число от 1024 до 65535)','56000',port)
    options.update(qwdtt_domain=host,qwdtt_port=number)


def guard(port):
    """Internal ports stay local; clients reach only the panel on this server; their traffic leaves via NAT."""
    return f'''table inet relay_qwdtt {{
 chain input {{
  type filter hook input priority -10; policy accept;
  iifname != "lo" udp dport 56001 drop
  iifname != "lo" tcp dport 56443 drop
  iifname "wdtt0" ct state {{ established, related }} accept
  iifname "wdtt0" tcp dport {{ 80, 443 }} fib daddr type local ip daddr != {{ 10.0.0.0/8, 100.64.0.0/10, 127.0.0.0/8, 169.254.0.0/16, 172.16.0.0/12, 192.168.0.0/16 }} accept
  iifname "wdtt0" drop
 }}
 chain forward {{
  type filter hook forward priority -10; policy accept;
  iifname "wdtt0" meta nfproto ipv6 drop
  iifname "wdtt0" ip daddr {{ 10.0.0.0/8, 100.64.0.0/10, 127.0.0.0/8, 169.254.0.0/16, 172.16.0.0/12, 192.168.0.0/16 }} drop
  oifname "wdtt0" ct state != {{ established, related }} drop
 }}
 chain nat {{
  type nat hook postrouting priority 100; policy accept;
  ip saddr 10.66.0.0/16 oifname != {{ "wdtt0", "wg-cascade" }} masquerade
 }}
}}
'''


def units(port):
    gate=f'ExecCondition=+/usr/bin/python3 {CURRENT}/panel/migration_state.py --can-start\n'
    network=HARDEN.replace('AF_UNIX AF_INET AF_INET6','AF_UNIX AF_INET AF_INET6 AF_NETLINK')
    return {
      'qwdtt-server.service':f'''[Unit]
Description=qWDTT server (VPN through VK TURN)
ConditionPathExists=!/var/lib/relay-migration/blocked
After=network-online.target relay-cascade.service
Wants=network-online.target
[Service]
{gate}ExecStartPre=-/usr/sbin/nft delete table inet relay_qwdtt
ExecStartPre=/usr/sbin/nft -f {ROOT}/guard.nft
ExecStart={BINARY} -listen 0.0.0.0:{port} -wg-port 56001 -config-dir {DATA} -password-file {DATA}/owner-password -dns 1.1.1.1,8.8.8.8 -admin-listen 127.0.0.1:56443 -admin-token-file {DATA}/admin-token -admin-cert {DATA}/admin.crt -admin-key {DATA}/admin.key
ExecStopPost=-/usr/sbin/nft delete table inet relay_qwdtt
WorkingDirectory={DATA}
Restart=on-failure
RestartSec=5
TimeoutStopSec=15
LimitNOFILE=65536
UMask=0077
{network}ReadWritePaths={DATA} -/run/xtables.lock
DeviceAllow=/dev/net/tun rw
CapabilityBoundingSet=CAP_NET_ADMIN CAP_NET_RAW CAP_NET_BIND_SERVICE
MemoryMax=256M
[Install]
WantedBy=multi-user.target
''',
      'relay-qwdtt.service':f'''[Unit]
Description=qWDTT profiles and egress policy
ConditionPathExists=!/var/lib/relay-migration/blocked
After=qwdtt-server.service
Wants=qwdtt-server.service
[Service]
{gate}Group=relayadmin
ExecStart=/usr/bin/python3 {CURRENT}/panel/qwdtt_control.py
Restart=on-failure
RestartSec=5
RuntimeDirectory=relay-qwdtt
RuntimeDirectoryMode=0750
UMask=0077
{network}ReadWritePaths={ROOT} /run/relay-qwdtt
CapabilityBoundingSet=CAP_NET_ADMIN CAP_CHOWN
IPAddressDeny=any
IPAddressAllow=localhost
MemoryMax=128M
[Install]
WantedBy=multi-user.target
'''}


def secrets_files(setup):
    """First install only: random owner password and admin token, a local certificate for the admin API."""
    for name in ('owner-password','admin-token'):
        path=DATA/name
        if not path.exists() or not path.read_text().strip():setup.write(path,secrets.token_hex(32)+'\n',mode=0o600)
    if not (DATA/'admin.crt').exists() or not (DATA/'admin.key').exists():
        setup.run('openssl','req','-x509','-newkey','ed25519','-nodes','-days','36500','-keyout',str(DATA/'admin.key'),
                  '-out',str(DATA/'admin.crt'),'-subj','/CN=qwdtt-local-admin','-addext','subjectAltName=IP:127.0.0.1')
        for name in ('admin.key','admin.crt'):(DATA/name).chmod(0o600)


def build(setup,work):
    from amnezia_install import GO_VERSION,GO_SHA256
    print('  · qWDTT: собираю из исходников версии '+SOURCE_VERSION+', это пара минут…',flush=True)
    archive=work/'qwdtt.tar.gz'
    setup.download(f'https://codeload.github.com/SpaceNeuroX/proxy-turn-vk-android/tar.gz/{SOURCE_COMMIT}',archive,SOURCE_SHA256)
    source=setup.extract(archive,work/'qwdtt-source')
    patch_source(source)
    toolchain=work/'awg-toolchain'
    toolchain=next(toolchain.iterdir()) if toolchain.exists() else None
    if toolchain is None or not (toolchain/'bin/go').exists():
        go=work/'go.tar.gz';setup.download(f'https://go.dev/dl/go{GO_VERSION}.linux-amd64.tar.gz',go,GO_SHA256)
        toolchain=setup.extract(go,work/'qwdtt-toolchain')
    env={**os.environ,'GOTOOLCHAIN':'local','GOSUMDB':'sum.golang.org','GOPROXY':'https://proxy.golang.org',
         'GOROOT':str(toolchain),'GOENV':'off','GOOS':'linux','GOARCH':'amd64','CGO_ENABLED':'0',
         'GOCACHE':str(work/'go-cache'),'GOPATH':str(work/'go-path')}
    setup.run(str(toolchain/'bin/go'),'build','-mod=readonly','-trimpath','-ldflags=-s -w','-o',str(work/'wdtt-server'),'./server',cwd=source,env=env)
    return work/'wdtt-server'


def install(setup,options,work):
    if not options.get('qwdtt_domain'):return
    if not Path('/dev/net/tun').exists():raise RuntimeError('Для qWDTT нужен доступный /dev/net/tun. Проверь поддержку TUN у хостера.')
    port=options['qwdtt_port']
    if port in (options.get('hy2_port'),options.get('awg_port')):raise ValueError('qWDTT и другой VPN не могут делить один UDP-порт')
    binary=build(setup,work)
    pending=Path(BINARY+'.new');shutil.copyfile(binary,pending);pending.chmod(0o755);pending.replace(BINARY)
    setup.directory(ROOT,mode=0o700);setup.directory(DATA,mode=0o700)
    secrets_files(setup)
    settings=ROOT/'settings.json'
    import json
    current=json.loads(settings.read_text()) if settings.exists() else {}
    current.update(host=options['qwdtt_domain'],port=port)
    current.setdefault('routing','cascade')
    setup.write(settings,json.dumps(current)+'\n',mode=0o600)
    setup.write(ROOT/'guard.nft',guard(port),mode=0o600)
    setup.write('/etc/sysctl.d/82-relay-qwdtt.conf',f'net.ipv4.ip_forward=1\nnet.core.rmem_max={BUFFERS}\nnet.core.wmem_max={BUFFERS}\n')
    setup.run('sysctl','-p','/etc/sysctl.d/82-relay-qwdtt.conf')
    for name,body in units(port).items():setup.write('/etc/systemd/system/'+name,body)


def activate(setup,options,standby=False):
    if not options.get('qwdtt_domain'):return
    setup.run('systemctl','enable','qwdtt-server','relay-qwdtt')
    if standby:return
    setup.run('systemctl','restart','qwdtt-server','relay-qwdtt')
    import time
    from qwdtt_routes import helper
    for attempt in range(30):
        try:helper({'op':'migration_ready'});return
        except (OSError,ValueError):time.sleep(1)
    raise RuntimeError('qWDTT не стал готов. Проверь relay-panel status и journalctl -u qwdtt-server; ключи сохранены.')
