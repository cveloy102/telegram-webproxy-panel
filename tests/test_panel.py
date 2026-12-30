import importlib.util
import json
import os
import pathlib
import tempfile
import time
import unittest
import hashlib
import re

BASE = pathlib.Path(__file__).resolve().parents[1] / "panel"
import sys
sys.path.insert(0,str(BASE))
temp = tempfile.TemporaryDirectory()
root = pathlib.Path(temp.name)
os.environ['RELAY_TEST'] = '1'
os.environ['RELAY_DATA'] = str(root)
os.environ['RELAY_USAGE'] = str(root / 'usage.json')
code = 'test-setup-token'
(root / 'auth.json').write_text(json.dumps({'host':'proxy.example.com','session_key':'test-session-secret',
    'setup_hash':hashlib.sha256(code.encode()).hexdigest(),'setup_expires':time.time()+3600}))
import app as panel
from helper import Controller, atomic

class PanelTests(unittest.TestCase):
    def test_update_requires_owner_origin_csrf_password_and_fresh_otp(self):
        from unittest.mock import patch
        base='https://proxy.example.com'
        url='/control/api/updates'
        self.assertEqual(self.client.get(url,base_url=base).status_code,401)
        self.assertEqual(self.client.get('/control/updates',base_url=base).status_code,302)
        self.setup_owner()
        with patch('buferturn_routes.config',return_value=None):
            page=self.client.get('/control/updates',base_url=base)
        self.assertEqual(page.status_code,200)
        token=re.search(r'name="csrf" content="([^"]+)"',page.text).group(1)
        headers={'Origin':base,'X-CSRF-Token':token}
        step=panel.owner()['last_step']+1
        data=dict(op='start',tag='v0.8.0',password='bad',otp=panel.otp(panel.owner()['totp'],step))
        def post():return self.client.post(url,base_url=base,json=data,headers=headers)
        with patch.object(panel,'helper',return_value={}) as helper:
            self.assertEqual(self.client.post(url,base_url=base,json=data).status_code,403)
            self.assertEqual(post().status_code,403)
            helper.assert_not_called()
            data['password']='a-long-test-password'
            self.assertEqual(post().status_code,200)
            self.assertEqual(post().status_code,403)
            helper.assert_called_once_with({'op':'updates.start','tag':'v0.8.0'})

    def test_rename_all_protocols_requires_owner_csrf_and_forwards_exact_id(self):
        from unittest.mock import patch
        url='https://proxy.example.com'
        payload={'op':'rename','id':'u_one','name':'Новое <имя>'}
        for route in ('action','awg/action','hy2/action'):
            self.assertEqual(self.client.post('/control/api/'+route,base_url=url,json=payload).status_code,403)
        self.setup_owner()
        page=self.client.get('/control/amnezia',base_url=url)
        token=re.search(r'name="csrf" content="([^"]+)"',page.text).group(1)
        for route,target in [('action','app.helper'),('awg/action','awg_routes.helper'),('hy2/action','hy2_routes.helper')]:
            with patch(target,return_value={'ok':True}) as helper,patch('app.backup_changed'):
                self.assertEqual(self.client.post('/control/api/'+route,base_url=url,json=payload).status_code,403)
                helper.assert_not_called()
                result=self.client.post('/control/api/'+route,base_url=url,json=payload,
                    headers={'Origin':url,'X-CSRF-Token':token})
                self.assertEqual(result.status_code,200)
                helper.assert_called_once_with(payload)

    def test_telegram_rename_never_applies_or_changes_connection_keys(self):
        from unittest.mock import Mock
        folder=root/'rename-controller';folder.mkdir(exist_ok=True)
        original={'host':'proxy.example.com','paused':False,'users':[
            {'id':'default','name':'Прежнее имя','group':'Личное','secret':'a'*32,'enabled':True,'created':1},
            {'id':'other','name':'Другой','group':'Семья','secret':'b'*32,'enabled':True,'created':2}]}
        atomic(folder/'users.json',original)
        apply=Mock(side_effect=AssertionError('Rename must not apply network settings'))
        controller=Controller(folder,apply=apply)
        controller.call({'op':'rename','id':'default','name':'  Новое <имя>  '})
        state=controller.read();apply.assert_not_called()
        self.assertEqual(state['users'][0],{**original['users'][0],'name':'Новое <имя>'})
        self.assertEqual(state['users'][1],original['users'][1])
        self.assertEqual(controller.call({'op':'key','id':'default'})['secret'],'a'*32)
        for name in ('','  ','x'*41,'bad\nname',None,{},True):
            with self.subTest(name=name),self.assertRaises(ValueError):
                controller.call({'op':'rename','id':'default','name':name})
        with self.assertRaises(ValueError):controller.call({'op':'rename','id':'missing','name':'Имя'})
        self.assertEqual(controller.read(),state)

    def test_awg_routing_actions_require_owner_csrf_and_allowlist(self):
        from unittest.mock import patch
        url='https://proxy.example.com'
        payload={'op':'routing','id':'u_one','routing':'ru_split'}
        with patch('awg_routes.helper') as helper:
            self.assertEqual(self.client.post('/control/api/awg/action',base_url=url,json=payload).status_code,403)
            helper.assert_not_called()
        self.setup_owner()
        page=self.client.get('/control/amnezia',base_url=url)
        self.assertIn('routing-status',page.text)
        token=re.search(r'name="csrf" content="([^"]+)"',page.text).group(1)
        with patch('awg_routes.helper',return_value={'ok':True}) as helper:
            self.assertEqual(self.client.post('/control/api/awg/action',base_url=url,json=payload).status_code,403)
            helper.assert_not_called()
            for op in ('routing','geo_update','geo_rollback','route_check'):
                data=dict(payload,op=op)
                result=self.client.post('/control/api/awg/action',base_url=url,json=data,
                    headers={'Origin':url,'X-CSRF-Token':token})
                self.assertEqual(result.status_code,200)
                helper.assert_called_with(data)
            result=self.client.post('/control/api/awg/action',base_url=url,json={'op':'shell'},
                headers={'Origin':url,'X-CSRF-Token':token})
            self.assertEqual(result.status_code,400)

    def test_cascade_owner_api_and_service_errors(self):
        from unittest.mock import patch
        self.setup_owner();url='https://proxy.example.com'
        page=self.client.get('/control/cascade',base_url=url)
        for asset in ('cascade.js','cascade.css'):
            response=self.client.get('/control/static/'+asset,base_url=url)
            self.assertEqual(response.status_code,200)
            response.close()
        token=re.search(r'name="csrf" content="([^"]+)"',page.text).group(1)
        headers={'Origin':url,'X-CSRF-Token':token}
        payload={'op':'configure','name':'Norway','host':'138.16.143.97','port':51821}
        with patch('cascade_routes.helper',return_value={'enabled':False}) as helper:
            result=self.client.post('/control/api/cascade/action',base_url=url,json=payload,headers=headers)
            self.assertEqual(result.status_code,200);helper.assert_called_once_with(payload)
        with patch('cascade_routes.helper',side_effect=ValueError('Проверка выхода не прошла')):
            result=self.client.post('/control/api/cascade/action',base_url=url,json={'op':'enable'},headers=headers)
            self.assertEqual(result.status_code,400);self.assertIn('Проверка',result.json['error'])
        with patch('cascade_routes.helper',side_effect=OSError):
            self.assertEqual(self.client.get('/control/api/cascade/state',base_url=url).status_code,503)

    def test_all_api_posts_reject_non_object_payload_without_server_errors(self):
        from unittest.mock import patch
        self.setup_owner();url='https://proxy.example.com'
        page=self.client.get('/control/telegram',base_url=url)
        token=re.search(r'name="csrf" content="([^"]+)"',page.text).group(1)
        headers={'Origin':url,'X-CSRF-Token':token}
        paths=('action','key','settings','ack','hy2/action','hy2/key','awg/action','awg/key','backup/action','migration/action','cascade/action')
        with patch.object(panel,'helper') as helper:
            for path in paths:
                for body in ('[]','[1]','null','42','true','"text"','{broken'):
                    with self.subTest(path=path,body=body):
                        response=self.client.post('/control/api/'+path,base_url=url,headers=headers,data=body,content_type='application/json')
                        self.assertEqual(response.status_code,400)
                        self.assertEqual(response.headers['Cache-Control'],'no-store')
            helper.assert_not_called()

    def test_all_protocol_and_management_pages_require_owner_and_protect_api(self):
        url='https://proxy.example.com'
        for name in ('hysteria','amnezia','backups','migration','cascade'):
            self.assertEqual(self.client.get('/control/'+name,base_url=url).status_code,302)
        for name in ('state','hy2/state','awg/state','backup/state','migration/state','cascade/state'):
            self.assertEqual(self.client.get('/control/api/'+name,base_url=url).status_code,401)
        self.setup_owner()
        for name in ('action','key','settings','ack','hy2/action','hy2/key','awg/action','awg/key','backup/action','migration/action','cascade/action'):
            for origin in ('https://evil.example',None):
                self.assertEqual(self.client.post('/control/api/'+name,base_url=url,json={},headers={'Origin':origin} if origin else {}).status_code,403)

    def test_default_dashboard_and_safe_return_after_auth(self):
        from unittest.mock import patch
        url='https://proxy.example.com'
        self.setup_owner()
        with patch.object(panel,'AWG_UNIT',root/'temporary-awg-unit'):
            # No optional protocol installed: retain a useful TG-only landing.
            self.assertTrue(self.client.get('/control/',base_url=url).headers['Location'].endswith('/control/telegram'))
            (root/'temporary-awg-unit').touch()
            self.assertTrue(self.client.get('/control/',base_url=url).headers['Location'].endswith('/control/amnezia'))
            direct=self.client.get('/control/telegram',base_url=url)
            self.assertEqual(direct.status_code,200)
            self.assertIn('Telegram Web Proxy',direct.text)
            self.assertNotIn('Свои люди. Свои ключи.',direct.text)
        self.post('logout')
        pending=self.client.get('/control/hysteria',base_url=url)
        self.assertEqual(pending.status_code,302)
        page=self.client.get(pending.headers['Location'],base_url=url)
        self.assertIn('name="next" value="/control/hysteria"',page.text)
        with panel.db() as conn:
            conn.execute('INSERT INTO recovery VALUES(?)',(panel.recovery_hash('DEEPLINKTEST'),))
        logged=self.post('login',password='a-long-test-password',otp='DEEPLINKTEST',next='/control/hysteria')
        self.assertTrue(logged.headers['Location'].endswith('/control/hysteria'))
        self.post('logout')
        malicious=self.client.get('/control/?next=https://evil.example/',base_url=url)
        self.assertIn('name="next" value=""',malicious.text)
        with panel.db() as conn:
            conn.execute('INSERT INTO recovery VALUES(?)',(panel.recovery_hash('REDIRECTTEST'),))
        logged=self.post('login',password='a-long-test-password',otp='REDIRECTTEST',next='https://evil.example/')
        self.assertEqual(logged.status_code,302)
        self.assertTrue(logged.headers['Location'].endswith('/control/'))
        self.assertNotIn('evil.example',logged.headers['Location'])

    def test_shared_navigation_highlights_current_protocol_or_management_page(self):
        self.setup_owner()
        for path in ('/control/telegram','/control/hysteria','/control/amnezia','/control/backups','/control/migration','/control/cascade'):
            with self.subTest(path=path):
                response=self.client.get(path,base_url='https://proxy.example.com')
                self.assertEqual(response.status_code,200)
                self.assertEqual(response.text.count('aria-current="page"'),1)
                self.assertIn('href="'+path+'" aria-current="page"',response.text)
                for label in ('Протоколы','Управление сервером','AmneziaWG','Резервные копии','Перенос сервера'):self.assertIn(label,response.text)

    def test_amnezia_auth_csrf_export_and_unavailable_service(self):
        from unittest.mock import patch
        url='https://proxy.example.com'
        self.assertEqual(self.client.get('/control/api/awg/state',base_url=url).status_code,401)
        self.assertEqual(self.client.get('/control/amnezia',base_url=url).status_code,302)
        self.setup_owner()
        page=self.client.get('/control/amnezia',base_url=url)
        self.assertEqual(page.status_code,200)
        token=re.search(r'name="csrf" content="([^"]+)"',page.text).group(1)
        self.assertEqual(self.client.post('/control/api/awg/key',base_url=url,json={'id':'u_one'}).status_code,403)
        headers={'Origin':url,'X-CSRF-Token':token}
        with patch('awg_routes.helper',return_value={'conf':'[Interface]\nPrivateKey = synthetic\n','filename':'u_one.conf','enabled':True}):
            response=self.client.post('/control/api/awg/key',base_url=url,json={'id':'u_one'},headers=headers)
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json['filename'],'u_one.conf')
            self.assertTrue(response.json['qr'])
            self.assertEqual(response.headers['Cache-Control'],'no-store')
        from test_amnezia_export import CONF,decode
        with patch('awg_routes.helper',return_value={'conf':CONF,'filename':'Drug.conf','name':'Друг','enabled':True}) as helper:
            response=self.client.post('/control/api/awg/key',base_url=url,json={'id':'u_one','format':'amnezia'},headers=headers)
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json['filename'],'Drug.vpn')
            self.assertEqual(response.headers['Cache-Control'],'no-store')
            self.assertEqual(decode(response.json['vpn'])['description'],'Друг')
            self.assertTrue(response.json['qr'])
            helper.assert_called_with({'op':'key','id':'u_one'})
            helper.reset_mock()
            response=self.client.post('/control/api/awg/key',base_url=url,json={'id':'u_one','format':'shell'},headers=headers)
            self.assertEqual(response.status_code,400)
            helper.assert_not_called()
        with patch('awg_routes.helper',side_effect=OSError):
            self.assertEqual(self.client.get('/control/api/awg/state',base_url=url).status_code,503)
        with self.client.get('/control/static/amnezia.js',base_url=url) as asset:self.assertEqual(asset.status_code,200)

    def test_ru_beta_is_an_optional_read_only_awg_export(self):
        from unittest.mock import patch
        from test_amnezia_export import CONF
        url='https://proxy.example.com'
        path='/control/api/awg/key'
        payload={'id':'u_one','format':'ru_beta'}
        self.assertIn(self.client.post(path,base_url=url,json=payload).status_code,(401,403))
        self.setup_owner()
        self.assertEqual(self.client.post(path,base_url=url,json=payload).status_code,403)
        page=self.client.get('/control/amnezia',base_url=url)
        headers={'Origin':url,'X-CSRF-Token':re.search(r'name="csrf" content="([^"]+)"',page.text).group(1)}
        profile={'conf':CONF,'filename':'Dlinnoe-imya.conf','name':'Друг','enabled':False}
        with patch('awg_routes.helper',return_value=profile) as helper:
            with patch('awg_routes.qrcode.QRCode',side_effect=AssertionError('No QR for RU-Beta')):
                response=self.client.post(path,base_url=url,json=payload,headers=headers)
            helper.assert_called_once_with({'op':'key','id':'u_one'})
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.headers['Cache-Control'],'no-store')
            self.assertEqual(response.json['filename'],'Dlinnoe-RU-Beta.conf')
            self.assertFalse(response.json['enabled'])
            self.assertNotIn('qr',response.json)
            self.assertNotIn('vpn',response.json)
            self.assertIn('AllowedIPs = 0.0.0.0/',response.json['conf'])
            standard=self.client.post(path,base_url=url,json={'id':'u_one'},headers=headers)
            self.assertEqual(standard.json['conf'],CONF)
            self.assertEqual(standard.json['filename'],profile['filename'])
            self.assertTrue(standard.json['qr'])

    def test_qwdtt_auth_csrf_navigation_and_export(self):
        from unittest.mock import patch
        import qwdtt_routes
        url='https://proxy.example.com'
        self.assertEqual(self.client.get('/control/api/qwdtt/state',base_url=url).status_code,401)
        self.setup_owner()
        with tempfile.TemporaryDirectory() as folder:
            unit=pathlib.Path(folder,'relay-qwdtt.service')
            with patch.object(qwdtt_routes,'UNIT',unit):
                page=self.client.get('/control/qwdtt',base_url=url)
                self.assertEqual(page.status_code,200);self.assertIn('qWDTT не установлен',page.text)
                self.assertNotIn('href="/control/qwdtt"',self.client.get('/control/hysteria',base_url=url).text)
                unit.write_text('[Unit]')
                page=self.client.get('/control/qwdtt',base_url=url)
                self.assertIn('qwdtt.js',page.text);self.assertIn('href="/control/qwdtt"',page.text)
        token=re.search(r'name="csrf" content="([^"]+)"',page.text).group(1)
        headers={'Origin':url,'X-CSRF-Token':token}
        self.assertEqual(self.client.post('/control/api/qwdtt/action',base_url=url,json={'op':'create'}).status_code,403)
        with patch('qwdtt_routes.helper',return_value={'uri':'qwdtt://config?pass=synthetic'}) as helper:
            response=self.client.post('/control/api/qwdtt/key',base_url=url,json={'id':'abc'},headers=headers)
            self.assertEqual(response.status_code,200);self.assertTrue(response.json['qr'])
            self.assertEqual(response.headers['Cache-Control'],'no-store')
            helper.assert_called_with({'op':'export','id':'abc'})
            helper.reset_mock()
            self.assertEqual(self.client.post('/control/api/qwdtt/action',base_url=url,json={'op':'export','id':'abc'},headers=headers).status_code,400)
            self.assertEqual(self.client.post('/control/api/qwdtt/action',base_url=url,json={'op':'migration_ready'},headers=headers).status_code,400)
            helper.assert_not_called()
        with patch('qwdtt_routes.helper',side_effect=ValueError('Для удаления введи точное имя профиля.')):
            response=self.client.post('/control/api/qwdtt/action',base_url=url,json={'op':'delete','id':'abc'},headers=headers)
            self.assertEqual(response.status_code,400);self.assertIn('точное имя',response.json['error'])
        with patch('qwdtt_routes.helper',side_effect=OSError):
            self.assertEqual(self.client.get('/control/api/qwdtt/state',base_url=url).status_code,503)
        with self.client.get('/control/static/qwdtt.js',base_url=url) as asset:self.assertEqual(asset.status_code,200)

    def test_migration_auth_assets_and_frozen_writes(self):
        from unittest.mock import patch
        import migration_state
        self.assertEqual(self.client.get('/control/api/migration/state',base_url='https://proxy.example.com').status_code,401)
        self.setup_owner()
        response=self.client.get('/control/migration',base_url='https://proxy.example.com')
        self.assertEqual(response.status_code,200)
        self.assertIn('migration.js',response.text)
        with self.client.get('/control/static/migration.js',base_url='https://proxy.example.com') as asset:
            self.assertEqual(asset.status_code,200)
        with tempfile.TemporaryDirectory() as folder,patch.object(migration_state,'ROOT',pathlib.Path(folder)):
            pathlib.Path(folder,'blocked').touch()
            self.assertEqual(self.post('api/action',op='create').status_code,409)
            self.assertEqual(self.client.get('/control/migration',base_url='https://proxy.example.com').status_code,200)
            self.assertEqual(self.post('logout').status_code,302)

    def setUp(self):
        from unittest.mock import patch
        import migration_state
        migration = patch.object(migration_state, 'ROOT', root / 'migration')
        migration.start();self.addCleanup(migration.stop)
        self.client=panel.app.test_client()
        with panel.db() as conn:
            for table in ('owner','recovery','events','monitor','failures'):
                conn.execute('DELETE FROM '+table)
        self.client.get('/control/',base_url='https://proxy.example.com')
    def post(self,path,**data):
        page=self.client.get('/control/',base_url='https://proxy.example.com',follow_redirects=True)
        token=re.search(r'(?:name="csrf" value|name="csrf" content)="([^"]+)"',page.text).group(1)
        return self.client.post('/control/'+path,base_url='https://proxy.example.com',
            headers={'Origin':'https://proxy.example.com'},data={'csrf':token,**data})
    def setup_owner(self):
        self.assertEqual(self.post('setup',code=code,password='a-long-test-password').status_code,302)
        seed=panel.owner()['totp']
        self.assertEqual(self.post('enroll',otp=panel.otp(seed,int(time.time())//30)).status_code,200)
    def test_owner_session_lasts_30_days_without_refresh(self):
        from unittest.mock import patch
        self.setup_owner()
        self.post('logout')
        with panel.db() as conn:
            conn.execute('INSERT INTO recovery VALUES(?)',(panel.recovery_hash('SESSIONTEST'),))
        issued=time.time()
        response=self.post('login',password='a-long-test-password',otp='SESSIONTEST')
        self.assertEqual(response.status_code,302)
        from email.utils import parsedate_to_datetime
        from http.cookies import SimpleCookie
        cookie=SimpleCookie();cookie.load(response.headers['Set-Cookie'])
        expires=parsedate_to_datetime(cookie['relay_owner']['expires']).timestamp()
        self.assertAlmostEqual(expires-issued,30*86400,delta=3)
        with patch('time.time',return_value=issued+29*86400):
            response=self.client.get('/control/',base_url='https://proxy.example.com',follow_redirects=True)
            self.assertNotIn('action="/control/login"',response.text)
            self.assertNotIn('Set-Cookie',response.headers)
        with patch('time.time',return_value=issued+31*86400):
            response=self.client.get('/control/',base_url='https://proxy.example.com',follow_redirects=True)
            self.assertIn('action="/control/login"',response.text)
    def test_auth_and_replay(self):
        self.assertEqual(self.client.get('/control/',base_url='https://proxy.example.com').headers['Referrer-Policy'],'same-origin')
        self.assertEqual(self.client.get('/control/api/state',base_url='https://proxy.example.com').status_code,401)
        self.assertEqual(self.client.post('/control/setup',base_url='https://proxy.example.com').status_code,403)
        self.assertEqual(self.post('setup',code='wrong',password='a-long-test-password').status_code,400)
        self.setup_owner()
        self.assertEqual(self.post('setup',code=code,password='other-password').status_code,403)
        seed=panel.owner()['totp']
        self.post('logout')
        self.client.get('/control/',base_url='https://proxy.example.com')
        self.assertEqual(self.post('login',password='a-long-test-password',otp=panel.otp(seed,int(time.time())//30)).status_code,400)
        with panel.db() as conn:
            conn.execute('INSERT INTO recovery VALUES(?)',(panel.recovery_hash('RECOVERYCODE'),))
        self.assertEqual(self.post('login',password='a-long-test-password',otp='RECOVERYCODE').status_code,302)
        self.post('logout');self.client.get('/control/',base_url='https://proxy.example.com')
        self.assertEqual(self.post('login',password='a-long-test-password',otp='RECOVERYCODE').status_code,400)
    def test_controller_rollback_and_pause(self):
        folder=root/'controller';folder.mkdir(exist_ok=True)
        original={'host':'proxy.example.com','paused':False,'users':[{'id':'default','name':'RELAY','group':'Личное','secret':'a'*32,'enabled':True,'created':1}],'events':[]}
        atomic(folder/'users.json',original)
        control=Controller(folder,apply=lambda state:None)
        self.assertNotIn('secret',control.call({'op':'status'})['users'][0])
        control.call({'op':'toggle','id':'default','enabled':False})
        control.call({'op':'toggle','id':'default','enabled':True})
        self.assertEqual(control.call({'op':'key','id':'default'})['secret'],'a'*32)
        control.call({'op':'create','name':'Друг','group':'Друзья'})
        new=control.read()['users'][1]
        self.assertNotEqual(new['secret'],'a'*32)
        control.call({'op':'rotate','id':new['id']})
        self.assertNotEqual(control.read()['users'][1]['secret'],new['secret'])
        before=control.read()
        def fail(state):raise RuntimeError('failure')
        control.apply_override=fail
        with self.assertRaises(RuntimeError):control.call({'op':'global','paused':True})
        self.assertEqual(control.read(),before)
        with self.assertRaises(RuntimeError): control.call({'op':'delete','id':new['id'],'confirm_name':'Друг'})
        self.assertEqual(control.read(),before)
        control.apply_override=lambda state:None
        with self.assertRaises(ValueError): control.call({'op':'delete','id':new['id'],'confirm_name':'wrong'})
        control.call({'op':'delete','id':new['id'],'confirm_name':'Друг'})
        self.assertEqual([u['id'] for u in control.read()['users']],['default'])
        with self.assertRaises(ValueError): control.call({'op':'key','id':new['id']})
        control.call({'op':'delete','id':'default','confirm_name':'RELAY'})
        self.assertEqual(control.read()['users'],[])
    def test_monitor_does_not_sanction(self):
        self.setup_owner()
        users={'users':[{'id':'default','name':'RELAY','group':'Личное','enabled':True,'suffix':'aaaa'}],'paused':False,'events':[]}
        calls=[]
        panel.helper=lambda payload:(calls.append(payload) or users)
        now=int(time.time());hour=panel.dt.datetime.now(panel.dt.timezone.utc).strftime('%Y-%m-%dT%H')
        rows={}
        for ip in ['192.0.2.1','198.51.100.2','203.0.113.3']:
            rows[ip]={'profile':'default','ip':ip,'first':now,'connected':now,'last':now,'connections':1,'up':1024**3,'down':0,'live':1,'days':{},'hours':{hour:{'up':1024**3,'down':0}}}
        (root/'usage.json').write_text(json.dumps({'started':now,'updated':now,'rows':rows}))
        panel.monitor_once()
        with panel.db() as conn:conn.execute("UPDATE monitor SET since=? WHERE kind='networks'",(now-301,))
        panel.monitor_once();panel.monitor_once()
        result=panel.state_data()
        self.assertEqual(len(result['alerts']),2)
        self.assertEqual(len(result['users'][0]['groups']),3)
        self.assertTrue(result['users'][0]['enabled'])
        self.assertTrue(all(c=={'op':'status'} for c in calls))
        self.assertNotIn('secret',json.dumps(result))
        self.assertEqual(self.client.get('/control/api/state',base_url='https://proxy.example.com').status_code,200)

    def test_svalka_page_needs_owner_csrf_and_validates_input(self):
        from unittest.mock import patch
        import svalka_routes
        url='https://proxy.example.com';api='/control/api/svalka/'
        self.assertEqual(self.client.get(api+'state',base_url=url).status_code,401)
        self.setup_owner()
        credentials=root/'svalka.json'
        with patch.object(svalka_routes,'CREDENTIALS',root/'missing-svalka.json'):
            self.assertEqual(self.client.get(api+'state',base_url=url).status_code,404)
            self.assertNotIn('/control/svalka',self.client.get('/control/amnezia',base_url=url).text)
        page=self.client.get('/control/amnezia',base_url=url)
        token=re.search(r'name="csrf" content="([^"]+)"',page.text).group(1)
        headers={'Origin':url,'X-CSRF-Token':token}
        state={'domain':'sync.example.com','signup':False,'users':[]}
        credentials.write_text(json.dumps({'email':'panel@svalka.internal','password':'x','domain':'sync.example.com'}))
        with patch.object(svalka_routes,'CREDENTIALS',credentials),patch.object(svalka_routes,'login',return_value='t'),\
             patch.object(svalka_routes,'state',return_value=state),patch.object(svalka_routes,'call',return_value={}) as call:
            self.assertIn('href="/control/svalka"',self.client.get('/control/svalka',base_url=url).text)
            self.assertEqual(self.client.post(api+'action',base_url=url,json={'op':'signup','open':True}).status_code,403)
            call.assert_not_called()
            for payload in ({'op':'create','email':'nope','password':'long-enough'},{'op':'create','email':'a@example.com','password':'short'},
                            {'op':'delete','id':'../users'},{'op':'drop'}):
                with self.subTest(payload=payload):
                    self.assertEqual(self.client.post(api+'action',base_url=url,json=payload,headers=headers).status_code,400)
            call.assert_not_called()
            result=self.client.post(api+'action',base_url=url,json={'op':'create','email':' A@Example.com ','password':'long-enough'},headers=headers)
            self.assertEqual(result.status_code,200);self.assertEqual(result.json,state)
            self.assertEqual(call.call_args.args[:3],('POST','/api/collections/users/records',
                {'email':'a@example.com','password':'long-enough','passwordConfirm':'long-enough','verified':True}))

    def test_buferturn_installer_mode_probe_is_direct_only(self):
        from unittest.mock import patch
        route='/control/buferturn'
        url='https://proxy.example.com'
        header='X-Relay-Bufer-Config'
        with patch.dict(os.environ,{},clear=False):
            os.environ.pop('RELAY_BUFER_ADDRESS',None)
            os.environ.pop('RELAY_BUFER_SOCKET',None)
            direct=self.client.get(route,base_url=url)
            self.assertEqual(direct.headers.get(header),'file-v1')
            self.assertEqual(direct.headers['Location'],'/control/')
            with patch.dict(os.environ,{'RELAY_BUFER_ADDRESS':'https://manual.example.com'}):
                direct=self.client.get(route,base_url=url)
                self.assertEqual(direct.headers.get(header),'manual')
                self.assertEqual(direct.headers['Location'],'/control/')
                self.assertNotIn('manual.example.com',direct.text)
                forwarded=self.client.get(route,base_url=url,headers={'X-Forwarded-For':'127.0.0.1'})
                self.assertNotIn(header,forwarded.headers)
                self.assertEqual(forwarded.headers['Location'],'/control/?next=/control/buferturn')
                other_prefix=self.client.get(route,base_url=url,headers={'X-Forwarded-Proto':'https'})
                self.assertNotIn(header,other_prefix.headers)
                remote=self.client.get(route,base_url=url,environ_overrides={'REMOTE_ADDR':'192.0.2.30'})
                self.assertNotIn(header,remote.headers)
                self.assertEqual(remote.headers['Location'],'/control/?next=/control/buferturn')

    def test_buferturn_owner_routes_and_digest_only_contract(self):
        from unittest.mock import patch
        from contextlib import contextmanager
        import buferturn_routes as buferturn
        url='https://proxy.example.com'
        api='/control/api/buferturn/'
        feed='0'*12+'4000'+'8'+'0'*15
        space='a'*64
        invite='b'*64
        expires=1800000000000
        socket_path='/run/buferturn-admin/control.sock'
        env={'RELAY_BUFER_ADDRESS':url+'/buferturn', 'RELAY_BUFER_SOCKET':socket_path}
        label='Личное <не HTML>'
        grant={'id':feed,'space':space,'invite':invite}
        new_feed={'name':label,'space':space}
        with patch.dict(os.environ,env),patch.object(buferturn,'call') as call:
            self.assertEqual(self.client.get('/control/buferturn',base_url=url).status_code,302)
            self.assertEqual(self.client.get(api+'state',base_url=url).status_code,401)
            self.assertEqual(self.client.post(api+'invitations',base_url=url,json=grant).status_code,403)
            call.assert_not_called()
            self.setup_owner()
            page=self.client.get('/control/buferturn',base_url=url)
            self.assertIn('href="/control/buferturn" aria-current="page"',page.text)
            self.assertIn('id="bt-issue-button"',page.text)
            self.assertIn('id="bt-paste-key"',page.text)
            self.assertNotIn('type="password"',page.text)
            self.assertNotIn('id="bt-previous"',page.text)
            self.assertRegex(page.text,r'(?s)<form id="bt-issue"[^>]*>(?:(?!</form>).)*</form>\s*<div id="bt-issue-here">.*?<textarea id="bt-manual-entry"')
            self.assertEqual(page.headers['Cache-Control'],'no-store')
            self.assertIn("script-src 'self'",page.headers['Content-Security-Policy'])
            token=re.search(r'name="csrf" content="([^"]+)"',page.text).group(1)
            auth={'Origin':url,'X-CSRF-Token':token}
            with patch.dict(os.environ,{'RELAY_BUFER_ADDRESS':''}):
                self.assertEqual(self.client.get(api+'state',base_url=url).status_code,404)
                self.assertNotIn('href="/control/buferturn"',self.client.get('/control/telegram',base_url=url).text)
            self.assertEqual(self.client.post(api+'invitations',base_url=url,json=grant,
                headers=dict(auth,Origin='https://foreign.example')).status_code,403)
            self.assertEqual(self.client.post(api+'invitations',base_url=url,json=grant,
                headers={'Origin':url}).status_code,403)
            @contextmanager
            def migrating():
                raise ValueError('Перенос выполняется.')
                yield
            with patch.object(panel,'mutation',migrating):
                self.assertEqual(self.client.post(api+'invitations',base_url=url,json=grant,headers=auth).status_code,409)
            self.assertEqual(self.client.post(api+'invitations?unexpected=1',base_url=url,json=grant,headers=auth).status_code,400)
            for path,data in [('feeds',{'name':'abc ct2.redacted','space':space}),
                              ('feeds',{'name':'abc\n','space':space}),
                              ('feeds',{'name':'abc\u202e','space':space}),
                              ('feeds',{'name':'x'*65,'space':space}),
                              ('feeds',dict(new_feed,space='HTTPS://proxy.example')),
                              ('invitations',dict(grant,code='ct2.redacted')),
                              ('invitations',dict(grant,invite='ct2.redacted')),
                              ('invitations',dict(grant,invite=invite.upper())),
                              ('invitations',dict(grant,invite=space)),
                              ('invitations',dict(grant,id='broken')),
                              ('invitations',[])]:
                with self.subTest(path=path,data=data):
                    result=self.client.post(api+path,base_url=url,json=data,headers=auth)
                    self.assertEqual(result.status_code,400)
                    self.assertNotIn('ct2.redacted',result.text)
            call.assert_not_called()
            call.return_value={'feeds':[{'id':feed,'name':label,'space':space,'anything':'omit'}]}
            state=self.client.get(api+'state',base_url=url)
            self.assertEqual(state.json,{'address':url+'/buferturn','feeds':[{'id':feed,'name':label}]})
            self.assertEqual(state.headers['Cache-Control'],'no-store')
            call.assert_called_with(socket_path,{'op':'list'})
            call.return_value={'id':feed,'name':label,'space':space}
            result=self.client.post(api+'feeds',base_url=url,json=new_feed,headers=auth)
            self.assertEqual(result.status_code,201)
            self.assertEqual(result.json,{'id':feed,'name':label})
            call.assert_called_with(socket_path,{'op':'create',**new_feed})
            call.return_value={'expiresAt':expires}
            result=self.client.post(api+'invitations',base_url=url,json=grant,headers=auth)
            self.assertEqual(result.status_code,201)
            self.assertEqual(result.json,{'expiresAt':expires})
            call.assert_called_with(socket_path,{'op':'issue',**grant})
            for code,status in [('invalid_request',400),('not_found',404),('conflict',409),('limit_reached',409),('unavailable',503)]:
                call.side_effect=buferturn.Refusal(code)
                result=self.client.post(api+'invitations',base_url=url,json=grant,headers=auth)
                self.assertEqual(result.status_code,status)
                self.assertEqual(result.json['error'],code)
            call.side_effect=None
            call.return_value={'expiresAt':'ct2.fake'}
            result=self.client.post(api+'invitations',base_url=url,json=grant,headers=auth)
            self.assertEqual(result.status_code,503)
            self.assertNotIn('ct2.fake',result.text)

    def test_header_bootstrap_never_breaks_panel_on_invalid_metrics(self):
        import app
        from flask import render_template
        from unittest.mock import patch
        malformed={'cascade':{'enabled':True},'rtt':float('nan'),
                   'entry':{'cpu':'stale','ram':[1],'disk':[1,0],'net':['secret-like text',1]},
                   'exit':{'cpu':float('inf'),'ram':{'bad':1},'disk':[3,2],'net':[-1,0]}}
        cases=[(malformed,None),(['invalid'],None),(None,ValueError('broken sample'))]
        with app.app.test_request_context('/control/',headers={'Cookie':'pt-monitor-role=exit'}):
            for value,error in cases:
                with self.subTest(value=value),patch.object(app.monitoring,'snapshot',return_value=value,side_effect=error):
                    safe=app.monitor_header()
                    self.assertNotIn('entry',safe)
                    self.assertNotIn('exit',safe)
                    header=render_template('header.html',csrf='fixture')
                    self.assertIn('rm-cluster',header)
                    self.assertNotIn('secret-like text',header)

    def test_only_build_named_assets_are_immutable(self):
        import app
        url='https://proxy.example.com'
        for name,code,cached in [(app.UI_BUILD+'/terminal.js',200,True),
                (app.UI_BUILD+'/jetbrains-mono-medium.ttf',200,True),
                ('wrong/terminal.js',404,False),(app.UI_BUILD+'/no-such.js',404,False),
                ('terminal.js',200,False),(app.UI_BUILD+'/device-icons/RJ-45.ico',200,True),
                ('wrong/device-icons/RJ-45.ico',404,False),
                (app.UI_BUILD+'/device-icons/img-'+'a'*64+'.ico',404,False)]:
            with self.client.get('/control/static/'+name,base_url=url) as response:
                self.assertEqual(response.status_code,code)
                self.assertEqual(response.headers['Cache-Control'],
                    'private, max-age=31536000, immutable' if cached else 'no-store')

    def test_stock_api_compatibility_remains_owner_only_no_store(self):
        for name in ('RJ-45','img-'+'a'*64):
            r=self.client.get('/control/api/device-icons/'+name,base_url='https://proxy.example.com')
            self.assertEqual(r.status_code,401)
            self.assertEqual(r.headers['Cache-Control'],'no-store')

    def test_every_asset_a_template_links_is_served(self):
        # A page whose script or stylesheet is missing from the allowlist silently breaks (СВАЛКА page, 2026-11).
        names=set()
        for template in (BASE/'templates').glob('*.html'):
            names|=set(re.findall(r'/control/static/(?:\{\{ui_build\}\}/)?([A-Za-z0-9_.-]+?)(?:\?[^"]*)?"',template.read_text(encoding='utf-8')))
        self.assertIn('svalka.js',names)
        for name in sorted(names):
            with self.subTest(asset=name):
                with self.client.get('/control/static/'+name,base_url='https://proxy.example.com') as response:
                    self.assertEqual(response.status_code,200)

if __name__=='__main__':unittest.main()
