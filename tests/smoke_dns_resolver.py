"""Run the pinned AdGuard binary with the real local HaGeZi snapshot and an isolated upstream.

Usage: python3 tests/smoke_dns_resolver.py /path/to/AdGuardHome_linux_amd64.tar.gz /path/to/multi.txt
Or use --download to fetch both pinned inputs before running the isolated test.
No root or changes outside a temporary test directory.
"""
import hashlib
import json
from pathlib import Path
import shutil
import socket
import socketserver
import struct
import subprocess
import sys
import tempfile
import threading
import time
import types
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / 'panel'))
sys.path.insert(0, str(SOURCE))
import installer
import cascade_dns_exit as addon
import cascade_dns_install as install


def port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


class Server(socketserver.BaseRequestHandler):
    def handle(self):
        query, sock = self.request
        self.server.requests.append(query)
        answer = query[:2] + struct.pack('!HHH', 0x8180, 1, 1) + query[8:]
        answer += b'\xc0\x0c\0\1\0\1\0\0\0\x01\0\4' + socket.inet_aton('93.184.216.34')
        sock.sendto(answer, self.client_address)


def smoke(archive, feed):
    sources = {install.BINARY_URL: archive, install.FEED + 'multi.txt': feed}

    def download(url, destination, expected):
        path = sources[url]
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise RuntimeError('Unexpected SHA-256 for ' + path.name)
        shutil.copyfile(path, destination)

    setup = types.SimpleNamespace(
        extract=installer.extract, download=download,
        json_write=lambda path, value: path.write_text(json.dumps(value)),
        run=lambda *args: subprocess.run(args, check=True, timeout=15),
    )
    with tempfile.TemporaryDirectory() as root, socketserver.UDPServer(('127.0.0.1', 0), Server) as upstream:
        upstream.requests = []
        threading.Thread(target=upstream.serve_forever, daemon=True).start()
        work = Path(root)
        release = work / 'release'
        release.mkdir()
        install.prepare(setup, SOURCE, release, work, 'unfiltered', 'normal')
        conf = json.loads((release / 'AdGuardHome.yaml').read_text())
        dns_port = port()
        conf['http']['address'] = '127.0.0.1:' + str(port())
        conf['dns'].update(bind_hosts=['127.0.0.1'], port=dns_port, allowed_clients=['127.0.0.1'],
                           upstream_dns=['127.0.0.1:' + str(upstream.server_address[1])],
                           bootstrap_dns=[], ratelimit_whitelist=['127.0.0.1'])
        runtime = work / 'runtime'
        (runtime / 'data/filters').mkdir(parents=True)
        shutil.copyfile(release / '1.txt', runtime / 'data/filters/1.txt')
        cfg = runtime / 'AdGuardHome.yaml'
        cfg.write_text(json.dumps(conf))
        target = ('127.0.0.1', dns_port)
        original = addon.lookup
        process = subprocess.Popen([str(release / 'AdGuardHome'), '--no-check-update', '--no-permcheck',
                                    '-c', str(cfg), '-w', str(runtime)])
        try:
            with patch.object(addon, 'lookup', side_effect=lambda name, tcp: original(name, tcp, target)):
                for _ in range(50):
                    if process.poll() is not None:
                        raise AssertionError('AGH failed to start')
                    try:
                        if addon.healthy():
                            break
                    except OSError:
                        pass
                    time.sleep(.1)
                else:
                    raise AssertionError('AGH did not pass the watchdog')
                for tcp in (False, True):
                    before = len(upstream.requests)
                    with patch.object(addon, 'answers', wraps=addon.answers) as parsed:
                        assert not original('telemetry.001-studio.com', tcp, target), 'HaGeZi was not applied'
                        assert parsed.call_args.args[0][3] & 15 == 3, 'Expected NXDOMAIN'
                    assert len(upstream.requests) == before, 'Blocked domain reached the upstream'
                    assert list(map(str, original('example.org', tcp, target))) == ['93.184.216.34']
                    assert len(upstream.requests) == before + 1, 'Expected uncached upstream answer'
                upstream.shutdown()
                upstream.server_close()
                try:
                    valid = addon.healthy()
                except OSError:
                    valid = False
                assert not valid, 'Local proof alone must not hide an upstream outage'
            print('PASS: verified archive + HaGeZi Normal, real AGH UDP/TCP, filtering, fresh DNS and upstream failure')
        finally:
            process.terminate()
            process.wait(timeout=10)


if __name__ == '__main__':
    if sys.argv[1:] == ['--download']:
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / 'agh.tar.gz'
            filename, checksum = install.FEEDS['normal']
            feed = Path(folder) / filename
            installer.download(install.BINARY_URL, archive, install.BINARY_SHA)
            installer.download(install.FEED + filename, feed, checksum)
            smoke(archive, feed)
    elif len(sys.argv) == 3:
        smoke(Path(sys.argv[1]), Path(sys.argv[2]))
    else:
        raise SystemExit(__doc__)
