"""DNS leg for smoke_cascade.py. Runs entirely inside the disposable WG topology."""
import json
from pathlib import Path
import subprocess
import sys
import time

PANEL = Path(__file__).resolve().parents[1] / 'panel'
PREAMBLE = 'import sys;sys.path.insert(0,' + repr(str(PANEL)) + ');'
# Two server roles with different answers; no real DNS requests leave these namespaces.
SERVER = r"""
import socketserver,threading,socket,struct
from cascade_dns_exit import EXIT,DNS_PORT,TARGETS,PROOF_IP,PROOF

def receive(stream,n):
    value=b''
    while len(value)<n:
        chunk=stream.recv(n-len(value))
        if not chunk:raise EOFError()
        value+=chunk
    return value

def answer(query):
    ip = '93.184.216.34' if filtering else '93.184.216.35'
    if filtering and PROOF.split('.')[0].encode() in query:ip=PROOF_IP
    return (query[:2] + struct.pack('!HHH',0x8180,1,1) + query[8:] +
            b'\xc0\x0c\0\1\0\1\0\0\0\x01\0\4' + socket.inet_aton(ip))

class TCP(socketserver.BaseRequestHandler):
    def handle(self):
        size=struct.unpack('!H',receive(self.request,2))[0]
        body=answer(receive(self.request,size))
        self.request.sendall(struct.pack('!H',len(body))+body)

class UDP(socketserver.BaseRequestHandler):
    def handle(self):
        query,sock=self.request
        sock.sendto(answer(query),self.client_address)

for host in ([EXIT] if filtering else TARGETS):
    addr=(host,DNS_PORT if filtering else 53)
    for service,handler in [(socketserver.TCPServer,TCP),(socketserver.UDPServer,UDP)]:
        server=service(addr,handler)
        threading.Thread(target=server.serve_forever,daemon=True).start()
threading.Event().wait()
"""


def check(ns, py, names, processes, entry_root):
    def start(name, script):
        p = subprocess.Popen(['ip', 'netns', 'exec', names[name], sys.executable, '-c', PREAMBLE + script])
        processes.append(p)
        return p

    targets = ('1.1.1.1', '1.0.0.1', '8.8.8.8')
    for target in targets:
        ns('web', 'ip', 'addr', 'add', target + '/32', 'dev', 'uplink')
        ns('exit', 'ip', 'route', 'add', target + '/32', 'via', '203.0.113.2')
    web = start('web', 'filtering=False\n' + SERVER)
    py('exit', 'from cascade_dns_exit import protect;protect(True)')
    resolver = start('exit', 'filtering=True\n' + SERVER)
    path = entry_root / 'state.json'
    state = json.loads(path.read_text())
    policy = start('ru', 'from cascade_dns import Policy;import json;from pathlib import Path;'
                         f'Policy().serve(lambda:json.loads(Path({str(path)!r}).read_text()))')
    time.sleep(.5)
    assert all(p.poll() is None for p in (resolver, web, policy))
    def query(expected):
        py('client', 'from cascade_dns_exit import lookup,TARGETS\n'
                     'for target in TARGETS:\n'
                     ' for tcp in (True,False):\n'
                     '  got=lookup("example.org",tcp,(target,53))\n'
                     f'  assert list(map(str,got))==[{expected!r}],(target,tcp,got)')
    def direct_must_fail(name):
        py(name, 'from cascade_dns_exit import lookup,EXIT,DNS_PORT\n'
                 'for tcp in (False,True):\n'
                 ' try: lookup("example.org",tcp,(EXIT,DNS_PORT),.4)\n'
                 ' except OSError: pass\n'
                 ' else: raise AssertionError("Private listener accepted a direct request")')
    def fixed_source(expected, port=20553):
        # Reuse an identical UDP tuple across explicit revocation. A fresh
        # ephemeral port alone could hide a broken conntrack deletion.
        py('client', 'from cascade_dns_exit import lookup,socket\n'
                     'original=socket.socket\n'
                     'def bound(*args):\n'
                     f' s=original(*args);s.bind(("10.77.0.2",{port}));return s\n'
                     'socket.socket=bound\n'
                     'got=lookup("example.org",False,("1.1.1.1",53))\n'
                     f'assert list(map(str,got))==[{expected!r}],got')
    def cycle(status, expected):
        result = py('exit', f'from cascade_dns_exit import cycle; result=cycle({status!r},'
                            '{"provider":"adguard","blocklist":"normal"});'
                            f'assert result=={expected!r},result')
        for line in result.stderr.splitlines():
            if line.startswith('WARNING:root:DNS:'):
                print(line, flush=True)
    def mapped_count():
        # Read only our synthetic traffic inside the isolated exit. Report
        # counts, not connection details. Keep the actual wire assertion below.
        try:
            rows = ns('exit', 'conntrack', '-L', '-f', 'ipv4', '-p', 'udp',
                      '--orig-src', '10.78.254.1', '--orig-dst', '1.1.1.1', '--dport', '53').stdout
        except subprocess.CalledProcessError:
            return 'unavailable'
        return sum({'src=10.78.254.2', 'sport=53053'} <= set(row.split()) for row in rows.splitlines())
    def set_policy(value):
        state['dns_filter'] = value
        pending = path.with_suffix('.next')
        pending.write_text(json.dumps(state))
        pending.replace(path)
    try:
        # Without a lease, the VPN goes to its original resolvers.
        cycle('degraded', 'idle')
        direct_must_fail('web')
        query('93.184.216.35')
        fixed_source('93.184.216.35')
        set_policy(True)
        cycle('idle', 'active')
        fixed_source('93.184.216.34')
        # A partial reload can leave both marker chains but remove their rules.
        ns('exit', 'nft', 'flush', 'chain', 'inet', 'relay_dns_exit', 'relay_dns_v1')
        ns('exit', 'nft', 'flush', 'chain', 'inet', 'relay_dns_guard', 'relay_dns_guard_v1')
        query('93.184.216.35')
        cycle('active', 'active')
        query('93.184.216.34')
        direct_must_fail('ru')
        direct_must_fail('web')
        fixed_source('93.184.216.34')
        before = mapped_count()
        set_policy(False)
        cycle('active', 'idle')
        print(f'DNS: synthetic UDP DNAT mappings on disable: {before} -> {mapped_count()}', flush=True)
        fixed_source('93.184.216.35')
        query('93.184.216.35')
        set_policy(True)
        cycle('idle', 'active')
        fixed_source('93.184.216.34')
        query('93.184.216.34')
        # Simulate a hung watchdog. Its process does not get to run cleanup.
        time.sleep(22)
        query('93.184.216.35')
        # Use a new port during the outage, then reuse it after recovery.
        fixed_source('93.184.216.35', 20554)
        cycle('degraded', 'active')  # watch() marks an expired lease degraded
        fixed_source('93.184.216.34', 20554)
        query('93.184.216.34')
        # A dead resolver must not stop forwarding other requests.
        resolver.terminate()
        resolver.wait(timeout=3)
        py('exit', 'from cascade_dns_exit import healthy,apply\n'
                   'try: ok=healthy()\n'
                   'except OSError: ok=False\n'
                   'assert not ok\n'
                   'apply(False)')
        query('93.184.216.35')
        print('PASS: real WG DNS policy, UDP/TCP, tunnel and uplink guards, same-tuple disable, lease expiry and recovery')
    finally:
        set_policy(False)
        for process in (policy, resolver, web):
            process.terminate()
            process.wait(timeout=3)
        py('exit', 'from cascade_dns_exit import apply,protect;apply(False);protect(False)')
