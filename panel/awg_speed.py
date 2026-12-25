"""Only our reserved flower handles on the AWG interface. Never replace its root qdisc."""
import json
import subprocess
import time

BASE = 42000
HANDLE = 0x415747
DIRECTIONS = (('egress','dst_ip','limit_down'),('ingress','src_ip','limit_up'))


def validate(value):
    if type(value) is not int or not 0<=value<=10000:
        raise ValueError('Укажи целое число от 0 до 10 000 Мбит/с.')
    return value


def tc(*args):
    return subprocess.run(['tc',*args],check=True,text=True,capture_output=True,timeout=4).stdout


class SpeedLimits:
    def __init__(self, dev):
        self.dev = dev
        self.applied = None
        self.check_at = 0

    def sync(self, db):
        wanted = {}
        for row in db.execute('SELECT address,limit_up,limit_down FROM users WHERE limit_up!=0 OR limit_down!=0'):
            address = row['address']
            if type(address) is not int or not 2<=address<=254:
                raise ValueError('Неверный адрес профиля')
            for direction,field,name in DIRECTIONS:
                if validate(row[name]):
                    wanted[direction,address] = row[name]
        if self.applied==wanted and time.monotonic()<self.check_at:
            return
        previous,self.applied = self.applied,None
        qdiscs = json.loads(tc('-j','qdisc','show','dev',self.dev))
        if not any(d['kind']=='clsact' for d in qdiscs):
            if wanted:
                tc('qdisc','add','dev',self.dev,'clsact')
            else:
                self.applied = {}
                self.check_at = time.monotonic()+60
                return
        for direction,field,_ in DIRECTIONS:
            base = ['dev',self.dev,direction]
            existing = set()
            for rule in json.loads(tc('-j','filter','show',*base)):
                address = int(rule.get('pref',0))-BASE
                if not 2<=address<=254 or 'options' not in rule:continue
                if rule.get('kind')!='flower' or int(str(rule['options'].get('handle',0)),0)!=HANDLE:
                    if (direction,address) in wanted:raise OSError('tc priority occupied')
                    continue
                existing.add(address)
            for (side,address),rate in wanted.items():
                if side!=direction:continue
                if address in existing and previous and previous.get((side,address))==rate:
                    continue
                burst = max(128*1024,rate*1250)
                tc('filter','replace',*base,'protocol','ip','pref',str(BASE+address),'handle',hex(HANDLE),
                   'flower',field,'10.77.0.'+str(address)+'/32','action','police','rate',str(rate)+'mbit',
                   'burst',str(burst),'mtu','131072','conform-exceed','drop/ok')
            for address in existing:
                if (direction,address) not in wanted:
                    tc('filter','del',*base,'protocol','ip','pref',str(BASE+address),'handle',hex(HANDLE),'flower')
        self.applied = wanted
        self.check_at = time.monotonic()+30
