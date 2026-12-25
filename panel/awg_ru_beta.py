"""Build an optional client export from the fixed RU-Beta IPv4 exceptions."""
from functools import lru_cache
from ipaddress import IPv4Address, IPv4Network, summarize_address_range
from pathlib import Path


@lru_cache(maxsize=1)
def allowed_ips():
    # Keep this snapshot independent from the server's much larger RU database.
    path = Path(__file__).with_name('ru_beta_ipv4.txt')
    networks = [IPv4Network(line) for line in path.read_text('ascii').splitlines()]
    if len(networks) != 204:
        raise ValueError('Неполный список исключений RU-Beta.')
    routes = []
    start = 0
    for network in networks:
        first = int(network.network_address)
        if first < start or not network.is_global:
            raise ValueError('Некорректная сеть в списке RU-Beta.')
        if start < first:
            routes.extend(summarize_address_range(IPv4Address(start), IPv4Address(first - 1)))
        start = int(network.broadcast_address) + 1
    routes.extend(summarize_address_range(IPv4Address(start), IPv4Address('255.255.255.255')))
    return ', '.join(map(str, routes)) + ', ::/0'


def export(result):
    conf = result['conf']
    original = 'AllowedIPs = 0.0.0.0/0, ::/0'
    if [line for line in conf.splitlines() if line.startswith('AllowedIPs')] != [original]:
        raise ValueError('RU-Beta требует стандартного профиля AmneziaWG.')
    # The helper already supplies a safe ASCII stem. Keep the 15-char interface limit.
    stem = result['filename'].removesuffix('.conf')[:7].rstrip('-_')
    return {**result, 'conf': conf.replace(original, 'AllowedIPs = ' + allowed_ips()),
            'filename': stem + '-RU-Beta.conf'}
