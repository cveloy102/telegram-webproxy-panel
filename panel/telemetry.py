"""One sampler per protocol for the single gunicorn worker, independent of open tabs."""
import datetime
import json
import logging
import math
from pathlib import Path
import threading
import time
from collections import deque
from host_metrics import SERVICES, RUNTIME

LOG = logging.getLogger(__name__)


class Rates:
    def __init__(self, path, offset=0):
        self.lock = threading.Lock()
        self.path = path
        self.zone = datetime.timezone(datetime.timedelta(hours=offset))
        self.stamp = 0
        self.prev = {}
        self.points = {}
        self.daily = {}
        self.day = ''
        self.saved = 0
        try:
            old = json.loads(path.read_text())
            self.day, self.daily = old['day'], old['daily']
        except (OSError,ValueError,TypeError,KeyError):
            pass

    def ingest(self, stamp, counters):
        day = datetime.datetime.fromtimestamp(stamp,self.zone).date()
        with self.lock:
            if stamp<=self.stamp:
                return
            if self.day!=str(day):
                self.day, self.daily = str(day), {}
            dt = stamp-self.stamp
            self.points = {k:v for k,v in self.points.items() if k in counters}
            self.daily = {k:v for k,v in self.daily.items() if k in counters}
            for key, pair in counters.items():
                points = self.points.setdefault(key,deque(maxlen=65))
                prev = self.prev.get(key)
                if not prev or dt>20 or any(type(v)!=int or v<0 for v in (*pair,*prev)) or any(x<y for x,y in zip(pair,prev)):
                    points.clear()
                    continue
                down, up = [(x-y)*8/dt/1e6 for x,y in zip(pair,prev)]
                points.append([stamp,round(down,5),round(up,5)])
                if down or up:
                    stats = self.daily.setdefault(key,[0,0,0])
                    stats[0] = max(stats[0],down)
                    stats[1] += down*dt
                    stats[2] += dt
            self.prev,self.stamp = counters,stamp
            if stamp-self.saved>=60:
                tmp = self.path.with_suffix('.tmp')
                tmp.write_text(json.dumps(dict(day=self.day,daily=self.daily)))
                tmp.replace(self.path)
                self.saved = stamp

    def snapshot(self, now):
        with self.lock:
            if not 0<=now-self.stamp<=20:
                return {}
            result = {}
            for key, points in self.points.items():
                if not points:
                    continue
                peak, volume, duration = self.daily.get(key,[0,0,0])
                result[key] = dict(down=points[-1][1],up=points[-1][2],peak=round(peak,3),
                                   avg=round(volume/duration,3) if duration else 0,
                                   history=[p for p in points if p[0]>=now-300])
            return result


def counters(proto, state):
    if proto=='qwdtt':
        if not state['online']:return None
        return state['checked_at'],{p['id']:(p['down_bytes'],p['up_bytes']) for p in state['profiles']}
    if not state.get('telemetry_ok'):return None
    return state['updated'],{p['id']:(p['down'],p['up']) for p in state['users']}


def cascade_indicator(snapshot, now=None):
    """Classify the *current* cascade, not merely its configured switch.

    Monitor.snapshot already discards stale host and controller samples. Check
    host age again for any caller providing a raw snapshot. A ping alone does
    not establish that the exit's telemetry responder is healthy.
    """
    now = time.time() if now is None else now
    def number(v):
        return type(v) in (int,float) and -10**18 <= v <= 10**18 and math.isfinite(v)
    def host(v):
        return isinstance(v,dict) and (
            number(v.get('cpu')) and 0 <= v['cpu'] <= 100 or
            any(isinstance(v.get(k),(list,tuple)) and len(v[k])==2 and
                all(number(x) and x >= 0 for x in v[k]) and
                (k=='net' or 0 <= v[k][0] <= v[k][1] and v[k][1]>0)
                for k in ('ram','disk','net')))
    cascade = snapshot.get('cascade')
    stamp = snapshot.get('time')
    if not isinstance(cascade,dict) or cascade.get('unknown') or type(cascade.get('enabled')) is not bool:
        state, text = 'unknown', 'Состояние каскада неизвестно'
    elif cascade['enabled'] is False:
        state, text = 'disabled', 'Каскад выключен'
    elif not number(stamp) or not 0 <= now-stamp < 16 or not host(snapshot.get('entry')):
        state, text = 'stale', 'Нет свежих данных мониторинга'
    elif snapshot.get('down') is True:
        state, text = 'down', 'Туннель недоступен'
    elif not host(snapshot.get('exit')):
        state, text = 'noexit', 'Нет свежих данных с выхода'
    elif snapshot.get('down') is not False or not number(snapshot.get('rtt')) or snapshot['rtt'] < 0:
        state, text = 'noprobe', 'Нет свежего замера туннеля'
    else:
        state, text = 'healthy', 'Каскад подключён: туннель и мониторинг выхода доступны'
    return {'state':state,'text':text}


class Monitor:
    def __init__(self, data):
        self.rates = {k:Rates(data/('rates-'+k+'.json'),offset)
                      for k,offset in [('tg',0),('awg',6),('hy2',0),('qwdtt',0)]}
        self.cascade = {}

    def sample(self, proto, helper):
        state = helper({'op':'status'})
        if proto=='cascade':
            self.cascade = {'enabled':bool(state.get('configured') and state.get('enabled')),
                            'name':str(state.get('name') or 'EXIT')[:40], 'checked_at':time.time()}
        else:
            pair = counters(proto,state)
            if pair:self.rates[proto].ingest(*pair)

    def start(self):
        import awg_routes, hy2_routes, qwdtt_routes, cascade_routes
        def loop(proto,helper):
            while True:
                start = time.monotonic()
                try:
                    self.sample(proto,helper)
                except (ValueError,OSError):
                    pass  # Optional protocol or temporarily unavailable controller.
                except Exception:
                    LOG.exception('Sampling failed: %s',proto)
                time.sleep(max(.1,start+5-time.monotonic()))
        for proto,helper in [('awg',awg_routes.helper),('hy2',hy2_routes.helper),
                             ('qwdtt',qwdtt_routes.helper),('cascade',cascade_routes.helper)]:
            threading.Thread(target=loop,args=(proto,helper),daemon=True).start()

    def snapshot(self, proto):
        now = time.time()
        try:
            data = json.loads((RUNTIME/'sample.json').read_text())
            if not 0<=now-data['time']<16:data = {}
        except (OSError,ValueError,KeyError,TypeError):
            data = {}
        cascade = self.cascade
        if not 0 <= now-cascade.get('checked_at', 0) < 16:
            cascade = {'unknown':True}
        if not cascade.get('enabled'):
            data.pop('exit',None)
        data.update(cascade=cascade,labels=SERVICES,
                    rates=self.rates[proto].snapshot(now) if proto in self.rates else {})
        return data
