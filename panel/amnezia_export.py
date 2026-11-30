"""Connection-only AmneziaVPN export, matching the client's AWG import schema.

No database writes or server credentials; the native .conf download is unchanged.
Only the copy embedded for AmneziaVPN keeps a single IPv4 Address (see ipv4_only).
"""
import base64
import configparser
import ipaddress
import json
import re
import struct
import zlib


def ipv4_only(conf, address):
    """AmneziaVPN desktop (5.1.x, Linux/macOS) parses Address as one IPv4 subnet,
    so a dual-stack value assigns a wrong IPv4 and traffic is dropped (upstream
    amnezia-client#3271, #1630). The server has no IPv6 egress, so dropping the IPv6
    address costs nothing; AllowedIPs keeps ::/0 so IPv6 still cannot leak outside."""
    v4 = [v.strip() for v in address.split(',')
          if v.strip() and ipaddress.ip_interface(v.strip()).version == 4]
    if not v4 or len(v4) == len(address.split(',')):
        return conf, address
    single = v4[0]
    line = re.compile(r'^(Address\s*=\s*).*$', re.MULTILINE)
    return line.sub(lambda m: m.group(1) + single, conf, count=1), single


def vpn_key(conf, name):
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str
    parser.read_string(conf)
    interface, peer = parser['Interface'], parser['Peer']
    conf, address = ipv4_only(conf, interface['Address'])
    host, port = peer['Endpoint'].rsplit(':', 1)
    client = {
        'config': conf, 'hostName': host.strip('[]'), 'port': int(port),
        'client_priv_key': interface['PrivateKey'], 'client_ip': address,
        'server_pub_key': peer['PublicKey'], 'psk_key': peer.get('PresharedKey', ''),
        'mtu': interface['MTU'], 'persistent_keep_alive': peer['PersistentKeepalive'],
        'allowed_ips': [v.strip() for v in peer['AllowedIPs'].split(',')],
    }
    fields = ('Jc', 'Jmin', 'Jmax', 'S1', 'S2', 'S3', 'S4', 'H1', 'H2', 'H3', 'H4',
              'I1', 'I2', 'I3', 'I4', 'I5', 'HeaderProtectionKey', 'ContentPaddingAddition',
              'RekeyAfterTime', 'RekeyTimeout', 'RejectAfterTime', 'KeepaliveTimeout',
              'MaxHandshakeAttempts', 'RandomTrailers', 'DisableCookies')
    client.update({k: interface[k] for k in fields if k in interface})
    dns = [v.strip() for v in interface['DNS'].split(',')]
    profile = {
        'containers': [{'container': 'amnezia-awg', 'awg': {
            'last_config': json.dumps(client, ensure_ascii=False, separators=(',', ':')),
            'isThirdPartyConfig': True, 'port': port, 'transport_proto': 'udp',
        }}],
        'defaultContainer': 'amnezia-awg', 'description': name,
        'hostName': client['hostName'], 'dns1': dns[0], 'dns2': dns[1] if len(dns) > 1 else dns[0],
    }
    raw = json.dumps(profile, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    # Qt qCompress: uncompressed length (big endian uint32), then a zlib stream.
    packed = struct.pack('>I', len(raw)) + zlib.compress(raw, 8)
    return 'vpn://' + base64.urlsafe_b64encode(packed).decode('ascii').rstrip('=')
