"""Production Flask UI over loopback HTTPS; no live helpers or network routes."""
import datetime as dt
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'panel'))


def run(tmp):
    os.environ.update(RELAY_TEST='1',RELAY_DATA=str(tmp),RELAY_USAGE=str(tmp/'usage'),
                      RELAY_MIGRATION_DATA=str(tmp/'migration'),RELAY_BUFER_ADDRESS='',
                      RELAY_BACKUP_SOCKET=str(tmp/'offline'))
    (tmp/'auth.json').write_text(json.dumps(dict(host='localhost',session_key=os.urandom(24).hex(),
        setup_hash=hashlib.sha256(b'local-setup').hexdigest(),setup_expires=time.time()+3600)))
    import app, awg_routes, awg_control
    cert,key=tmp/'cert.pem',tmp/'key.pem'
    openssl=shutil.which('openssl') or 'C:/Program Files/Git/usr/bin/openssl.exe'
    subprocess.run([openssl,'req','-x509','-newkey','rsa:2048','-nodes','-days','1',
                   '-subj','/CN=localhost','-out',str(cert),'-keyout',str(key)],check=True,stderr=subprocess.PIPE)
    logging.getLogger('werkzeug').setLevel(logging.ERROR)
    srv=make_server('127.0.0.1',0,app.app,threaded=True,ssl_context=(str(cert),str(key)))
    app.HOST='127.0.0.1:'+str(srv.server_port)
    base='https://'+app.HOST+'/control/'
    app.app.jinja_env.globals.update(qwdtt_installed=lambda:True,svalka_installed=lambda:True,buferturn_installed=lambda:True)
    def helper(req):
        if req['op']=='updates.status':
            return dict(current='0.8.0',job={},history=[],available=False,checked=int(time.time()))
        return dict(paused=False,users=[dict(id='default',name='Тест',enabled=True,group='Личное',suffix='DEMO')],events=[])
    app.helper=helper
    import base64
    with patch.object(awg_control,'key',lambda:base64.b64encode(os.urandom(32)).decode()),patch.object(awg_control,'public_key',lambda v:v):
        ctl=awg_control.Controller(tmp/'awg',{'awg_domain':'vpn.example.org','awg_port':51820},test=True)
        ctl.call(dict(op='create',name='Александр',group='Семья'))
    awg_routes.helper=ctl.call
    threading.Thread(target=srv.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='chrome',headless=True)
            ctx=browser.new_context(ignore_https_errors=True)
            errors=[]
            def page(context):
                pg=context.new_page()
                pg.set_default_timeout(4500)
                pg.on('pageerror',lambda e: errors.append(str(e)))
                pg.on('console',lambda msg:errors.append(msg.text) if 'Content Security Policy' in msg.text else None)
                return pg
            pg=page(ctx)
            pg.goto(base)
            pg.fill('[name=code]','local-setup')
            pg.fill('[name=password]','temporary-browser-only')
            pg.click('form button[type=submit]')
            pg.fill('[name=otp]',app.otp(app.owner()['totp'],int(time.time())//30))
            pg.click('form button[type=submit]')
            pg.goto(base)
            expect(pg.locator('#users .fc-user')).to_have_count(1)
            for zone in ('Asia/Omsk','America/Los_Angeles'):
                c=browser.new_context(ignore_https_errors=True,timezone_id=zone,storage_state=ctx.storage_state())
                a=page(c)
                a.clock.set_fixed_time(dt.datetime(2026,12,30,20,30,tzinfo=dt.timezone.utc))
                a.goto(base+'amnezia')
                expect(a.locator('#users .fc-user')).to_have_count(1)
                for date in ['2026-12-31','2027-01-01','']:
                    a.click('[data-op=limits]')
                    field=a.locator('#limits [name=expires]')
                    assert field.get_attribute('min')=='2026-12-31'
                    field.fill('2026-12-30')
                    assert field.evaluate('el=>el.validity.rangeUnderflow')
                    field.fill(date)
                    a.locator('#limits [name=enforce]').set_checked(date=='2026-12-31')
                    a.click('#limits button')
                    expect(a.locator('#dialog')).not_to_be_visible()
                    expect(a.locator('#detail')).to_contain_text('.'.join(reversed(date.split('-'))) if date else 'Без срока')
                    a.reload()
                    a.click('[data-op=limits]')
                    expect(field).to_have_value(date)
                    a.keyboard.press('Escape')
                c.close()
            pg.goto(base+'amnezia')
            pg.click('.pt-assign')
            pg.click('#pt-grid button.pt-tile >> nth=1')
            pg.fill('#pt-device','Телефон')
            pg.click('#pt-save')
            expect(pg.locator('#users .pt-model')).to_have_text('Телефон')
            pg.reload()
            expect(pg.locator('#users .pt-model')).to_have_text('Телефон')
            for width in (1360,390,320):
                pg.set_viewport_size(dict(width=width,height=950))
                for path in ('amnezia','','hysteria','qwdtt','backups','cascade','updates','migration','svalka','buferturn'):
                    pg.goto(base+path)
                    pg.evaluate('document.fonts.ready')
                    expect(pg.locator('.pt-menu')).to_be_visible()
                    if path=='amnezia':
                        expect(pg.locator('#users .pt-model')).to_have_text('Телефон')
                        if os.getenv('PT_SHOTS'):
                            pg.screenshot(path=str(Path(os.environ['PT_SHOTS'])/f'panel-{width}.png'))
                    assert pg.evaluate('document.documentElement.scrollWidth<=innerWidth'),(path,width)
                    pg.click('.pt-menu')
                    expect(pg.locator('#pt-menu')).to_be_visible()
                    pg.keyboard.press('Escape')
                    pg.click('#rm-open')
                    pg.click('#pt-tabs button:last-child')
                    pg.keyboard.press('Escape')
                    pg.click('.pt-theme')
            pg.goto(base)
            ctx.clear_cookies()
            pg.evaluate("()=>{fetch('/control/api/monitor').catch(()=>{})}")
            expect(pg.locator('[name=password]')).to_be_visible()
            assert not errors,errors[:4]
            print('PASS: /control/ setup, TOTP, date round-trip, devices, ten pages, session expiry')
            browser.close()
    finally:
        srv.shutdown()
        srv.server_close()


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as work:
        run(Path(work))
