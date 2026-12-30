"""Offline owner/API, merge and portability regressions. Temporary synthetic databases only."""
from contextlib import closing, ExitStack
from io import BytesIO
from pathlib import Path
import importlib.util
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, PngImagePlugin

PANEL = Path(__file__).resolve().parents[1] / 'panel'
sys.path.insert(0, str(PANEL))
import device_icons as icons
import backup_archive
import backup_notify
import migration_state

HOST = 'fixture.example'
ORIGIN = 'https://' + HOST
TOKEN = 'local-fixture'
HEADERS = {'Origin': ORIGIN, 'X-CSRF-Token': TOKEN}


def picture(fmt='PNG', color='red', size=(48, 48)):
    out = BytesIO()
    kwargs = {}
    if fmt == 'PNG':
        comment = PngImagePlugin.PngInfo()
        comment.add_text('Comment', 'fixture metadata')
        kwargs['pnginfo'] = comment
    Image.new('RGB', size, color).save(out, fmt, **kwargs)
    return out.getvalue()


class DeviceIconTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.store = self.root / 'owner'
        self.store.mkdir()
        (self.store / 'auth.json').write_text(json.dumps({'host': HOST, 'session_key': 'synthetic-only'}))
        stack.enter_context(patch.dict(os.environ, {'RELAY_TEST':'1', 'RELAY_DATA':str(self.store),
                  'RELAY_USAGE':str(self.root/'usage'), 'RELAY_BACKUP_TMP':str(self.root)}))
        stack.enter_context(patch.object(migration_state, 'ROOT', self.root/'migration'))
        self.changed = stack.enter_context(patch.object(backup_notify, 'changed'))
        name = '_owner_icon_fixture'
        spec = importlib.util.spec_from_file_location(name, PANEL/'app.py')
        self.mod = importlib.util.module_from_spec(spec)
        stack.enter_context(patch.dict(sys.modules, {name:self.mod}))
        spec.loader.exec_module(self.mod)
        self.client = self.mod.app.test_client()
        with closing(self.mod.db()) as con, con:
            con.execute('insert into owner(id,verified) values(1,1)')
        with self.client.session_transaction(base_url=ORIGIN) as sess:
            sess.update(owner=True,csrf=TOKEN)

    def get(self):
        return self.client.get(icons.BASE, base_url=ORIGIN).get_json()

    def post(self, payload):
        return self.client.post(icons.BASE,base_url=ORIGIN,json=payload,headers=HEADERS)

    def upload(self, data=None, mime='image/png', name='Test'):
        return self.client.post(icons.BASE+'/upload',base_url=ORIGIN,query_string={'name':name},
              headers=HEADERS,data=picture() if data is None else data, content_type=mime)

    def edit(self, key, patch_, revision=None):
        return self.post({'profile':key,'patch':patch_,'expected':revision})

    def custom(self):
        return [v for v in self.get()['icons'] if not v['stock']]

    def test_owner_session_origin_and_csrf(self):
        other = self.mod.app.test_client()
        self.assertEqual(other.get(icons.BASE,base_url=ORIGIN).status_code,401)
        self.assertEqual(other.get(icons.BASE+'/stock',base_url=ORIGIN).status_code,401)
        for headers in ({'Origin':ORIGIN},{'X-CSRF-Token':TOKEN}):
            self.assertEqual(self.client.post(icons.BASE+'/upload',base_url=ORIGIN,headers=headers,
                             data=picture(),content_type='image/png').status_code,403)
        with self.client.session_transaction(path=icons.BASE, base_url=ORIGIN) as sess:
            sess.pop('csrf', None)
        self.assertEqual(self.client.post(icons.BASE+'/upload',base_url=ORIGIN,headers=HEADERS,
                         data=picture(),content_type='image/png').status_code,403)
        self.assertFalse(self.custom())
        self.assertEqual(self.client.get(icons.BASE,base_url=ORIGIN).headers['Cache-Control'],'no-store')

    def test_formats_sniffing_and_normalization(self):
        for fmt, mime in [('PNG','image/png'),('JPEG','image/jpeg'),('WEBP','image/webp'),('ICO','image/x-icon')]:
            with self.subTest(fmt=fmt):
                data = picture(fmt)
                self.assertEqual(self.upload(data,'image/gif').status_code,400)
                result = self.upload(data,mime)
                self.assertIn(result.status_code,(200,201))
                img=self.client.get(icons.BASE+'/'+result.json['id'],base_url=ORIGIN)
                self.assertEqual(img.mimetype,'image/png')
                self.assertEqual(img.headers['X-Content-Type-Options'],'nosniff')
                with Image.open(BytesIO(img.data)) as im:
                    self.assertEqual(im.format, 'PNG')
                    self.assertNotIn('Comment', im.info)
                    self.assertLessEqual(max(im.size),256)
        self.assertEqual(self.upload(picture(size=(2049,8))).status_code,400)
        self.assertEqual(self.upload(picture(size=(700,25))).status_code,201)

    def test_small_input_body_and_library_count_and_byte_caps(self):
        with patch.object(self.mod,'MAX_UPLOAD',50):
            self.assertEqual(self.upload(picture()).status_code,413)
        self.assertFalse(self.custom())
        with patch.object(icons,'MAX_COUNT',1):
            first=self.upload()
            self.assertEqual(first.status_code,201)
            repeat=self.upload()
            self.assertEqual((repeat.status_code,repeat.json['duplicate']),(200,True))
            self.assertEqual(self.upload(picture(color='blue')).status_code,413)
        with patch.object(icons,'MAX_STORAGE',len(icons.decode(picture(),'image/png'))):
            self.assertEqual(self.upload(picture(color='blue')).status_code,413)
        self.assertEqual(len(self.custom()),1)
        self.assertEqual(self.changed.call_count,1)

    def test_namespaced_profiles_and_optimistic_update(self):
        key='tg:default'
        img=self.upload().json['id']
        self.assertEqual(self.edit(key,{'device':'Laptop'}).status_code,200)
        first=self.get()['devices'][key]['revision']
        self.assertEqual(self.edit(key,{'icon':img},first).status_code,200)
        self.assertEqual(self.edit(key,{'device':'Phone'},first).status_code,409)
        self.assertEqual(self.post({'profile':key,'device':'Phone','icon':''}).status_code,400)
        self.assertEqual(self.edit('awg:default',{'device':'Phone'}).status_code,200)
        data=self.get()['devices']
        self.assertEqual((data[key]['device'],data[key]['icon']),('Laptop',img))
        self.assertEqual((data['awg:default']['device'],data['awg:default']['icon']),('Phone',''))
        self.assertEqual(self.edit(key,{'device':'Laptop'},data[key]['revision']).status_code,200)
        self.assertEqual(self.get()['devices'][key]['revision'],data[key]['revision'])

    def test_conditional_delete_binding_changes_and_reupload(self):
        key=self.upload().json['id']
        stale=self.custom()[0]
        self.assertEqual(self.edit('hy2:abc',{'icon':key,'device':'Phone'}).status_code,200)
        self.assertEqual(self.post({'remove':key,'expected':stale['remove_revision']}).status_code,409)
        fresh=self.custom()[0]
        self.assertEqual(fresh['uses'],1)
        self.assertEqual(self.post({'remove':key,'expected':fresh['remove_revision']}).status_code,200)
        device=self.get()['devices']['hy2:abc']
        self.assertEqual((device['device'],device['icon']),('Phone',''))
        self.assertEqual(self.upload().json['id'],key)
        self.assertNotEqual(self.custom()[0]['remove_revision'],stale['remove_revision'])
        self.assertEqual(self.post({'remove':key,'expected':stale['remove_revision']}).status_code,409)
        self.assertEqual(self.post({'remove':key}).status_code,400)
        self.assertEqual(len(self.custom()),1)

    def test_profile_cleanup_only_after_confirmed_delete_and_exact_protocol(self):
        image=self.upload().json['id']
        endpoints=[('tg','/control/api/action',self.mod),('hy2','/control/api/hy2/action',None),
                   ('awg','/control/api/awg/action',None),('qwdtt','/control/api/qwdtt/action',None)]
        import hy2_routes,awg_routes,qwdtt_routes
        helpers={'tg':self.mod,'hy2':hy2_routes,'awg':awg_routes,'qwdtt':qwdtt_routes}
        remaining={proto+':same' for proto,_,_ in endpoints}
        for key in remaining:
            self.assertEqual(self.edit(key,{'device':'Tablet','icon':image}).status_code,200)
        for proto,path,_ in endpoints:
            data={'op':'delete','id':'same','confirm_name':'Fixture'}
            def invoke(headers=HEADERS):
                return self.client.post(path,base_url=ORIGIN,json=data,headers=headers)
            for failure in (TimeoutError('offline'),ValueError('not confirmed')):
                with patch.object(helpers[proto],'helper',side_effect=failure):
                    self.assertGreaterEqual(invoke().status_code,400)
                self.assertEqual(set(self.get()['devices']),remaining)
            with patch.object(helpers[proto],'helper',return_value={'ok':True}) as helper:
                self.assertEqual(invoke({'Origin':ORIGIN}).status_code,403)
                helper.assert_not_called()
                self.assertEqual(set(self.get()['devices']),remaining)
                self.assertEqual(invoke().status_code,200)
                helper.assert_called_once_with(data)
            remaining.remove(proto+':same')
            self.assertEqual(set(self.get()['devices']),remaining)
            self.assertEqual(self.custom()[0]['uses'],len(remaining))
        self.assertEqual(self.custom()[0]['id'],image)
        self.assertEqual(self.client.get(icons.BASE+'/'+image,base_url=ORIGIN).status_code,200)

    def test_existing_catalogue_reopens_without_loss(self):
        img=self.upload().json['id']
        self.edit('qwdtt:abc',{'icon':img,'device':'Router'})
        rows=self.get()['devices']
        with closing(self.mod.db()) as c,c:
            # Represent the pre-upgrade three-/four-column schema; older code can still use it.
            c.execute('drop trigger pt_image_insert')
            c.execute('drop trigger pt_image_delete')
            c.execute('drop table pt_image_instances')
            self.assertEqual(len(c.execute('pragma table_info(pt_images)').fetchall()),3)
        from flask import Flask
        app=Flask('reopen');icons.register_icons(app,self.mod.db,self.changed)
        after=app.test_client().get(icons.BASE).json
        self.assertEqual(after['devices'],rows)
        custom=[i for i in after['icons'] if not i['stock']]
        self.assertEqual((custom[0]['id'],custom[0]['uses']),(img,1))
        self.assertTrue(custom[0]['remove_revision'])
        with closing(self.mod.db()) as c:
            self.assertEqual(c.execute('pragma integrity_check').fetchone()[0],'ok')

    def test_portable_archive_roundtrip(self):
        img=self.upload().json['id']
        self.edit('awg:123',{'icon':img,'device':'Tablet'})
        paths={k:self.root/k for k in ('owner','users','usage','hy2','hy2config','hy2cover','site')}
        paths['users'].write_text(json.dumps({'host':HOST,'users':[]}))
        path=self.root/'archive.tar.gz'
        with path.open('wb') as f: backup_archive.build_tar(f,paths)
        dest=self.root/'recovered'
        backup_archive.inspect_tar(path,dest)
        with closing(sqlite3.connect(dest/'owner'/'panel.sqlite3')) as c:
            self.assertEqual(c.execute('select device,icon from pt_devices').fetchone(),('Tablet',img))
            normalized=c.execute('select data from pt_images where id=?',(img,)).fetchone()[0]
            self.assertEqual(normalized,icons.decode(picture(),'image/png'))
            self.assertEqual(c.execute('select count(*) from pt_image_instances').fetchone()[0],1)

if __name__ == '__main__':
    unittest.main()

