"""Local-only reproducible horizontal-jank gate.
Run with actual candidate panel/tests tree; uses real fixture Flask and classic Chrome.
--simulate-gutter applies only a local browser style so the minimal fix can be compared.
"""
import argparse,hashlib,json,logging,os,shutil,subprocess,sys,tempfile,time
from pathlib import Path
from contextlib import ExitStack
from threading import Thread
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright,expect
from werkzeug.serving import make_server
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'panel'),str(ROOT/'tests')]
import panelturn_fixture as fixture
TRACE="""() => {
 const header=document.querySelector('.fc-header'), frames=[];window.__qaFrames=frames;window.__qaTrace=true;
 const start=performance.now();
 function frame(){
  const rail=document.querySelector('#fsociety-preview>.fc'),newButton=document.querySelector('#new');
  const users=document.querySelector('#users');
  const stateText={
    '/control/cascade':['#cascade-state','Каскад включён'],
    '/control/backups':['#backup-status','Успешных выгрузок'],
    '/control/migration':['#migration-state','Сервер работает'],
    '/control/updates':['#up-version','0.8.0'],
    '/control/svalka':['#svalka-status','Сервер работает'],
    '/control/buferturn':['#bt-status','Служба работает']
  }[location.pathname];
  const ready=stateText?document.querySelector(stateText[0])?.textContent.includes(stateText[1]):!!newButton&&!newButton.disabled&&!!users?.querySelector('button[data-user]');
  const round=e=>Math.round(e.getBoundingClientRect().x);
  frames.push({t:Math.round(performance.now()-start),path:location.pathname,iw:innerWidth,cw:document.documentElement.clientWidth,ih:innerHeight,
   sh:document.documentElement.scrollHeight,bw:Math.round(document.body.getBoundingClientRect().width),rail:round(rail),header:round(header),headerSame:header===document.querySelector('.fc-header'),
   n:users?.querySelectorAll('button[data-user]').length??0,ready:!!ready});
  if(window.__qaTrace)requestAnimationFrame(frame);
 }
 frame();
}"""
def main(simulate=False):
    with tempfile.TemporaryDirectory() as work,ExitStack() as stack:
        tmp=Path(work); fixture.configure(tmp)
        (tmp/'auth.json').write_text(json.dumps(dict(host='localhost',session_key=os.urandom(24).hex(),
            setup_hash=hashlib.sha256(b'local-setup').hexdigest(),setup_expires=time.time()+3600)))
        import app
        fixture.install(tmp,stack)
        from flask import request
        @app.app.before_request
        def latency():
            # Deliberately expose skeleton with realistic WAN delay; API content is always real fixture controller output.
            if request.path in ('/control/api/state','/control/api/hy2/state','/control/api/awg/state','/control/api/qwdtt/state',
                '/control/api/cascade/state','/control/api/backup/state','/control/api/migration/state','/control/api/updates',
                '/control/api/svalka/state','/control/api/buferturn/state'):
                time.sleep(.18)
        logging.getLogger('werkzeug').setLevel(logging.ERROR)
        cert,key=tmp/'c.pem',tmp/'k.pem'
        openssl=shutil.which('openssl') or 'C:/Program Files/Git/usr/bin/openssl.exe'
        subprocess.run([openssl,'req','-x509','-newkey','rsa:2048','-nodes','-days','1',
            '-subj','/CN=localhost','-out',str(cert),'-keyout',str(key)],check=True,stderr=subprocess.PIPE)
        srv=make_server('127.0.0.1',0,app.app,threaded=True,ssl_context=(str(cert),str(key)))
        app.HOST='127.0.0.1:'+str(srv.server_port);base='https://'+app.HOST+'/control/'
        Thread(target=srv.serve_forever,daemon=True).start();stack.callback(srv.server_close);stack.callback(srv.shutdown)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel=os.getenv('PANELTURN_BROWSER','chrome') or None,headless=True,
                ignore_default_args=['--hide-scrollbars'],args=['--disable-features=OverlayScrollbar,OverlayScrollbars'])
            ctx=browser.new_context(ignore_https_errors=True,viewport=dict(width=2752,height=1152),device_scale_factor=1.25)
            ext=[];errors=[];documents=[]
            def guard(r):
                u=urlparse(r.request.url)
                if (u.scheme,u.netloc)!=('https',app.HOST):
                    ext.append((u.scheme,u.netloc));return r.abort()
                return r.continue_()
            ctx.route('**/*',guard);pg=ctx.new_page();pg.set_default_timeout(10000)
            pg.on('pageerror',lambda e:errors.append(str(e)))
            pg.on('request',lambda r:documents.append(urlparse(r.url).path) if r.resource_type=='document' else None)
            pg.goto(base);pg.fill('[name=code]','local-setup');pg.fill('[name=password]','temporary-browser-only')
            pg.click('main form button');pg.fill('[name=otp]',app.otp(app.owner()['totp'],int(time.time())//30))
            pg.click('main form button');pg.goto(base);expect(pg).to_have_url(base+'amnezia')
            if simulate:pg.evaluate("()=>document.documentElement.style.scrollbarGutter='stable'")
            def ready():
                expect(pg.locator('#new')).to_be_enabled()
                expect(pg.locator('#users button[data-user]').first).to_be_visible()
            ready()
            management={
               'cascade':('#cascade-state','Каскад включён'),
               'backups':('#backup-status','Успешных выгрузок'),
               'migration':('#migration-state','Сервер работает'),
               'updates':('#up-version','0.8.0'),
               'svalka':('#svalka-status','Сервер работает'),
               'buferturn':('#bt-status','Служба работает')
            }
            def change(path,measure=False):
                target='/control/'+path;mark=len(documents)
                if path in management:pg.click('.pt-menu')
                if measure:pg.evaluate(TRACE)
                if path in management:
                    pg.locator('#pt-menu a[href="'+target+'"]').click()
                else:pg.locator('a.fc-protocol[href="'+target+'"]').evaluate('e=>e.click()')
                pg.wait_for_url(base+path)
                if path in management:
                    sel,text=management[path];expect(pg.locator(sel)).to_contain_text(text)
                else:
                    expect(pg.locator('.fc-protocol[aria-current]')).to_have_attribute('href',target)
                    ready()
                if not measure:return
                pg.wait_for_timeout(150)
                frames=pg.evaluate("()=>{window.__qaTrace=false;return window.__qaFrames}")
                assert mark==len(documents),('unexpected native navigation',target)
                assert all(x['headerSame'] for x in frames)
                widths=sorted({x['cw'] for x in frames});rail=sorted({x['rail'] for x in frames})
                header=sorted({x['header'] for x in frames});bars=sorted({x['iw']-x['cw'] for x in frames});body_widths=sorted({x['bw'] for x in frames})
                swing=dict(path=path,cw=widths,body_widths=body_widths,rail=rail,header=header,scrollbar=bars,
                    heights=[min(x['sh'] for x in frames),max(x['sh'] for x in frames)],
                    skeleton_frames=sum(x['path']==target and not x['ready'] for x in frames))
                print(swing,flush=True)
                return swing
            issues=[];classic_seen=False
            for w,h in ((2752,1152),(2202,921),(1440,950)):
                pg.set_viewport_size(dict(width=w,height=h))
                for path in ('telegram','hysteria','qwdtt','amnezia'):change(path)
                print('VIEWPORT',w,h,'classic gutter',pg.evaluate('()=>innerWidth-document.documentElement.clientWidth'),flush=True)
                for path in ('telegram','hysteria','qwdtt','amnezia'):
                    sample=change(path,True)
                    classic_seen=classic_seen or any(x>0 for x in sample['scrollbar'])
                    # scrollbar-gutter stabilizes effective layout, not necessarily documentElement.clientWidth.
                    if len(sample['body_widths'])!=1 or len(sample['rail'])!=1 or len(sample['header'])!=1:issues.append((w,path,sample))
            pg.set_viewport_size(dict(width=2752,height=1152))
            for path in (*management.keys(),'amnezia'):
                if pg.url==base+path:continue
                sample=change(path,True)
                if len(sample['body_widths'])!=1 or len(sample['rail'])!=1 or len(sample['header'])!=1 or sample['skeleton_frames']>0:
                    issues.append((2752,path,sample))
            browser.close()
            assert not ext and not errors,(ext,errors)
            assert classic_seen,'test invalid: no classic scrollbar observed'
            assert not issues,('horizontal-jank regression',issues)
            print('PASS classic scrollbar gutter stable across protocol and management transitions',flush=True)
if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('--simulate-gutter',action='store_true');main(a.parse_args().simulate_gutter)

