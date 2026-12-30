"""Local-only fixture. Flask, owner auth, controllers and storage are real.
Only daemon/system boundaries are replaced; never load credentials from a deployment.
"""
import base64
import json
import os
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

def configure(tmp):
    os.environ.update(RELAY_TEST='1', RELAY_DATA=str(tmp), RELAY_USAGE=str(tmp/'usage'),
                      RELAY_MIGRATION_DATA=str(tmp/'migration'), RELAY_ROOT=str(tmp/'tg'),
                      RELAY_BUFER_ADDRESS='https://bufer.example.invalid', RELAY_BUFER_SOCKET='/test/no-socket',
                      RELAY_BACKUP_SOCKET=str(tmp/'offline'), RELAY_QWDTT_UNIT=str(tmp/'q-unit'), RELAY_AWG_UNIT=str(tmp/'awg-unit'),
                      RELAY_SVALKA_CREDENTIALS=str(tmp/'svalka.json'))
    (tmp/'q-unit').touch(); (tmp/'awg-unit').touch()
    (tmp/'svalka.json').write_text(json.dumps(dict(email='local@example.invalid',password='local-only',domain='svalka.example.invalid')))

def install(tmp, stack):
    import app, helper, awg_routes, awg_control, hy2_routes, hy2_control, qwdtt_routes, qwdtt_control
    import migration_routes, cascade_routes, backup_routes, backup_notify, svalka_routes, buferturn_routes, telemetry
    fix=lambda obj,key,value: stack.enter_context(patch.object(obj,key,value))
    fix(backup_notify,'changed',lambda *a:None)
    fix(app,'backup_changed',lambda *a:None)
    fix(telemetry,'RUNTIME',tmp/'monitor')
    telemetry.RUNTIME.mkdir()
    fix(awg_control,'key',lambda:base64.b64encode(os.urandom(32)).decode())
    fix(awg_control,'public_key',lambda v:v)
    st=SimpleNamespace(fail=set(),issues=[],feeds={},sv_users=[],signup=False, backup={}, updates={},cascade={},migration={'phase':'running','services':['fixture'],'backup':{'uploaded':0}},management_ops=[])
    st.backup.update(folder='',recipient='',automatic=False,connected=False,running=False,pending=False,uploaded=0,error='')
    st.updates.update(current='0.8.0',tag='v0.8.0',available=False,checked=int(time.time()),history=[],job={})
    st.cascade.update(enabled=True,configured=True,host='192.0.2.12',name='Test exit',port=51820,last_check=None)
    def back(req):
        if 'backup' in st.fail: raise OSError('Fixture backup unavailable')
        if req['op']!='status':st.management_ops.append(('backup',req['op']))
        if req['op']=='configure': st.backup.update({k:v for k,v in req.items() if k!='op'})
        if req['op']=='connect':st.backup['connected']=True
        return st.backup.copy()
    fix(backup_routes,'helper',back)
    def migrate(req):
        if 'migration' in st.fail:raise OSError('Fixture migration unavailable')
        if req['op']!='migration_status':
            assert req['confirm']=='fixture.example.invalid'
            st.management_ops.append(('migration',req['op']))
            st.migration['phase']='stopped' if req['op']=='migration_stop' else 'running'
        return st.migration.copy()
    fix(migration_routes,'helper',migrate)
    import cascade_control
    cr=tmp/'cascade';cr.mkdir()
    engine=cascade_control.Controller(cr,uids=[1001,1002])
    ru=base64.b64encode(b'r'*32).decode()
    exit_key=base64.b64encode(b'e'*32).decode()
    (cr/'public.key').write_text(ru); (cr/'private.key').write_text(base64.b64encode(b'p'*32).decode())
    # Public-form IP only to satisfy config validation; no network calls are made.
    cascade_control.atomic(engine.path,dict(schema=1,enabled=True,host='93.184.216.34',name='Test exit',port=51820,exit_public_key=exit_key))
    fix(cascade_control,'run',lambda *a,**kw: SimpleNamespace(stdout=''))
    fix(cascade_control,'remove_runtime',lambda *a,**kw:None)
    fix(engine,'stop_clients',lambda:[]);fix(engine,'start_clients',lambda *a:None)
    fix(engine,'apply',lambda *a:None)
    def probe(state):
        if 'cascade' in st.fail: raise ValueError('Fixture exit unavailable')
        engine.last_check=dict(ok=True,ip=state['host'],time=int(time.time()))
        return engine.last_check
    fix(engine,'probe',probe);fix(cascade_routes,'helper',engine.call);st.engine=engine
    tg=tmp/'tg';tg.mkdir(); helper.atomic(tg/'users.json',dict(host='tg.example.invalid',paused=False,events=[],users=[
          dict(id='default',name='Тест',group='Личное',secret='a'*32,enabled=True,created=1)]))
    tgctl=helper.Controller(tg,apply=lambda s:None)
    def main(req):
        if req['op'].startswith('updates.'):
            if 'updates' in st.fail: raise OSError('Fixture updater unavailable')
            if req['op']!='updates.status':st.management_ops.append(('updates',req['op']))
            return st.updates.copy()
        return tgctl.call(req)
    fix(app,'helper',main)
    aw=awg_control.Controller(tmp/'awg',{'awg_domain':'vpn.example.invalid','awg_port':51820},test=True)
    aw.call(dict(op='create',name='Александр',group='Семья'))
    fix(awg_routes,'helper',aw.call)
    config=tmp/'hy2.yaml';config.write_text(json.dumps({'listen':':24443','acme':{'domains':['hy.example.invalid']},'auth':{'password':'fixture-hy2'}}))
    hy=hy2_control.Controller(tmp/'hy2',config,test=True)
    fix(hy,'stats_api',lambda *a: {})
    fix(hy2_routes,'helper',hy.call)
    q=qwdtt_control.Controller(tmp/'qwdtt',test=True)
    q.save_settings(dict(host='q.example.invalid',port=56000,routing='cascade'))
    fix(qwdtt_control,'cascade_state',lambda:{})
    rows={}
    def upstream(action='',data=None):
        if action=='' and data is None: return dict(passwords=[dict(row,password=pw) for pw,row in rows.items()])
        if not action:
            pw='local-pass-'+str(len(rows))
            rows[pw]=dict(label=data['label'],vk_hash=data['vk_hash'],max_devices=data['max_devices'],device_ids=[],
                          expires_at=int(time.time())+int(data['days'])*86400,is_deactivated=False,down_bytes=0,up_bytes=0,active_devices=0)
        else:
            pw=data['password']
            if action=='update': rows[pw].update({k:v for k,v in data.items() if k in ('label','vk_hash','max_devices')})
            elif action=='delete': del rows[pw];return dict(deleted=True)
            elif action in ('activate','deactivate'): rows[pw]['is_deactivated']=(action=='deactivate')
            else: raise AssertionError(action)
        return dict(rows[pw],password=pw)
    q.client=SimpleNamespace(call=upstream)
    fix(qwdtt_routes,'helper',q.call)
    q.call(dict(op='create',name='Test qWDTT',hash='AbCdEfGh12345678',days='30',devices='1'))
    def sv(method,path,body=None,token=None):
        if 'svalka' in st.fail: raise OSError('Fixture PocketBase unavailable')
        if 'auth-with-password' in path: return {'token':'test-owner'}
        if path=='/api/svalka/info': return {'signup':st.signup}
        if 'svalka_settings' in path:
            if method=='GET':return dict(items=[{'id':'setting'}])
            st.signup=(body['value']=='true');return {}
        if '/users/records' in path:
            if method=='GET': return dict(items=st.sv_users[:])
            if method=='POST': st.sv_users.append(dict(id='a'*15,email=body['email'],created='2026-01-01'));return {}
            if method=='DELETE': st.sv_users.clear();return {}
        raise AssertionError((method,path))
    fix(svalka_routes,'call',sv)
    for i in [1,2]:st.feeds[f'0000000000004000800000000000000{i}']=f'Feed {i}'
    def bufer(path,m):
        if m['op']=='list':
            if 'bufer_state' in st.fail:raise buferturn_routes.Refusal('unavailable')
            return dict(feeds=[dict(id=k,name=v) for k,v in st.feeds.items()])
        if m['op']=='create':
            st.management_ops.append(('bufer','create'))
            uid=f'0000000000004000800000000000000{len(st.feeds)+1}'
            st.feeds[uid]=m['name']
            return dict(id=uid,name=m['name'],space=m['space'])
        if m['op']=='issue':
            st.issues.append((m['id'],m['space'],m['invite']))
            if 'bufer' in st.fail:raise buferturn_routes.Refusal('unavailable')
            return dict(expiresAt=int(time.time()*1000)+120000)
        raise AssertionError(m['op'])
    fix(buferturn_routes,'call',bufer)
    def sample(mode):
        now=time.time();enabled=mode not in ('disabled','unknown')
        app.monitoring.cascade=dict(enabled=enabled,name='Fixture exit',checked_at=0 if mode=='unknown' else now)
        host=dict(cpu=12,cores=2,uptime=10000,ram=[100,200],disk=[400,1000],net=[1,2],history=[],services={})
        snapshot=dict(time=now-20 if mode=='stale' else now,entry=host,rtt=15,down=(mode=='down'))
        if mode=='ok':snapshot['exit']=dict(host,cpu=34)
        (telemetry.RUNTIME/'sample.json').write_text(json.dumps(snapshot))
    st.sample=sample
    return st
