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


def read_name(data, offset):
    """Return labels and the next wire offset, following bounded backward pointers."""
    labels = []
    end = None
    limit = offset
    length = 1
    while offset < len(data):
        size = data[offset]
        offset += 1
        if size == 0:
            return tuple(labels), end or offset
        if size >= 192 and offset < len(data):
            pointer = ((size & 63) << 8) | data[offset]
            if not 12 <= pointer < limit:
                raise ValueError('Invalid DNS pointer')
            end = end or offset + 1
            offset = limit = pointer
            continue
        length += size + 1
        if size > 63 or length > 255 or offset + size > len(data):
            raise ValueError('Invalid DNS label')
        labels.append(data[offset:offset+size].lower())
        offset += size
    raise ValueError('Incomplete DNS name')


def answers(data, query):
    """Accept only addresses belonging to this question or its CNAME chain."""
    try:
        return parse_answers(data, query)
    except (ValueError, struct.error):
        return []


def parse_answers(data, query):
    if len(data) < len(query) or data[:2] != query[:2] or data[12:len(query)] != query[12:]:
        return []
    flags, questions, count = struct.unpack_from('!HHH', data, 2)
    if flags & 0xfa0f != 0x8000 or questions != 1 or count > 64:
        return []
    name, offset = read_name(data, 12)
    if offset + 4 != len(query):
        return []
    offset += 4
    addresses, aliases = {}, {}
    for _ in range(count):
        owner, offset = read_name(data, offset)
        kind, cls, _, size = struct.unpack_from('!HHIH', data, offset)
        offset += 10
        if offset + size > len(data):
            return []
        if (kind, cls, size) == (1, 1, 4):
            addresses.setdefault(owner, []).append(ipaddress.IPv4Address(data[offset:offset+4]))
        elif (kind, cls) == (5, 1):
            target, end = read_name(data, offset)
            if end != offset + size or aliases.setdefault(owner, target) != target:
                return []
        offset += size
    seen = set()
    while name in aliases:
        if name in seen or name in addresses:
            return []
        seen.add(name)
        name = aliases[name]
    return addresses.get(name, [])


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
        return None
    contents = json.loads(nft('-j', 'list', 'table', 'inet', name))['nftables']
    if not any(item.get('chain', {}).get('name') == marker for item in contents):
        raise RuntimeError(f'Конфликт таблицы {name}, чужие правила не изменены.')
    return contents


def snapshot():
    """Never re-render or flush the live WireGuard firewall. Own two tagged rules only."""
    tables = inet_tables()
    managed = owned(tables, TABLE, 'relay_dns_v1')
    handles = []
    if BASE in tables:
        rows = json.loads(nft('-j', '-a', 'list', 'chain', 'inet', BASE, 'input_guard'))['nftables']
        for item in rows:
            rule = item.get('rule', {})
            for protocol in ('udp', 'tcp'):
                if rule.get('comment') == OWNER + '-' + protocol:
                    handles.append(int(rule['handle']))
    return tables, managed, handles


def via_tunnel(protocol):
    return (f'iifname "{INTERFACE}" ip saddr {ENTRY} ip daddr {EXIT} {protocol} dport {DNS_PORT} '
            f'ct status dnat ct original proto-dst 53 ct original ip daddr {{ {", ".join(TARGETS)} }}')


def accept_rule(protocol):
    return f'insert rule inet {BASE} input_guard {via_tunnel(protocol)} accept comment "{OWNER}-{protocol}"'


def guard_rules(enabled, tables):
    """Cover the listener lifetime, even before activation or if the watchdog dies.

    Linux can receive the private destination on another interface. Neither
    that nor an established direct connection may bypass the tunnel check.
    """
    chain = 'relay_dns_guard_v1'
    present = owned(tables, GUARD, chain)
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
    return lines


def protect(enabled):
    lines = guard_rules(enabled, inet_tables())
    if lines:
        commit('\n'.join(lines) + '\n')


def transaction(enabled, tables, managed, handles):
    # Reinstall the entire DNS policy in one atomic batch, even on renewal.
    # A surviving chain name or comment does not prove its contents are correct.
    lines = []
    if managed is not None:
        lines.append(f'delete table inet {TABLE}')
    lines.extend(f'delete rule inet {BASE} input_guard handle {handle}' for handle in handles)
    if enabled:
        if BASE not in tables:
            raise RuntimeError('Нет защитной таблицы выходного узла.')
        lines += guard_rules(True, tables)
        lines += [
            f'create table inet {TABLE}',
            f'add set inet {TABLE} healthy {{ type ipv4_addr; flags timeout; timeout {LEASE}s; }}',
            f'add chain inet {TABLE} relay_dns_v1 {{ type nat hook prerouting priority dstnat; policy accept; }}',
        ]
        for protocol in ('udp', 'tcp'):
            lines.append(f'add rule inet {TABLE} relay_dns_v1 iifname "{INTERFACE}" ip saddr @healthy '
                         f'ip daddr {{ {", ".join(TARGETS)} }} {protocol} dport 53 dnat ip to {EXIT}:{DNS_PORT} '
                         f'comment "{OWNER}-{protocol}"')
            lines.append(accept_rule(protocol))
        lines.append(f'add element inet {TABLE} healthy {{ {ENTRY} timeout {LEASE}s }}')
    return '\n'.join(lines) + '\n' if lines else ''


def clear_flows(enabling):
    """Clear only the previous path after switching, including same-port UDP."""
    complete = True
    for protocol in ('udp', 'tcp'):
        for target in TARGETS:
            reply, port = (target, 53) if enabling else (EXIT, DNS_PORT)
            try:
                result = subprocess.run(['conntrack', '-D', '-f', 'ipv4', '-p', protocol,
                    '--orig-src', ENTRY, '--orig-dst', target, '--dport', '53',
                    '--reply-src', reply, '--reply-port-src', str(port)],
                    capture_output=True, text=True, timeout=1)
                if not result.returncode or (result.returncode == 1 and '0 flow entries' in result.stderr):
                    continue
            except (OSError, subprocess.TimeoutExpired):
                pass
            logging.warning('DNS: не завершена очистка %s для %s, повторим.', protocol, target)
            complete = False
    return complete


def commit(script, deadline=None):
    nft('--check', '-f', '-', script=script)
    if deadline is not None and time.monotonic() >= deadline:
        raise RuntimeError('Подтверждение фильтра устарело.')
    nft('-f', '-', script=script)


def apply(enabled, deadline=None, *, switching=True):
    tables, managed, handles = snapshot()
    script = transaction(enabled, tables, managed, handles)
    if script:
        commit(script, deadline)
    if enabled:
        # A partial reload or an expired lease could have allowed direct flows.
        tags = {row['rule'].get('comment') for row in managed or [] if 'rule' in row}
        leased = any(row.get('set', {}).get('elem') for row in managed or [])
        if not switching and leased and tags == {OWNER + '-udp', OWNER + '-tcp'}:
            return True
    return clear_flows(enabled)


def revoke(status):
    return status if apply(False) else 'cleanup'


def cycle(status, settings):
    # Never renew on a stale grant after a stalled health check or nft call.
    deadline = time.monotonic() + POLL
    provider, blocklist = settings['provider'], settings['blocklist']
    allowed = poll(None, provider, blocklist)
    if not allowed:
        new = 'idle' if status == 'idle' else revoke('idle')
    elif not healthy():
        new = revoke('degraded')
    else:
        ready = apply(True, deadline, switching=status != 'active')
        new = 'active' if ready else 'cleanup'
    # Confirm the outcome only after nft and conntrack have completed.
    if not poll(new, provider, blocklist) and allowed and new in ('active', 'cleanup'):
        new = revoke('idle')
        poll(new, provider, blocklist)
    return new


def watch():
    settings = json.loads(Path(__file__).with_name('settings.json').read_text())
    status = 'degraded'  # revoke a prior lease on an unclean restart
    renewed = 0
    while True:
        if status == 'active' and time.monotonic() - renewed >= LEASE:
            status = 'degraded'
        try:
            started = time.monotonic()
            new = cycle(status, settings)
            if new == 'active':
                renewed = started
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            new = 'cleanup'
            try:
                new = revoke('degraded')
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                # If nft or the watchdog itself fails, the kernel lease still expires.
                pass
            try:
                poll(new, settings['provider'], settings['blocklist'])
            except OSError:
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
