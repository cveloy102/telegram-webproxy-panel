"""Opt-in cascade exit watchdog. No changes to the entry's route or kill switch."""
import ipaddress
import json
import logging
import secrets
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

from cascade_dns import DNS_PORT, LEASE, POLL, poll
from cascade_network import ENTRY, EXIT, INTERFACE

BASE = 'relay_cascade_exit'
TABLE = 'relay_dns_exit'
GUARD = 'relay_dns_guard'
OWNER = 'relay-dns-v1'
# Only ordinary DNS addresses shipped by the panel. Never intercept private
# targets, arbitrary application traffic, or the exit's own upstream requests.
TARGETS = ('1.1.1.1', '1.0.0.1', '8.8.8.8')
PROOF = 'relay-filter-proof.invalid'
PROOF_IP = '192.0.2.17'


def receive(sock, size, deadline):
    data = b''
    while len(data) < size:
        sock.settimeout(max(.001, deadline - time.monotonic()))
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise OSError('Incomplete DNS reply')
        data += chunk
    return data


def answers(data, query):
    """Check ID, QR/opcode/TC/rcode, echoed question and actual A records."""
    if len(data) < len(query) or data[:2] != query[:2] or data[12:len(query)] != query[12:]:
        return []
    flags, questions, count = struct.unpack_from('!HHH', data, 2)
    if flags & 0xfa0f != 0x8000 or questions != 1 or count > 64:
        return []
    result, offset = [], len(query)
    for _ in range(count):
        while offset < len(data):
            size = data[offset]
            offset += 1
            if size == 0:
                break
            if size >= 192:
                offset += 1
                break
            if size > 63:
                return []
            offset += size
        if offset + 10 > len(data):
            return []
        kind, cls, _, size = struct.unpack_from('!HHIH', data, offset)
        offset += 10
        if offset + size > len(data):
            return []
        if (kind, cls, size) == (1, 1, 4):
            result.append(ipaddress.IPv4Address(data[offset:offset+4]))
        offset += size
    return result


def lookup(name, tcp, target=(EXIT, DNS_PORT), timeout=2):
    query = secrets.token_bytes(2) + struct.pack('!HHHHH', 0x100, 1, 0, 0, 0)
    query += b''.join(bytes([len(part)]) + part.encode('ascii') for part in name.split('.')) + b'\0\0\1\0\1'
    deadline = time.monotonic() + timeout
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM if tcp else socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        sock.connect(target)
        if tcp:
            sock.sendall(struct.pack('!H', len(query)) + query)
            size = struct.unpack('!H', receive(sock, 2, deadline))[0]
            if size > 4096:
                return []
            response = receive(sock, size, deadline)
        else:
            sock.send(query)
            response = sock.recv(4096)
    return answers(response, query)


def healthy():
    # The proof is at the END of the staged list, not an ordinary NXDOMAIN
    # (which a public resolver could also return). AGH response cache is off.
    for tcp in (False, True):
        if lookup(PROOF, tcp) != [ipaddress.IPv4Address(PROOF_IP)]:
            return False
    return any(ip.is_global and not ip.is_multicast for ip in lookup('example.org', False))


def nft(*args, script=None):
    command = ['nft', *args]
    result = subprocess.run(command, input=script, text=True, capture_output=True, timeout=2, check=True)
    return result.stdout


def inet_tables():
    tables = set()
    for item in json.loads(nft('-j', 'list', 'tables'))['nftables']:
        table = item.get('table', {})
        if table.get('family') == 'inet':
            tables.add(table['name'])
    return tables


def owned(tables, name, marker):
    if name not in tables:
        return False
    contents = json.loads(nft('-j', 'list', 'table', 'inet', name))['nftables']
    if not any(item.get('chain', {}).get('name') == marker for item in contents):
        raise RuntimeError(f'Конфликт таблицы {name}, чужие правила не изменены.')
    return True


def snapshot():
    """Never re-render or flush the live WireGuard firewall. Own two tagged rules only."""
    tables = inet_tables()
    managed = owned(tables, TABLE, 'relay_dns_v1')
    handles = {}
    if BASE in tables:
        rows = json.loads(nft('-j', '-a', 'list', 'chain', 'inet', BASE, 'input_guard'))['nftables']
        for item in rows:
            rule = item.get('rule', {})
            for protocol in ('udp', 'tcp'):
                if rule.get('comment') == OWNER + '-' + protocol:
                    handles[protocol] = int(rule['handle'])
    return BASE in tables and GUARD in tables, managed, handles


def via_tunnel(protocol):
    return (f'iifname "{INTERFACE}" ip saddr {ENTRY} ip daddr {EXIT} {protocol} dport {DNS_PORT} '
            f'ct status dnat ct original proto-dst 53 ct original ip daddr {{ {", ".join(TARGETS)} }}')


def accept_rule(protocol):
    return f'insert rule inet {BASE} input_guard {via_tunnel(protocol)} accept comment "{OWNER}-{protocol}"'


def protect(enabled):
    """Cover the listener lifetime, even before activation or if the watchdog dies.

    Linux can receive the private destination on another interface. Neither
    that nor an established direct connection may bypass the tunnel check.
    """
    chain = 'relay_dns_guard_v1'
    present = owned(inet_tables(), GUARD, chain)
    lines = [f'delete table inet {GUARD}'] if present else []
    if enabled:
        lines += [f'create table inet {GUARD}',
                  f'add chain inet {GUARD} {chain} {{ type filter hook input priority -6; policy accept; }}']
        prefix = f'add rule inet {GUARD} {chain}'
        for protocol in ('udp', 'tcp'):
            target = f'ip daddr {EXIT} {protocol} dport {DNS_PORT}'
            lines += [f'{prefix} iifname "lo" ip saddr {EXIT} {target} return',
                      f'{prefix} {via_tunnel(protocol)} return',
                      f'{prefix} {target} drop']
    if lines:
        commit('\n'.join(lines) + '\n')


def transaction(enabled, base, managed, handles):
    lines = []
    if not enabled:
        if managed:
            lines.append(f'delete table inet {TABLE}')
        lines.extend(f'delete rule inet {BASE} input_guard handle {handle}' for handle in handles.values())
    else:
        if not base:
            raise RuntimeError('Нет защитной таблицы выходного узла.')
        if not managed:
            lines += [
                f'create table inet {TABLE}',
                f'add set inet {TABLE} healthy {{ type ipv4_addr; flags timeout; timeout {LEASE}s; }}',
                f'add chain inet {TABLE} relay_dns_v1 {{ type nat hook prerouting priority dstnat; policy accept; }}',
            ]
            for protocol in ('udp', 'tcp'):
                lines.append(f'add rule inet {TABLE} relay_dns_v1 iifname "{INTERFACE}" ip saddr @healthy '
                             f'ip daddr {{ {", ".join(TARGETS)} }} {protocol} dport 53 dnat ip to {EXIT}:{DNS_PORT}')
        for protocol in ('udp', 'tcp'):
            if protocol not in handles:
                lines.append(accept_rule(protocol))
        # One atomic transaction: the set is never left empty between renewals.
        lines.extend([f'flush set inet {TABLE} healthy',
                      f'add element inet {TABLE} healthy {{ {ENTRY} timeout {LEASE}s }}'])
    return '\n'.join(lines) + '\n' if lines else ''


def clear_redirects():
    """Best-effort removal of existing owned DNAT flows, never all DNS or all connections."""
    for protocol in ('udp', 'tcp'):
        for target in TARGETS:
            try:
                result = subprocess.run(['conntrack', '-D', '-f', 'ipv4', '-p', protocol,
                    '--orig-src', ENTRY, '--orig-dst', target, '--dport', '53',
                    '--reply-src', EXIT, '--reply-port-src', str(DNS_PORT)],
                    capture_output=True, text=True, timeout=1)
                if result.returncode and '0 flow entries' not in result.stderr:
                    logging.warning('DNS: для старых соединений может потребоваться повтор запроса.')
                    return
            except (OSError, subprocess.TimeoutExpired):
                logging.warning('DNS: очистка старых DNS-соединений недоступна.')
                return


def commit(script, deadline=None):
    nft('--check', '-f', '-', script=script)
    if deadline is not None and time.monotonic() >= deadline:
        raise RuntimeError('Подтверждение фильтра устарело.')
    nft('-f', '-', script=script)


def apply(enabled, deadline=None):
    base, managed, handles = snapshot()
    script = transaction(enabled, base, managed, handles)
    if script:
        commit(script, deadline)
        if not enabled and managed:
            clear_redirects()


def cycle(status, settings):
    # Never renew on a stale grant after a stalled health check or nft call.
    deadline = time.monotonic() + POLL
    allowed = poll(status, settings['provider'], settings['blocklist'])
    if not allowed:
        if status != 'idle':
            apply(False)
        return 'idle'
    if not healthy():
        apply(False)
        return 'degraded'
    apply(True, deadline)
    return 'active'


def watch():
    settings = json.loads(Path(__file__).with_name('settings.json').read_text())
    status = 'degraded'  # revoke a prior lease on an unclean restart
    renewed = 0
    while True:
        if status == 'active' and time.monotonic() - renewed >= LEASE:
            status = 'degraded'
        try:
            new = cycle(status, settings)
            if new == 'active':
                renewed = time.monotonic()
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            new = 'degraded'
            try:
                apply(False)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                # If nft or the watchdog itself fails, the kernel lease still expires.
                pass
        if new != status:
            logging.warning('Состояние DNS-фильтра: %s', new)
        status = new
        time.sleep(POLL)


if __name__ == '__main__':
    if sys.argv[1:] == ['--clear']:
        apply(False)
    elif sys.argv[1:] == ['--watch']:
        watch()
    elif sys.argv[1:] == ['--protect']:
        protect(True)
    elif sys.argv[1:] == ['--unprotect']:
        apply(False)
        protect(False)
    else:
        raise SystemExit('Ожидалось --watch, --clear, --protect или --unprotect')
