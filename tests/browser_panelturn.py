"""Production Flask UI over loopback HTTPS; no live helpers or network routes."""
import datetime as dt
import hashlib
import json
import logging
import re
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import ExitStack
import panelturn_fixture as fixture
from panelturn_flows import profiles, workflows
from panelturn_controls import controls
from panelturn_management_races import management_races
from panelturn_icon_geometry import icon_geometry
from panelturn_profile_order import profile_order
from panelturn_layout import protocol_header_geometry, migration_geometry
from panelturn_cascade_led import cascade_led

from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'panel'))


def run(tmp, stack):
    fixture.configure(tmp)
    (tmp/'auth.json').write_text(json.dumps(dict(host='localhost',session_key=os.urandom(24).hex(),
        setup_hash=hashlib.sha256(b'local-setup').hexdigest(),setup_expires=time.time()+3600)))
    import backup_notify
    from unittest.mock import patch
    # icon routes capture this callback at module import time.
    stack.enter_context(patch.object(backup_notify,'changed',lambda *a:None))
    import app
    st=fixture.install(tmp,stack)
    cert,key=tmp/'cert.pem',tmp/'key.pem'
    openssl=shutil.which('openssl') or 'C:/Program Files/Git/usr/bin/openssl.exe'
    subprocess.run([openssl,'req','-x509','-newkey','rsa:2048','-nodes','-days','1',
                   '-subj','/CN=localhost','-out',str(cert),'-keyout',str(key)],check=True,stderr=subprocess.PIPE)
    logging.getLogger('werkzeug').setLevel(logging.ERROR)
    srv=make_server('127.0.0.1',0,app.app,threaded=True,ssl_context=(str(cert),str(key)))
    app.HOST='127.0.0.1:'+str(srv.server_port)
    base='https://'+app.HOST+'/control/'
    threading.Thread(target=srv.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            channel=os.getenv('PANELTURN_BROWSER','chrome')
            browser=pw.chromium.launch(channel=channel or None,headless=True)
            external=[]
            ctx=browser.new_context(ignore_https_errors=True)
            errors=[]
            bad_http=[]
            def page(context):
                def local(route):
                    url=route.request.url
                    if not url.startswith('https://'+app.HOST+'/'):
                        external.append(url.split('?')[0]); return route.abort()
                    return route.continue_()
                context.route(re.compile(r'^https?://'),local)
                pg=context.new_page()
                pg.set_default_timeout(4500)
                def record(r):
                    if r.status>=400:
                        key=(r.request.method,r.url.split('/control/')[-1].split('?')[0],r.status)
                        bad_http.append(key)
                pg.on('response',record)
                pg.on('pageerror',lambda e: errors.append(str(e)))
                pg.on('console',lambda msg:errors.append(msg.text) if 'Content Security Policy' in msg.text else None)
                return pg
            pg=page(ctx)
            pg.goto(base)
            pg.fill('[name=code]','local-setup')
            pg.fill('[name=password]','temporary-browser-only')
            pg.click('main form button')
            pg.fill('[name=otp]',app.otp(app.owner()['totp'],int(time.time())//30))
            pg.click('main form button')
            recovery=pg.locator('pre.fc-key').inner_text().split()
            assert len(recovery)==10
            pg.goto(base)
            expect(pg).to_have_url(base+'amnezia')
            expect(pg.locator('.fc-protocol[aria-current]')).to_have_attribute('href','/control/amnezia')
            pg.goto(base+'telegram')
            expect(pg.locator('.fc-heading h2').first).to_have_text('Telegram Web Proxy')
            expect(pg.locator('#users .fc-user')).to_have_count(1)
            profile_order(pg,base)
            pg.goto(base+'telegram')
            controls(pg,base)
            icon_geometry(pg,base)
            protocol_header_geometry(pg,base,st)
            migration_geometry(pg,base,st)
            profiles(pg,base)
            for zone in ('Asia/Omsk','America/Los_Angeles'):
                c=browser.new_context(ignore_https_errors=True,timezone_id=zone,storage_state=ctx.storage_state())
                a=page(c)
                a.clock.set_fixed_time(dt.datetime(2026,12,30,20,30,tzinfo=dt.timezone.utc))
                for path,trigger,frm,day,earlier,later in (
                    ('amnezia','[data-op=limits]','#limits','2026-12-31','2026-12-30','2027-01-01'),
                    ('hysteria','[data-limits]','#limitsform','2026-12-30','2026-12-29','2026-12-31')):
                    a.goto(base+path)
                    expect(a.locator('#users .fc-user')).to_have_count(1)
                    for date in (day,later,''):
                        a.click(trigger)
                        field=a.locator(frm+' [name=expires]')
                        assert field.get_attribute('min')==day,(path,zone,field.get_attribute('min'))
                        field.fill(earlier)
                        assert field.evaluate('el=>el.validity.rangeUnderflow')
                        field.fill(date)
                        a.locator(frm+' [name=enforce]').set_checked(date==day)
                        a.click(frm+' button')
                        expect(a.locator('#dialog')).not_to_be_visible()
                        expect(a.locator('#detail')).to_contain_text('.'.join(reversed(date.split('-'))) if date else 'Без срока')
                        a.reload()
                        exp_filter=a.get_by_label('Статус клиента')
                        exp_filter.select_option('soon')
                        expect(a.locator('#users button[data-user]:visible')).to_have_count(1 if date else 0)
                        exp_filter.select_option('all')
                        a.click(trigger)
                        expect(field).to_have_value(date)
                        a.keyboard.press('Escape')
                c.close()
            print('PASS: twelve expiry round-trips (2 protocols x 2 timezones x today/tomorrow/none)',flush=True)
            pg.goto(base+'amnezia')
            # Real catalogue load and periodic protocol poll replace the original
            # assignment node. The Escape return must find the same live profile.
            assignment=pg.locator('#detail .pt-assign')
            assignment.click()
            expect(pg.locator('#pt-search')).to_be_enabled()
            expect(pg.locator('#pt-error')).to_be_empty()
            expect(pg.locator('#pt-grid .pt-tile').first).to_be_visible()
            old=assignment.element_handle()
            identity=assignment.get_attribute('data-pt-profile')
            assert identity
            pg.wait_for_function('element=>!element.isConnected',arg=old,timeout=12000)
            pg.keyboard.press('Escape')
            expect(pg.locator('#pt-pack')).to_be_hidden()
            expect(assignment).to_have_attribute('data-pt-profile',identity)
            expect(assignment).to_be_focused()
            # Focus restored by the keyboard must survive the next live poll.
            current=assignment.element_handle()
            pg.wait_for_function('element=>!element.isConnected',arg=current,timeout=12000)
            expect(assignment).to_be_focused()
            pg.locator('.pt-theme').focus()
            current=assignment.element_handle()
            pg.wait_for_function('element=>!element.isConnected',arg=current,timeout=12000)
            expect(pg.locator('.pt-theme')).to_be_focused()
            pg.click('.pt-menu')
            pg.locator('#pt-library').press('Enter')
            expect(pg.locator('#pt-search')).to_be_enabled()
            expect(pg.locator('#pt-error')).to_be_empty()
            pg.keyboard.press('Escape')
            expect(pg.locator('#pt-pack')).to_be_hidden()
            expect(pg.locator('.pt-menu')).to_be_focused()
            # The same assignment remains focusable inside the mobile detail drawer.
            pg.set_viewport_size(dict(width=390,height=950))
            pg.locator('#users button[data-user]').first.click()
            expect(pg.locator('.pt-detail-view')).to_be_visible()
            assignment.click()
            expect(pg.locator('#pt-search')).to_be_enabled()
            expect(pg.locator('#pt-error')).to_be_empty()
            pg.keyboard.press('Escape')
            expect(pg.locator('#pt-pack')).to_be_hidden()
            expect(assignment).to_be_focused()
            pg.keyboard.press('Escape')
            expect(pg.locator('.pt-detail-view')).to_be_hidden()
            expect(pg.locator('#users button[data-user]').first).to_be_focused()
            pg.set_viewport_size(dict(width=1360,height=950))
            print('PASS: icon catalogue keyboard focus across async refresh, polling and mobile drawer',flush=True)
            pg.click('.pt-assign')
            pg.click('#pt-grid button.pt-tile >> nth=1')
            pg.fill('#pt-device','Телефон')
            pg.click('#pt-save')
            expect(pg.locator('#users .pt-model')).to_have_text('Телефон')
            pg.reload()
            expect(pg.locator('#users .pt-model')).to_have_text('Телефон')
            # Two real tabs open the same revision. Server must reject the stale writer.
            other=page(browser.new_context(ignore_https_errors=True,storage_state=ctx.storage_state()))
            other.goto(base+'amnezia');other.click('.pt-assign')
            pg.click('.pt-assign')
            expect(other.locator('#pt-device')).to_have_value('Телефон')
            pg.fill('#pt-device','Tablet New');pg.click('#pt-save')
            expect(pg.locator('#pt-pack')).to_be_hidden()
            other.fill('#pt-device','Old Tab');other.click('#pt-save')
            expect(other.locator('#pt-error')).not_to_be_empty()
            expect(other.locator('#pt-device')).to_have_value('Tablet New')
            expect(other.locator('#pt-pack')).to_be_visible()
            other.context.close()
            pg.reload();expect(pg.locator('#users .pt-model')).to_have_text('Tablet New')
            for width in (1360,390,320):
                pg.set_viewport_size(dict(width=width,height=950))
                for path in ('amnezia','telegram','hysteria','qwdtt','backups','cascade','updates','migration','svalka','buferturn'):
                    pg.goto(base+path)
                    pg.evaluate('document.fonts.ready')
                    expect(pg.locator('.pt-menu')).to_be_visible()
                    if path=='amnezia':
                        expect(pg.locator('#users .pt-model')).to_have_text('Tablet New')
                        if os.getenv('PT_SHOTS'):
                            pg.screenshot(path=str(Path(os.environ['PT_SHOTS'])/f'panel-{width}.png'))
                    assert pg.evaluate('document.documentElement.scrollWidth<=innerWidth'),(path,width)
                    if path in ('amnezia','qwdtt'):
                        if width<=800:
                            pg.locator('#users button[data-user]').first.click()
                            expect(pg.locator('.pt-detail-view')).to_be_visible()
                        # A long route value must not shrink labels to one letter
                        # per line while still passing document overflow checks.
                        labels=pg.locator('#detail dl dt').evaluate_all("""nodes=>nodes.map(el=>{
                           const range=document.createRange();range.selectNodeContents(el);
                           return [el.getBoundingClientRect().width,range.getClientRects().length];
                        })""")
                        assert labels and min(w for w,n in labels)>=75 and max(n for w,n in labels)<=4,(path,width,labels)
                        if width<=800:
                            pg.keyboard.press('Escape')
                            expect(pg.locator('.pt-detail-view')).to_be_hidden()
                    pg.click('.pt-menu')
                    expect(pg.locator('#pt-menu')).to_be_visible()
                    links=pg.locator('#pt-menu .fc-management-links a')
                    assert list(zip(links.all_text_contents(),links.evaluate_all("a=>a.map(e=>e.getAttribute('href'))"))) == [(title,'/control/'+slug) for title,slug in [('Каскад','cascade'),('Резервные копии','backups'),('Обновления','updates'),('Перенос сервера','migration'),('СВАЛКА','svalka'),('BuferTURN','buferturn')]]
                    pg.keyboard.press('Escape')
                    expect(pg.locator('.pt-menu')).to_be_focused()
                    pg.click('#rm-open')
                    pg.click('#pt-tabs button:last-child')
                    pg.keyboard.press('Escape')
                    theme=pg.locator('html').get_attribute('data-theme')
                    pg.click('.pt-theme')
                    expect(pg.locator('html')).to_have_attribute('data-theme','light' if theme=='dark' else 'dark')
            print('PASS: ten real pages x 3 widths, menu label/link/focus, monitor modal, theme switch',flush=True)
            pg.set_viewport_size(dict(width=1360,height=950))
            for mode,label in [('stale','Нет свежих данных мониторинга'),('unknown','Состояние каскада неизвестно'),('noexit','Нет свежих данных с выхода'),('down','Туннель недоступен'),('disabled',''),('ok','')]:
                st.sample(mode)
                pg.goto(base)
                if label: expect(pg.locator('#pt-alert')).to_contain_text(label)
                else:
                    expect(pg.locator('#rm-open')).to_have_attribute('aria-label',re.compile('Мониторинг'))
                    expect(pg.locator('#pt-alert')).to_be_hidden()
                assert pg.locator('html').evaluate("e=>e.classList.contains('pt-outage')")==(mode=='down')
                if mode=='ok':
                    pg.click('#rm-open')
                    pg.locator('#rm-modal .rm-picker button').last.click()
                    expect(pg.locator('#rm-modal .rm-picker strong')).to_contain_text('Fixture exit')
                    expect(pg.locator('#rm-body')).to_contain_text('34%')
                    pg.keyboard.press('Escape')
            print('PASS: stale/no-exit/down/disabled/unknown/healthy sample, two-tab icon conflict',flush=True)
            management_races(browser,base,ctx.storage_state())
            cascade_led(pg,base,st)
            workflows(pg,base,st)
            # A signed-out deep link returns to the same explicit protocol
            # after owner login; expired sessions preserve the current route.
            ctx.clear_cookies()
            pg.goto(base+'telegram')
            expect(pg.locator('[name=next]')).to_have_value('/control/telegram')
            pg.fill('[name=password]','temporary-browser-only')
            pg.fill('[name=otp]',recovery[0])
            pg.click('main form button')
            expect(pg).to_have_url(base+'telegram')
            expect(pg.locator('.fc-heading h2').first).to_have_text('Telegram Web Proxy')
            ctx.clear_cookies()
            pg.evaluate("()=>{void Promise.allSettled(['/control/api/monitor','/control/api/state','/control/api/updates','/control/api/device-icons'].map(url=>fetch(url)))}")
            expect(pg.locator('[name=password]')).to_be_visible()
            expect(pg.locator('[name=next]')).to_have_value('/control/telegram')
            print('PASS: default AmneziaWG, explicit Telegram route and secure signed-out deep link',flush=True)
            assert not errors,errors[:4]
            assert not external,external
            expected={('POST','api/device-icons',409),('POST','api/cascade/action',400),
                      ('POST','api/updates',503),('POST','api/backup/action',400),
                      ('POST','api/buferturn/invitations',503),('POST','api/svalka/action',503)}
            assert expected.issubset(set(bad_http)),bad_http
            assert not [k for k in bad_http if k not in expected and not (k[0]=='GET' and k[2]==401)],bad_http
            print('PASS: /control/ setup, TOTP, date round-trip, devices, ten pages, session expiry')
            browser.close()
    finally:
        srv.shutdown()
        srv.server_close()


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as work, ExitStack() as stack:
        run(Path(work), stack)
