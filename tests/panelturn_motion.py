"""Interaction motion on real owner-authenticated Flask/loopback HTTPS only."""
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
from contextlib import ExitStack
from unittest.mock import patch
from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server
import panelturn_fixture as fixture

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'panel'))

INIT="""()=>{
  window.__motion=[];
  const old=Element.prototype.animate;
  Element.prototype.animate=function(frames, opts){
    if(opts?.id?.startsWith('pt-')){
      window.__motion.push({id:opts.id,row:this.dataset.user||this.querySelector('button[data-user]')?.dataset.user||null,
        synthetic:this.classList.contains('pt-motion-ghost'),
        hidden:this.getAttribute('aria-hidden'),inert:this.inert,
        text:this.classList.contains('pt-motion-ghost')?this.textContent:null,
        visible:getComputedStyle(this).visibility==='visible', at:performance.now()});
    }
    return old.call(this,frames,opts);
  };
}"""

def monitor_geometry(pg,base,st):
    st.sample('ok')
    sample=dict(cpu=1,ram=[1,100],disk=[9,100],net=[1,2])
    other=dict(cpu=100,ram=[100,100],disk=[100,100],net=[.001,10000])
    endpoint='**/api/monitor?protocol=awg'
    pg.route(endpoint,lambda r:r.fulfill(json=dict(entry=sample,exit=other,rtt=13,
        cascade=dict(enabled=True,name='Длинное имя выхода'),cascade_indicator=dict(state='healthy',text='OK'))))
    pg.goto(base+'amnezia')
    expect(pg.locator('.rm-dial b').first).to_have_text('1%')
    pg.evaluate('document.fonts.ready')
    for width in (320,375,411,580,661,800,1024,1121,1280,1440):
        pg.set_viewport_size(dict(width=width,height=820))
        assert pg.evaluate("""()=>{
          const positions=()=>Array.from(document.querySelectorAll(
            '.rm-top button,.rm-dial svg,.rm-dial b,.rm-net,.rm-net .rm-up,.rm-net .rm-down,#rm-open>span:last-child'
          ),e=>{const r=e.getBoundingClientRect();return [r.x,r.y,r.width,r.height]});
          const next=document.querySelector('.rm-top button:last-child');
          const before=positions();
          next.click();
          const text=document.querySelector('.rm-net').textContent;
          const after=positions();
          next.click();
          return text.includes('<0,01') && JSON.stringify(before)===JSON.stringify(after)
            && document.documentElement.scrollWidth<=innerWidth
        }"""),width
    pg.unroute(endpoint)
    pg.set_viewport_size(dict(width=1440,height=1152))
    print('PASS: stable node controls, gauges and network columns across ten widths',flush=True)

def exercise(pg,base,st):
    monitor_geometry(pg,base,st)
    pg.goto(base+'amnezia')
    pg.wait_for_selector('#users [data-user]')
    def count(id):return pg.evaluate('(id)=>window.__motion.filter(x=>x.id===id).length',id)
    def wait(id,n):pg.wait_for_function('([id,n])=>window.__motion.filter(x=>x.id===id).length>=n',arg=[id,n])
    def create(path,name):
        pg.click('#new')
        form=pg.locator('#dialog form').last
        form.locator('[name=name]').fill(name)
        if path=='qwdtt':
            form.locator('[name=hash]').fill('AbCdEfGh12345678')
            form.locator('[name=days]').fill('3')
        form.locator('button').last.click()
        row=pg.locator('#users button[data-user]').filter(has_text=name)
        expect(row).to_have_count(1)
        return row
    nav=pg.locator('a.fc-protocol[href="/control/telegram"]')
    pg.evaluate("()=>{window.__motion=[];window.__sameHeader=document.querySelector('.fc-header')}")
    nav.click()
    expect(pg).to_have_url(base+'telegram')
    wait('pt-protocol',1)
    wait('pt-cursor',1)
    wait('pt-metric',3)
    pg.click('[data-tab=events]')
    wait('pt-section',1)
    pg.click('[data-tab=keys]')
    wait('pt-section',2)
    assert pg.evaluate("window.__sameHeader===document.querySelector('.fc-header')")
    for path in ('telegram','hysteria','amnezia','qwdtt'):
        if path!='telegram':
            n=count('pt-protocol')
            pg.locator('a.fc-protocol[href="/control/'+path+'"]').click()
            expect(pg).to_have_url(base+path);wait('pt-protocol',n+1)
        n=count('pt-create');name='Motion test '+path
        row=create(path,name);wait('pt-create',n+1)
        uid=row.get_attribute('data-user')
        pg.wait_for_function("()=>!document.querySelector('.pt-motion-ghost')",timeout=3000)
        data=pg.evaluate("window.__motion.filter(x=>x.synthetic)")
        assert all(x['hidden']=='true' and x['inert'] and not x['text'] for x in data)
        wait('pt-land',n+1)
        assert pg.evaluate("window.__motion.filter(x=>x.id==='pt-land').at(-1).row")==uid
        if path=='amnezia':
            # The travelling marker follows a deliberate selection between
            # composite rows. A repeat click must leave the detail still.
            n=count('pt-selection')
            pg.locator('#users button[aria-pressed=false]').first.click()
            wait('pt-selection',n+1)
            row.click()
            wait('pt-selection',n+2)
            expect(row).to_have_attribute('aria-pressed','true')
            detail=count('pt-detail')
            row.click()
            pg.evaluate('()=>new Promise(requestAnimationFrame)')
            assert count('pt-detail')==detail and count('pt-selection')==n+2
            pg.click('.pt-sections button:last-child')
            wait('pt-section',3)
            pg.click('.pt-sections button:first-child')
            wait('pt-section',4)
        # Backend state flags can be SQLite integer 0/1 or JSON booleans.
        # Both disabled and enabled confirmations must pulse, never on a poll.
        row.click()
        pg.set_viewport_size(dict(width=1440,height=1650))
        for disable in (True,False):
            n=count('pt-toggle')
            btn={'telegram':'[data-toggle]','hysteria':'[data-toggle]',
                 'amnezia':'[data-op=toggle]',
                 'qwdtt':'[data-op='+('deactivate' if disable else 'activate')+']'}[path]
            pg.locator('#detail '+btn).click()
            if path in ('telegram','hysteria'):pg.locator('#confirm').click()
            wait('pt-toggle',n+1)
            label=row.locator('.fc-status').inner_text()
            assert ('Приостановлен' in label or 'Доступ отключён' in label)==disable,(path,label)
        pg.set_viewport_size(dict(width=1440,height=1152))
        # The real QR and copy confirmation remain usable, not screenshots.
        row.click()
        btn={'telegram':'[data-share]','hysteria':'[data-share]','amnezia':'[data-op=key]','qwdtt':'[data-op=key]'}[path]
        n=count('pt-qr');pg.locator('#detail '+btn).click()
        qr=pg.locator('#dialog img.fc-qr,#dialog #qr')
        expect(qr).to_be_visible();wait('pt-qr',n+1)
        assert qr.evaluate("e=>e.complete&&e.naturalWidth>0&&getComputedStyle(e).opacity==='1'")
        if path=='amnezia':
            pg.locator('#export-format').select_option('amnezia')
            copy=pg.locator('#copy-vpn')
        else:copy=pg.locator('#copy')
        n=count('pt-copy')
        copy.click();expect(copy).to_have_class(re.compile('pt-copy-ok'));wait('pt-copy',n+1)
        # Rejected copy removes the success check and emits no success effect.
        pg.evaluate("()=>{Object.defineProperty(navigator.clipboard,'writeText',{configurable:true,value:()=>Promise.reject(Error('fixture'))})}")
        copy.click();expect(copy).not_to_have_class(re.compile('pt-copy-ok'))
        assert count('pt-copy')==n+1
        pg.evaluate("()=>{delete navigator.clipboard.writeText}")
        pg.keyboard.press('Escape');expect(pg.locator('#dialog')).not_to_be_visible()
        # Deletion is confirmed by the restored controller state and row absence.
        n=count('pt-remove')
        if path=='qwdtt':
            pg.once('dialog',lambda dialog:dialog.accept(name))
            pg.locator('#detail [data-op=delete]').click()
        elif path=='amnezia':
            pg.once('dialog',lambda dialog:dialog.accept(name))
            pg.locator('#detail [data-op=delete]').click()
        else:
            pg.locator('#detail [data-delete]').click()
            pg.locator('#deleteform [name=confirm_name]').fill(name)
            pg.locator('#deleteform button').click()
        expect(row).to_have_count(0);wait('pt-remove',n+1)
        print('Motion',path,'confirmed create/QR/copy/delete',flush=True)
    # A rejected mutation, even when an owner has pressed Create, cannot fly.
    pg.locator('a.fc-protocol[href="/control/amnezia"]').click()
    expect(pg).to_have_url(base+'amnezia')
    before=count('pt-create');posts=[]
    def reject(route):
        if route.request.method=='POST':
            posts.append(1);route.fulfill(status=400,json={'error':'Fixture rejected'})
        else:route.continue_()
    pg.route('**/api/awg/action',reject)
    pg.click('#new')
    pg.locator('#create [name=name]').fill('Motion fail')
    pg.locator('#create button').click()
    expect(pg.locator('#message')).to_have_text('Fixture rejected')
    assert count('pt-create')==before and len(posts)==1
    expect(pg.locator('#users [data-user]').filter(has_text='Motion fail')).to_have_count(0)
    pg.unroute('**/api/awg/action')
    pg.keyboard.press('Escape')
    # Populate the real fixture until the newest row is beyond the viewport.
    import awg_routes
    for i in range(12):
        awg_routes.helper(dict(op='create',name=f'Long list {i}',group='Семья'))
    pg.set_viewport_size(dict(width=375,height=700))
    pg.reload()
    expect(pg.locator('#users button[data-user]')).to_have_count(13)
    pg.fill('.pt-filter input','Александр')
    pg.select_option('.pt-filter select','online')
    row=create('amnezia','Visible creation')
    wait('pt-create',1)
    expect(row).to_be_focused()
    expect(row).to_have_attribute('aria-pressed','true')
    expect(pg.locator('.pt-filter input')).to_have_value('')
    expect(pg.locator('.pt-filter select')).to_have_value('all')
    assert row.evaluate("""e=>{
        const r=e.closest('article').getBoundingClientRect();
        return scrollY>0 && r.top>=0 && r.bottom<=innerHeight
    }""")
    print('PASS: confirmed creation scrolls into view, clears conflicting filters and receives focus',flush=True)
    pg.set_viewport_size(dict(width=1440,height=1152))
    # A user-requested successful probe arms exactly one fresh green pulse.
    # An error and later automatic telemetry refreshes do not animate.
    st.sample('ok');pg.locator('.fc-navigation > .pt-cascade').click()
    expect(pg).to_have_url(base+'cascade')
    expect(pg.locator('.fc-navigation > .pt-cascade')).to_have_attribute('data-cascade-state','healthy')
    pulses=count('pt-cascade')
    pg.click('#cascade-test')
    expect(pg.locator('#cascade-message')).to_have_text('Проверка выхода прошла.')
    wait('pt-cascade',pulses+1)
    st.sample('ok')
    st.fail.add('cascade')
    pg.click('#cascade-test')
    expect(pg.locator('#cascade-error')).to_have_text('Fixture exit unavailable')
    st.fail.remove('cascade')
    pg.wait_for_timeout(5500)
    assert count('pt-cascade')==pulses+1
    print('PASS: confirmed user-requested cascade pulse once, failed probe and polling silent',flush=True)
    pg.locator('a.fc-protocol[href="/control/amnezia"]').click()
    expect(pg).to_have_url(base+'amnezia')
    # Inspect the actual animation mid-flight with narrow tabs and hidden icons.
    pg.set_viewport_size(dict(width=320,height=820))
    pg.evaluate('''()=>{
      document.documentElement.dataset.icons='none';
      document.documentElement.dataset.theme='light';
      const animate=Element.prototype.animate;
      Element.prototype.animate=function(frames,opts){
        const a=animate.call(this,frames,opts);
        if(opts?.id?.startsWith('pt-')){a.pause();a.currentTime=165}
        return a
      }
    }''')
    pg.locator('a.fc-protocol[href="/control/telegram"]').click()
    expect(pg).to_have_url(base+'telegram')
    pg.wait_for_selector('.pt-motion-track')
    assert pg.evaluate('''()=>{
      const cursor=document.querySelector('.fc-heading h2 .pt-motion-cursor');
      const h=cursor.parentElement.getBoundingClientRect(),c=cursor.getBoundingClientRect();
      return c.y>=h.y && c.bottom<=h.bottom && document.documentElement.scrollWidth<=innerWidth &&
       !document.querySelector('.pt-motion-emblem') && getComputedStyle(cursor).pointerEvents==='none'
    }''')
    pg.locator('a.fc-protocol[href="/control/amnezia"]').click()
    expect(pg).to_have_url(base+'amnezia')
    expect(pg.locator('.pt-motion-track')).to_have_count(1)
    # Reduced motion disables movement without suppressing actual actions.
    pg.emulate_media(reduced_motion='reduce')
    expect(pg.locator('.pt-motion-ghost,.pt-motion-cursor')).to_have_count(0)
    pg.set_viewport_size(dict(width=1440,height=1152))
    start=pg.evaluate('window.__motion.length')
    reduced=create('amnezia','Motion reduced')
    expect(reduced).to_be_focused()
    expect(reduced).to_be_in_viewport(ratio=1)
    pg.wait_for_timeout(420)
    pg.locator('a.fc-protocol[href="/control/telegram"]').click()
    expect(pg).to_have_url(base+'telegram')
    pg.wait_for_timeout(5500)
    assert pg.evaluate('window.__motion.length')==start
    assert pg.evaluate("!document.querySelector('.pt-motion-ghost,.pt-motion-emblem')")
    print('PASS: rejected create/no duplicate POST, OS reduced motion and polling',flush=True)

import re

def run():
    with tempfile.TemporaryDirectory() as work,ExitStack() as stack:
        tmp=Path(work);fixture.configure(tmp)
        (tmp/'auth.json').write_text(json.dumps(dict(host='localhost',session_key=os.urandom(24).hex(),
         setup_hash=hashlib.sha256(b'local-setup').hexdigest(),setup_expires=time.time()+3600)))
        import backup_notify
        stack.enter_context(patch.object(backup_notify,'changed',lambda *a:None))
        import app
        st=fixture.install(tmp,stack)
        cert,key=tmp/'c.pem',tmp/'k.pem'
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
                browser=pw.chromium.launch(channel=os.getenv('PANELTURN_BROWSER','chrome') or None,headless=True)
                ctx=browser.new_context(ignore_https_errors=True,viewport=dict(width=1440,height=1152),
                    permissions=['clipboard-read','clipboard-write'])
                ctx.add_init_script('('+INIT+')()')
                ctx.route(re.compile(r'^https?://'),lambda r:r.continue_() if r.request.url.startswith('https://'+app.HOST+'/') else r.abort())
                pg=ctx.new_page();pg.set_default_timeout(8000);errors=[]
                pg.on('pageerror',lambda e:errors.append(str(e)))
                pg.goto(base);pg.fill('[name=code]','local-setup');pg.fill('[name=password]','temporary-browser-only')
                pg.click('main form button');pg.fill('[name=otp]',app.otp(app.owner()['totp'],int(time.time())//30))
                pg.click('main form button')
                expect(pg.locator('pre.fc-key')).to_be_visible()
                exercise(pg,base,st)
                assert not errors,errors
                browser.close()
        finally:srv.shutdown();srv.server_close()

if __name__=='__main__':run()
