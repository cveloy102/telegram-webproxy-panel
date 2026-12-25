"""Small host sampler. The exit only answers its fixed WireGuard peer."""
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
from collections import deque

ENTRY, EXIT, PORT = '10.78.254.1', '10.78.254.2', 53918
LINK = 'wg-cascade'
SERVICES = {'relay-panel':'Панель', 'mtproxy':'MTProxy', 'tproxy-server':'Telegram',
            'amneziawg-server':'AmneziaWG', 'qwdtt-server':'qWDTT', 'hysteria-server':'Hysteria',
            'relay-cascade-engine':'Каскад', 'caddy':'Caddy', 'AdGuardHome':'DNS'}
RUNTIME = Path('/run/relay-monitor')


def read(path):
    return Path(path).read_text().strip()


def network():
    # Count only the default external interface, never the encapsulated copy.
    for row in read('/proc/net/route').splitlines()[1:]:
        dev, dest, _, flags, *_ = row.split()
        if dest == '00000000' and int(flags,16)&1 and dev != LINK:
            path = Path('/sys/class/net') / dev / 'statistics'
            return dev, int(read(path/'rx_bytes')), int(read(path/'tx_bytes'))
    return None


class Sampler:
    def __init__(self):
        self.prev = None

    def sample(self):
        stamp = time.monotonic()
        cpu = [int(x) for x in read('/proc/stat').splitlines()[0].split()[1:9]]
        total, idle = sum(cpu), sum(cpu[3:5])
        mem = {l.split(':')[0]:int(l.split()[1])*1024 for l in read('/proc/meminfo').splitlines()}
        disk = shutil.disk_usage('/')
        net = network()
        cores = os.cpu_count() or 1
        services, used = {}, {}
        data = dict(cpu=None, cores=cores, ram=[mem['MemTotal']-mem['MemAvailable'],mem['MemTotal']],
                    disk=[disk.used,disk.total], uptime=int(float(read('/proc/uptime').split()[0])),
                    net=None, services=services)
        last = self.prev
        if last:
            elapsed = stamp-last[0]
            if total>last[1]:
                data['cpu'] = max(0,min(100,round(100*(1-(idle-last[2])/(total-last[1])),1)))
            if net and last[3] and net[0]==last[3][0] and elapsed>0:
                data['net'] = [round(max(0,x-y)*8/elapsed/1e6,3) for x,y in zip(net[1:],last[3][1:])]
        for key in SERVICES:
            path = Path('/sys/fs/cgroup/system.slice')/(key+'.service')
            try:
                current = int(read(path/'memory.current'))
                val = int(read(path/'cpu.stat').splitlines()[0].split()[1])
            except (OSError,ValueError,IndexError):
                continue
            used[key] = val
            pct = None
            if last and key in last[4] and val>=last[4][key] and elapsed>0:
                pct = round((val-last[4][key])/10000/elapsed/cores,1)
            services[key] = [pct,current]
        self.prev = stamp,total,idle,net,used
        return data


def tunnel_socket(local):
    sock = socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET,socket.SO_BINDTODEVICE,LINK.encode()+b'\0')
        sock.bind((local, PORT if local==EXIT else 0))
        return sock
    except Exception:
        sock.close()
        raise


def serve():
    sampler = Sampler()
    while True:
        try:
            with tunnel_socket(EXIT) as sock:
                deadline = 0
                index = socket.if_nametoindex(LINK)
                while socket.if_nametoindex(LINK)==index:
                    if time.monotonic()>=deadline:
                        packet = json.dumps(sampler.sample(),separators=(',',':')).encode()
                        deadline = time.monotonic()+5
                    sock.settimeout(max(.01,deadline-time.monotonic()))
                    try:
                        token, addr = sock.recvfrom(25)
                        if addr[0]==ENTRY and len(token)==24 and token.startswith(b'metrics1'):
                            sock.sendto(token+packet,addr)
                    except socket.timeout:
                        pass
        except OSError:
            time.sleep(3)


def remote():
    with tunnel_socket(ENTRY) as sock:
        sock.settimeout(1.2)
        sock.connect((EXIT,PORT))
        token = b'metrics1'+secrets.token_bytes(16)
        start = time.monotonic()
        sock.send(token)
        raw = sock.recv(2048)
        if not raw.startswith(token):
            raise ValueError('Wrong sample')
        return json.loads(raw[24:]), round((time.monotonic()-start)*1000,1)


def ping():
    try:
        r = subprocess.run(['ping','-n','-c1','-W1','-I',LINK,EXIT],env=dict(os.environ,LC_ALL='C'),
                           capture_output=True,text=True,timeout=2)
        m = re.search(r'time[=<]([\d.]+)',r.stdout)
        return float(m[1]) if m else (-1 if r.returncode==1 else None)
    except (OSError,subprocess.TimeoutExpired):
        return None


def collect():
    sampler = Sampler()
    histories = {name:deque(maxlen=720) for name in ('entry','exit')}
    failures = 0
    while True:
        start = time.monotonic()
        now = int(time.time())
        data = dict(time=now,entry=sampler.sample(),exit=None,rtt=None)
        if Path('/sys/class/net/'+LINK).exists():
            try:
                data['exit'], data['rtt'] = remote()
            except (ValueError,OSError):
                data['rtt'] = ping()
        else:
            data['rtt'] = -1
        failures = failures+1 if data['rtt']==-1 else 0
        data['down'] = failures>=3
        for key,h in histories.items():
            if data[key] is not None:
                h.append((now,data[key]['cpu']))
                data[key]['history'] = [(t,v) for t,v in h if now-t<3600]
        tmp = RUNTIME/'sample.tmp'
        tmp.write_text(json.dumps(data,separators=(',',':')))
        tmp.replace(RUNTIME/'sample.json')
        time.sleep(max(.1,start+5-time.monotonic()))


if __name__=='__main__':
    serve() if sys.argv[1:]==['exit'] else collect()
