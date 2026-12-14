"""Read-only, short-lived DNS policy over the existing authenticated WG peer.

The exit polls the entry. No remote commands, SSH keys, URLs or domain names
cross this channel. Only the authenticated panel can change the desired flag.
"""
import logging
import secrets
import socket
import time

from cascade_network import ENTRY, EXIT, INTERFACE, POLICY_PORT

DNS_PORT = 53053
LEASE = 20
POLL = 5
STATES = ('idle', 'active', 'degraded', 'cleanup')
PROVIDERS = ('adguard', 'unfiltered')
LISTS = ('none', 'light', 'normal', 'pro', 'pro-plus', 'ultimate')
HELLO = b'RD1'
QUERY = b'RQ1'
ANSWER = b'RA1'


def peer_socket(address, port):
    # Binding the interface matters: VPN peers are masqueraded as ENTRY at
    # the exit. A source-IP check alone is not a management boundary there.
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, INTERFACE.encode() + b'\0')
        sock.bind((address, port))
        sock.settimeout(1.5)
        return sock
    except Exception:
        sock.close()
        raise


def poll(status, provider, blocklist):
    nonce = secrets.token_bytes(16)
    # A permission request must never refresh the age of an earlier result.
    payload = QUERY + nonce if status is None else (
        HELLO + nonce + bytes((STATES.index(status), PROVIDERS.index(provider), LISTS.index(blocklist))))
    with peer_socket(EXIT, 0) as sock:
        sock.connect((ENTRY, POLICY_PORT))
        sock.send(payload)
        # A late reply cannot renew a different request.
        return sock.recv(64) == ANSWER + nonce + b'\x01'


class Policy:
    def __init__(self):
        self.report = None

    def status(self, state):
        result = {'enabled': state.get('dns_filter') is True, 'status': 'unavailable'}
        report = self.report
        if report and state['enabled'] and report[0] == state.get('exit_public_key') and time.monotonic() - report[1] < LEASE:
            result.update(status=report[2], provider=report[3], blocklist=report[4], reported_at=report[5])
        return result

    def reply(self, state, payload, address):
        if address != EXIT or not state['enabled'] or not state.get('exit_public_key'):
            return None
        reply = ANSWER + payload[3:19] + bytes([state.get('dns_filter') is True])
        if len(payload) == 19 and payload.startswith(QUERY):
            return reply
        if len(payload) != 22 or not payload.startswith(HELLO):
            return None
        try:
            status, provider, blocklist = STATES[payload[19]], PROVIDERS[payload[20]], LISTS[payload[21]]
        except IndexError:
            return None
        self.report = (state['exit_public_key'], time.monotonic(), status, provider, blocklist, int(time.time()))
        return reply

    def serve(self, read):
        """Independent of the cascade reconciler; a failed heartbeat disables only DNS filtering."""
        warned = False
        while True:
            try:
                if not read()['enabled']:
                    self.report = None
                    time.sleep(2)
                    continue
                interface = socket.if_nametoindex(INTERFACE)
                with peer_socket(ENTRY, POLICY_PORT) as sock:
                    warned = False
                    while read()['enabled'] and socket.if_nametoindex(INTERFACE) == interface:
                        try:
                            data, peer = sock.recvfrom(64)
                        except socket.timeout:
                            continue
                        result = self.reply(read(), data, peer[0])
                        if result is not None:
                            sock.sendto(result, peer)
            except (OSError, ValueError):
                if not warned:
                    logging.warning('DNS-фильтр: нет связи с выходным модулем, каскад не меняется.')
                warned = True
                time.sleep(3)
