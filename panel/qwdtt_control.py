"""qWDTT controller: profiles through the loopback admin API, egress policy and owner-only IPC.

The qWDTT server (wdtt-server) keeps its own database of profiles and devices. This root service is the only
holder of its admin token: the panel talks to it over a Unix socket, like the Hysteria and AmneziaWG controllers.
"""
import contextlib
import hashlib
import hmac
import ipaddress
import json
import logging
import math
import os
from pathlib import Path
import re
import secrets
import socket
import socketserver
import sqlite3
import ssl
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from migration_state import mutation

LOG = logging.getLogger('qwdtt-controller')
ROOT = Path('/var/lib/relay-qwdtt')
INTERFACE = 'wdtt0'
NETWORK = '10.66.0.0/16'
ADMIN = 'https://127.0.0.1:56443/admin/passwords'
WG_PORT = 56001
ADMIN_PORT = 56443
POLICIES = ('cascade', 'ru_split')
SOCKET = '/run/relay-qwdtt/control.sock'
# The upstream profile API binds devices to these ports; the client derives its WireGuard path from them.
PROFILE_PORTS = '56000,56001,9000'
MAX_EVENTS = 300


def atomic(path, content, mode=0o600):
    path = Path(path)
    temp = path.with_name(path.name + '.tmp')
    with temp.open('w', encoding='utf-8') as f:
        f.write(content); f.flush(); os.fsync(f.fileno())
    temp.chmod(mode)
    os.replace(temp, path)


def valid_host(value):
    if not isinstance(value, str) or len(value) > 253 or '.' not in value or not all(
            re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', part) for part in value.split('.')):
        raise ValueError('Некорректный домен qWDTT.')
    return value


def valid_port(value):
    if type(value) is not int or not 1024 <= value <= 65535 or value in (WG_PORT, ADMIN_PORT):
        raise ValueError('Порт qWDTT: число от 1024 до 65535, кроме 56001 и 56443.')
    return value


def validate_settings(value):
    if not isinstance(value, dict) or set(value) - {'host', 'port', 'routing'}:
        raise ValueError('Некорректные настройки qWDTT.')
    valid_host(value.get('host')); valid_port(value.get('port'))
    if value.get('routing', 'cascade') not in POLICIES:raise ValueError('Неизвестный режим маршрутизации qWDTT.')
    return value


def integer(value, title, low=1, high=365):
    if isinstance(value, bool) or not re.fullmatch(r'[0-9]{1,6}', str(value)):
        raise ValueError(f'{title}: нужно целое число от {low} до {high}.')
    parsed = int(value)
    if not low <= parsed <= high:raise ValueError(f'{title}: укажи значение от {low} до {high}.')
    return parsed


def label(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 60 or any(ord(c) < 32 for c in value):
        raise ValueError('Имя: от 1 до 60 символов, без переносов строк.')
    return value.strip()


def vk_hashes(value):
    """A VK call link or its hash; up to four different ones separated by commas."""
    if not isinstance(value, str) or len(value) > 4096:raise ValueError('Вставь ссылку на звонок VK или его хеш.')
    hashes = []
    for item in value.split(','):
        item = item.strip()
        if '://' in item:
            try:
                parsed = urllib.parse.urlsplit(item)
                valid = (parsed.scheme == 'https' and parsed.hostname in ('vk.com', 'vk.ru', 'calls.vk.com')
                         and not parsed.username and not parsed.port)
            except ValueError:
                valid = False
            if not valid:raise ValueError('Подходит HTTPS-ссылка на звонок VK или сам хеш звонка.')
            item = parsed.path.rstrip('/').split('/')[-1]
        if not re.fullmatch(r'[A-Za-z0-9_-]{8,512}', item):
            raise ValueError('Некорректный VK-хеш: нужны 8–512 латинских букв, цифр, дефисов или подчёркиваний.')
        hashes.append(item)
    if not 1 <= len(hashes) <= 4 or len(set(hashes)) != len(hashes):
        raise ValueError('Укажи от одного до четырёх разных VK-хешей через запятую.')
    return ','.join(hashes)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class AdminClient:
    """The upstream admin API on loopback, with a pinned self-signed certificate and a bearer token."""
    def __init__(self, root):
        self.root = Path(root)

    def call(self, action='', data=None):
        if action not in ('', 'update', 'activate', 'deactivate', 'delete', 'unbind-device'):
            raise ValueError('Неизвестная операция qWDTT.')
        token = (self.root/'admin-token').read_text().strip()
        context = ssl.create_default_context(cafile=str(self.root/'admin.crt'))
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                             urllib.request.HTTPSHandler(context=context), NoRedirect())
        request = urllib.request.Request(ADMIN + ('/' + action if action else ''),
                                         data=None if data is None else urllib.parse.urlencode(data).encode(),
                                         headers={'Authorization': 'Bearer ' + token})
        try:
            with opener.open(request, timeout=15) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code == 404:raise ValueError('Профиль уже удалён или истёк. Обнови список.') from None
            if error.code == 409:raise ValueError('Достигнут лимит профилей на сервере qWDTT.') from None
            raise ValueError('Сервер qWDTT отклонил операцию. Обнови список перед повтором.') from None
        except (OSError, ValueError):
            raise OSError('Нет ответа от qWDTT. Обнови список перед повтором: результат операции неизвестен.') from None


def cascade_state():
    try:return json.loads(Path('/etc/relay-cascade/state.json').read_text())
    except (OSError, ValueError):return {}


def ru_networks():
    """The AmneziaWG RU list when AWG keeps one (it is refreshed daily); otherwise the bundled snapshot."""
    import awg_routing
    database = Path('/var/lib/relay-awg/awg.sqlite3')
    if database.exists():
        try:
            with contextlib.closing(sqlite3.connect(f'file:{database}?mode=ro', uri=True)) as c:
                geo = awg_routing.load(c)
            if geo:return geo['networks']
        except (sqlite3.Error, ValueError, TypeError):
            pass
    return awg_routing.seed()['networks']


def routing_table(split, nets):
    """Mark qWDTT traffic to RU addresses so the cascade leaves it on this server. Off: no marks at all."""
    from cascade_network import AWG_RU_MARK
    rules = f'  iifname "{INTERFACE}" meta mark set 0\n'
    if split:
        destinations = ', '.join(str(ipaddress.IPv4Network(x)) for x in nets)
        if destinations:
            rules += f'  iifname "{INTERFACE}" ip daddr @ru_ipv4 meta mark set {AWG_RU_MARK}\n'
        body = f' set ru_ipv4 {{ type ipv4_addr; flags interval; {"elements = { " + destinations + " };" if destinations else ""} }}\n'
    else:
        body = ''
    return f'''table inet relay_qwdtt_routing {{
{body} chain classify {{
  type filter hook prerouting priority -160; policy accept;
{rules} }}
}}
'''


class Controller:
    def __init__(self, root=ROOT, test=False):
        self.root = Path(root)
        self.data = self.root/'wdtt'
        self.test = test
        self.lock = threading.RLock()
        self.client = AdminClient(self.data)
        self.routing_digest = None
        self.routing_error = ''
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        key = self.root/'id.key'
        if not key.exists():atomic(key, secrets.token_hex(32))
        self.key = bytes.fromhex(key.read_text().strip())

    # ---- settings and events -------------------------------------------------------------
    def settings(self):
        value = json.loads((self.root/'settings.json').read_text())
        value.setdefault('routing', 'cascade')
        return validate_settings(value)

    def save_settings(self, value):
        atomic(self.root/'settings.json', json.dumps(validate_settings(value)))

    def events(self):
        try:return json.loads((self.root/'events.json').read_text())[-MAX_EVENTS:]
        except (OSError, ValueError):return []

    def event(self, action, name=''):
        rows = self.events() + [{'time': int(time.time()), 'action': action, 'label': name}]
        atomic(self.root/'events.json', json.dumps(rows[-MAX_EVENTS:], ensure_ascii=False))

    # ---- profiles ---------------------------------------------------------------------------
    def identity(self, password):
        return hmac.new(self.key, password.encode(), hashlib.sha256).hexdigest()[:32]

    def rows(self):
        rows = self.client.call().get('passwords')
        if not isinstance(rows, list):raise OSError('qWDTT вернул неожиданный ответ.')
        return rows

    def find(self, profile_id):
        if not isinstance(profile_id, str):raise ValueError('Профиль не найден.')
        for row in self.rows():
            if hmac.compare_digest(self.identity(row['password']), profile_id):return row
        raise ValueError('Профиль уже удалён или истёк. Обнови список.')

    def public(self, row):
        value = {key: row.get(key) for key in ('label', 'vk_hash', 'max_devices', 'expires_at', 'is_deactivated',
                                              'down_bytes', 'up_bytes', 'active_devices')}
        return value | {'id': self.identity(row['password']), 'bound_devices': len(row.get('device_ids') or [])}

    def export(self, row):
        s = self.settings()
        query = urllib.parse.urlencode({'name': row.get('label') or 'qWDTT', 'peer': f"{s['host']}:{s['port']}",
                                        'hashes': row['vk_hash'], 'workers': 9, 'port': 9000, 'pass': row['password']})
        return 'qwdtt://config?' + query

    # ---- egress policy ----------------------------------------------------------------------
    def routing_status(self):
        cascade = cascade_state()
        s = self.settings()
        return {'mode': s['routing'], 'cascade_configured': bool(cascade.get('exit_public_key')),
                'cascade_enabled': cascade.get('enabled') is True, 'error': self.routing_error}

    def apply_routing(self, force=False):
        """Idempotent; re-run periodically because a fresh RU list or an nft reload may change the table."""
        if self.test:return
        from cascade_network import replace_table
        split = self.settings()['routing'] == 'ru_split' and bool(cascade_state().get('exit_public_key'))
        body = routing_table(split, ru_networks() if split else [])
        digest = hashlib.sha256(body.encode()).hexdigest()
        if not force and digest == self.routing_digest:
            tables = subprocess.run(['nft', 'list', 'tables'], capture_output=True, text=True, timeout=5).stdout
            if 'table inet relay_qwdtt_routing\n' in tables:return
        replace_table('relay_qwdtt_routing', body)
        self.routing_digest = digest

    def clear_connections(self):
        # Old flows keep their old route until they end: drop them so the new mode applies at once.
        result = subprocess.run(['conntrack', '-D', '-f', 'ipv4', '-s', NETWORK], capture_output=True, text=True,
                                timeout=5, env=os.environ | {'LC_ALL': 'C'})
        if result.returncode not in (0, 1):LOG.warning('conntrack reset for qWDTT failed')

    # ---- IPC ----------------------------------------------------------------------------------
    def status(self):
        s = self.settings()
        try:
            profiles = sorted((self.public(row) for row in self.rows()), key=lambda r: (r['label'] or '').casefold())
            online, error = True, ''
        except (OSError, ValueError) as e:
            profiles, online, error = [], False, str(e)
        return {'host': s['host'], 'port': s['port'], 'online': online, 'error': error, 'profiles': profiles,
                'routing': self.routing_status(), 'events': self.events()[-100:][::-1], 'checked_at': int(time.time())}

    def call(self, payload):
        op = payload.get('op')
        if op == 'status':
            with self.lock:return self.status()
        if op == 'migration_ready':
            with self.lock:self.rows();return {'ready': True}
        if op == 'export':
            with self.lock:return {'uri': self.export(self.find(payload.get('id')))}
        if op not in ('create', 'update', 'extend', 'activate', 'deactivate', 'delete', 'unbind', 'routing'):
            raise ValueError('Неизвестная операция.')
        # Validate every field before the first write: upstream applies fields one by one.
        if op == 'create':
            fields = {'label': label(payload.get('name')), 'vk_hash': vk_hashes(payload.get('hash')),
                      'days': integer(payload.get('days'), 'Срок'),
                      'max_devices': integer(payload.get('devices'), 'Лимит устройств', high=100),
                      'ports': PROFILE_PORTS}
        elif op == 'update':
            fields = {'label': label(payload.get('name')), 'vk_hash': vk_hashes(payload.get('hash')),
                      'max_devices': integer(payload.get('devices'), 'Лимит устройств', high=100)}
        elif op == 'extend':
            added = integer(payload.get('days'), 'Дней для продления')
        elif op == 'routing' and payload.get('routing') not in POLICIES:
            raise ValueError('Неизвестный режим маршрутизации.')
        with mutation(), self.lock:
            if op == 'routing':
                s = self.settings()
                if s['routing'] != payload['routing']:
                    s['routing'] = payload['routing'];self.save_settings(s)
                    self.event('Маршрут qWDTT: ' + ('российские сайты напрямую' if s['routing'] == 'ru_split' else 'всё через каскад'))
                    from backup_notify import changed
                    changed('qwdtt')
                    try:
                        self.apply_routing(force=True);self.routing_error = ''
                    except (OSError, subprocess.SubprocessError):
                        self.routing_error = 'Режим сохранён; применение будет повторено.'
                    if not self.test:self.clear_connections()
                return self.routing_status()
            if op == 'create':
                row = self.client.call(data=fields)
                self.event('Создан профиль', row.get('label', ''))
                self.changed()
                return {'profile': self.public(row)}
            row = self.find(payload.get('id'))
            if op == 'delete':
                if payload.get('confirm_name') != row['label']:raise ValueError('Для удаления введи точное имя профиля.')
                self.client.call('delete', {'password': row['password']})
                self.event('Удалён профиль', row['label']);self.changed()
                return {'deleted': True}
            if op == 'unbind':
                devices = list(row.get('device_ids') or [])
                if not devices:raise ValueError('К этому профилю не привязано ни одного устройства.')
                for device in devices:
                    row = self.client.call('unbind-device', {'password': row['password'], 'device_id': device})
                self.event('Отвязаны устройства профиля', row.get('label', ''));self.changed()
                return {'profile': self.public(row)}
            if op == 'extend':
                if not row.get('expires_at'):raise ValueError('Этот профиль уже бессрочный.')
                remaining = max(0, math.ceil((row['expires_at'] - time.time()) / 86400))
                fields = {'days': integer(remaining + added, 'Общий срок после продления')}
            elif op in ('activate', 'deactivate'):
                fields = {}
            fields['password'] = row['password']
            result = self.client.call('update' if op == 'extend' else op, fields)
            titles = {'update': 'Изменён профиль', 'extend': 'Продлён профиль', 'activate': 'Доступ включён',
                      'deactivate': 'Доступ отключён'}
            self.event(titles[op], result.get('label', row['label']));self.changed()
            return {'profile': self.public(result)}

    @staticmethod
    def changed():
        from backup_notify import changed
        changed('qwdtt')


def serve(controller):
    import grp, pwd
    uid = pwd.getpwnam('relayadmin').pw_uid

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.request.settimeout(35)
            peer = struct.unpack('3i', self.request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1]
            if peer not in (0, uid):return
            try:
                raw = self.rfile.readline(16385)
                if len(raw) > 16384:raise ValueError('Слишком большой запрос')
                payload = json.loads(raw)
                if not isinstance(payload, dict):raise ValueError('Некорректный запрос')
                if payload.get('op') == 'migration_ready' and peer != 0:raise ValueError('Нужен root')
                result = {'ok': True, 'data': controller.call(payload)}
            except (ValueError, OSError) as e:
                result = {'ok': False, 'error': str(e)}
            except Exception:
                LOG.exception('Controller request failed');result = {'ok': False, 'error': 'Служба управления временно недоступна'}
            self.wfile.write(json.dumps(result, ensure_ascii=False).encode() + b'\n')

    class UnixServer(socketserver.ThreadingUnixStreamServer):
        daemon_threads = True

    try:os.unlink(SOCKET)
    except FileNotFoundError:pass
    server = UnixServer(SOCKET, Handler);os.chmod(SOCKET, 0o660)
    os.chown(SOCKET, 0, grp.getgrnam('relayadmin').gr_gid)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    while True:
        try:
            with controller.lock:controller.apply_routing();controller.routing_error = ''
        except Exception:
            LOG.exception('qWDTT routing apply failed');controller.routing_error = 'Не удалось применить маршрут qWDTT; повторю.'
        time.sleep(30)


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    serve(Controller())
