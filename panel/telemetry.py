"""One sampler per protocol for the single gunicorn worker, independent of open tabs."""
import datetime
import json
import logging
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
