"""Protocol navigation regression. Browser retains its normal HTTP cache.
Optional argument is the baseline checkout for relative, local-only measurement."""
import hashlib, json, logging, os, re, statistics, subprocess, sys, tempfile, time
from pathlib import Path
from contextlib import ExitStack
from threading import Thread
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright,expect
from werkzeug.serving import make_server

def visual_navigation(pg,base):
    # This is the wide screen at the reported Windows scale. Observe actual
    # painted frames, not only document/request counts.
    pg.set_viewport_size(dict(width=2752,height=1152))
    pg.wait_for_selector('#users [data-user]')
    traces=pg.evaluate('''async paths=>{
      const frame=()=>{
        const header=document.querySelector('.fc-header').getBoundingClientRect();
        return {page:location.pathname,x:header.x,w:document.documentElement.clientWidth,
          rows:document.querySelectorAll('#users [data-user]').length}
      };
      const traces=[];
      for(const path of paths){
        const frames=[frame()],start=performance.now();
        document.querySelector('a.fc-protocol[href="/control/'+path+'"]').click();
        await new Promise(resolve=>{function tick(){
          frames.push(frame());if(performance.now()-start<850)requestAnimationFrame(tick);else resolve()
        }requestAnimationFrame(tick)});
        traces.push({path,frames})
      }
      return traces
    }''',['hysteria','qwdtt','telegram','amnezia','hysteria','qwdtt','telegram','amnezia'])
    for trace in traces:
        frames=trace['frames']
        assert frames[-1]['page']=='/control/'+trace['path'],trace['path']
        assert all(f['rows']>0 for f in frames),('blank painted protocol',trace['path'])
        assert len({(f['x'],f['w']) for f in frames})==1,('horizontal jerk',trace['path'])
    print('PASS: 8 slow-state paints, no empty frame or scrollbar shift',flush=True)
    pg.set_viewport_size(dict(width=1440,height=900))


def visual_artwork(pg,base,app,requests,slow_artwork):
    # Synthetic distinct stock/private/default images. Do not warm the assigned
    # stock test art on the destination before recording its first paint.
    from PIL import Image
    from contextlib import closing
    import io
    pg.set_viewport_size(dict(width=2752,height=1152))
    if not pg.url.endswith('/hysteria'):
        pg.locator('a.fc-protocol[href="/control/hysteria"]').click()
    pg.wait_for_url(base+'hysteria')
    pg.wait_for_selector('#users [data-user]')
    uid=pg.locator('#users [data-user]').first.get_attribute('data-user')
    key='hy2:'+uid
    image=io.BytesIO();Image.new('RGBA',(72,72),(255,45,62,255)).save(image,format='PNG')
    data=image.getvalue();private='img-'+hashlib.sha256(data).hexdigest()
    stock='OnePlus_15_Sand_Storm'
    with closing(app.db()) as c,c:
        old=c.execute('SELECT profile,device,icon,revision FROM pt_devices WHERE profile=?',(key,)).fetchone()
        c.execute('INSERT INTO pt_images VALUES(?,?,?)',(private,'Fixture upload',data))

    def assign(icon):
        with closing(app.db()) as c,c:
            c.execute('INSERT OR REPLACE INTO pt_devices VALUES(?,?,?,?)',(key,'Fixture',icon,'rev-'+str(time.time())))

    def verify(expected,repeats):
        traces=pg.evaluate('''async sequence=>{
          const traces=[];
          for(const [path,id] of sequence){
            const seen=[],start=performance.now();
            document.querySelector('a.fc-protocol[href="/control/'+path+'"]').click();
            await new Promise(resolve=>{function tick(){
              if(location.pathname.endsWith('/'+path)){
                const imgs=Array.from(document.querySelectorAll('#users img.pt-image'));
                seen.push(imgs.length>0&&imgs.every(i=>i.complete&&i.naturalWidth>0&&i.dataset.ptArtwork===id&&getComputedStyle(i).visibility==='visible'));
              }
              if(performance.now()-start<1000)requestAnimationFrame(tick);else resolve()
            }requestAnimationFrame(tick)});
            traces.push({path,seen})
          }
          return traces
        }''',[['telegram','RJ-45'],['hysteria',expected]]*repeats)
        for t in traces:
            assert t['seen'] and all(t['seen']),('incomplete first artwork paint',t['path'],expected,t['seen'][:5])

    try:
        assign(stock);mark=len(requests);verify(stock,2)
        hits=[p for p,d in requests[mark:] if '/device-icons/' in p]
        assert sum(p.endswith('/'+stock+'.ico') for p in hits)==1,hits
        assert not any(p.endswith('/RJ-45') for p in hits),hits
        assign(private);mark=len(requests);verify(private,2)
        hits=[p for p,d in requests[mark:] if '/device-icons/' in p]
        assert hits.count('/control/api/device-icons/'+private)==2,hits
        # The next visit must not draw an already removed private upload.
        with closing(app.db()) as c,c:
            c.execute('DELETE FROM pt_images WHERE id=?',(private,))
            c.execute("UPDATE pt_devices SET icon='',revision='removed' WHERE profile=?",(key,))
        # A deletion in another tab must update this currently visible route
        # on its next catalogue refresh, without a new GET for the deleted icon.
        mark=len(requests)
        expect(pg.locator('#users img[data-pt-artwork="RJ-45"]').first).to_be_visible(timeout=14000)
        assert not pg.locator('#users img[data-pt-artwork="'+private+'"]').count()
        verify('RJ-45',1)
        assert not any(p.endswith('/'+private) for p,d in requests[mark:])
        def route(path):
            pg.locator('a.fc-protocol[href="/control/'+path+'"]').click()
            expect(pg).to_have_url(base+path)
            expect(pg.locator('#users [data-user]').first).to_be_visible()
        def ready_icon(name):
            pg.wait_for_function('id=>Array.from(document.querySelectorAll("#users img[data-pt-artwork]")).some(i=>i.dataset.ptArtwork===id&&i.complete&&i.naturalWidth>0&&!i.hidden&&getComputedStyle(i).visibility==="visible")',arg=name)
        # Disabling icons skips even cold stock bytes across a soft transition.
        pg.click('.pt-menu');pg.locator('#pt-show').uncheck();pg.keyboard.press('Escape')
        route('telegram');assign('Modern_TV_Silver');mark=len(requests);route('hysteria')
        assert not pg.locator('#users .pt-image').count()
        route('telegram');assert not any('/device-icons/' in p for p,d in requests[mark:])
        pg.click('.pt-menu');pg.locator('#pt-show').check();pg.keyboard.press('Escape')
        route('hysteria');ready_icon('Modern_TV_Silver')
        # A deliberately slow bundled image cannot pin the navigation; current
        # real profile content wins the bounded wait, image fills in afterward.
        route('telegram');assign('Netis_Router_Black');slow_artwork[0]='Netis_Router_Black'
        before=time.monotonic();route('hysteria');duration=time.monotonic()-before
        assert duration<2.8,('slow image blocked route',duration)
        ready_icon('Netis_Router_Black');slow_artwork[0]=None
        # A failed stock response is not a permanent cache entry.
        route('telegram');assign('PanelTURN')
        pattern='**/device-icons/PanelTURN.ico'
        handler=lambda r:r.fulfill(status=503,content_type='image/x-icon',body=b'')
        pg.route(pattern,handler)
        route('hysteria')
        expect(pg.locator('#users img[data-pt-artwork="PanelTURN"]').first).to_be_hidden()
        pg.unroute(pattern,handler)
        route('telegram');route('hysteria');ready_icon('PanelTURN')
        print('PASS: default/assigned stock and private artwork cold/warm first painted frames, private removal, disabled, bounded slow image and recovery',flush=True)
    finally:
        slow_artwork[0]=None
        with closing(app.db()) as c,c:
            c.execute('DELETE FROM pt_devices WHERE profile=?',(key,))
            if old:c.execute('INSERT INTO pt_devices VALUES(?,?,?,?)',old)
            c.execute('DELETE FROM pt_images WHERE id=?',(private,))
        pg.set_viewport_size(dict(width=1440,height=900))


def run(root,baseline):
    sys.path[:0]=[str(root/'panel'),str(root/'tests')]
    import panelturn_fixture as fixture
    with tempfile.TemporaryDirectory() as work, ExitStack() as stack:
        tmp=Path(work); fixture.configure(tmp)
        (tmp/'auth.json').write_text(json.dumps(dict(host='localhost',session_key=os.urandom(24).hex(),
            setup_hash=hashlib.sha256(b'local-setup').hexdigest(),setup_expires=time.time()+3600)))
        from unittest.mock import patch
        import backup_notify
        # The app captures this daemon callback when registering icon routes.
        # Set the same synthetic transport boundary as browser_panelturn
        # before importing the real Flask application.
        stack.enter_context(patch.object(backup_notify,'changed',lambda *a:None))
        import app
        st=fixture.install(tmp,stack)
        from flask import request
        host=dict(cpu=12,cores=2,uptime=10000,ram=[100,200],disk=[400,1000],net=[1,2],history=[],services={})
        def sample(*_):
            return dict(time=time.time(),entry=host,exit=dict(host,cpu=34),cascade=dict(enabled=True,name='Fixture exit'),rtt=15,down=False,labels={},rates={})
        stack.enter_context(patch.object(app.monitoring,'snapshot',sample))
        requests=[];delay_post=[None]
        delay_state=[False];delay_artwork=[False];slow_artwork=[None]
        state_paths={'/control/api/state','/control/api/hy2/state','/control/api/awg/state','/control/api/qwdtt/state'}
        @app.app.before_request
        def observe():
            requests.append((request.path,request.headers.get('Sec-Fetch-Dest','')))
            if request.method=='POST' and request.path==delay_post[0]:time.sleep(1.25)
            if delay_state[0] and request.path in state_paths:
                time.sleep(.30)
            if slow_artwork[0] and request.path.endswith('/'+slow_artwork[0]+'.ico'):
                time.sleep(3)
            elif delay_artwork[0] and '/device-icons/' in request.path and request.method=='GET':
                time.sleep(.28)
            if request.path.startswith('/control/api/monitor'):
                time.sleep(.32) # reproduce the case in which telemetry is slower than HTML
        logging.getLogger('werkzeug').setLevel(logging.ERROR)
        cert,key=tmp/'c.pem',tmp/'k.pem'
        import shutil
        openssl=shutil.which('openssl') or 'C:/Program Files/Git/usr/bin/openssl.exe'
        subprocess.run([openssl,'req','-x509','-newkey','rsa:2048','-nodes','-days','1',
            '-subj','/CN=localhost','-out',str(cert),'-keyout',str(key)],check=True,stderr=subprocess.PIPE)
        srv=make_server('127.0.0.1',0,app.app,threaded=True,ssl_context=(str(cert),str(key)))
        app.HOST='127.0.0.1:'+str(srv.server_port);base='https://'+app.HOST+'/control/'
        Thread(target=srv.serve_forever,daemon=True).start();stack.callback(srv.shutdown)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel=os.getenv('PANELTURN_BROWSER','chrome') or None,headless=True,ignore_default_args=['--hide-scrollbars'],args=['--disable-features=OverlayScrollbar'])
            ctx=browser.new_context(ignore_https_errors=True,viewport=dict(width=1440,height=900),device_scale_factor=1.25)
            pg=ctx.new_page();pg.set_default_timeout(7000)
            ext=[];errors=[]
            pg.on('request',lambda r: ext.append(r.url) if not r.url.startswith(base) and r.url.startswith('http') else None)
            pg.on('pageerror',lambda e: errors.append(str(e)))
            pg.goto(base);pg.fill('[name=code]','local-setup');pg.fill('[name=password]','temporary-browser-only')
            pg.click('main form button');pg.fill('[name=otp]',app.otp(app.owner()['totp'],int(time.time())//30))
            pg.click('main form button');pg.goto(base);pg.wait_for_selector('.fc-protocol')
            pg.wait_for_selector('.rm-top:not([hidden])')
            pg.evaluate("()=>{window.__navHeader=document.querySelector('.fc-header');window.__docCheck='stable'}")
            # Warm one protocol, then measure those same codes again, sources on localhost.
            times=[];paint=[];rects=[]
            def change(path):
                route='/control/'+path;mark=len(requests)
                before=time.perf_counter()
                pg.locator('a.fc-protocol[href="'+route+'"]').evaluate('e=>e.click()')
                pg.wait_for_url(base+path,wait_until='domcontentloaded')
                pg.wait_for_function("path=>document.querySelector('.fc-protocol[aria-current]')?.getAttribute('href')===path",arg=route)
                vis=pg.locator('.rm-top').is_visible();d=time.perf_counter()
                pg.wait_for_selector('.rm-top:not([hidden])');p=time.perf_counter()
                return [round(1000*(d-before)),round(1000*(p-before)),vis]
            telegram='' if baseline else 'telegram'
            if not baseline:expect(pg).to_have_url(base+'amnezia')
            for p in ['hysteria','amnezia','qwdtt',telegram]:
                change(p)
            mark=len(requests)
            for p in ['hysteria','amnezia','qwdtt',telegram,'hysteria','amnezia','qwdtt',telegram]:
                t,h,vis=change(p);times.append(t);paint.append(h);rects.append(vis)
            captured=requests[mark:];docs=sum(dest=='document' for _,dest in captured);assets=sum('/static/' in path for path,d in captured)
            same=pg.evaluate("window.__docCheck==='stable'&&window.__navHeader===document.querySelector('.fc-header')")
            print(json.dumps(dict(baseline=baseline,changes=8,documents=docs,static_requests=assets,
                timing_ms=times,header_ms=paint,visible_immediately=sum(rects),same_header=same,median_ms=statistics.median(times))),flush=True)
            if not baseline:
                assert docs==0 and same and all(rects),(docs,same,rects)
                before_docs=sum(d=='document' for _,d in requests)
                for i in range(10):
                    for path in ('hysteria','amnezia','qwdtt','telegram'):change(path)
                assert before_docs==sum(d=='document' for _,d in requests),'unexpected native route in stress'
                assert pg.evaluate("window.__docCheck==='stable'&&window.__navHeader===document.querySelector('.fc-header')")
                print('PASS 40 warm route repetitions',flush=True)
                delay_state[0]=True
                visual_navigation(pg,base)
                delay_state[0]=False
                delay_artwork[0]=True
                visual_artwork(pg,base,app,requests,slow_artwork)
                delay_artwork[0]=False
                from panelturn_resilience import resilience
                resilience(pg,base,app,requests)
                # Outgoing screen really unmounts. No previous pollers or names survive.
                change('hysteria');change('amnezia');end=len(requests);pg.wait_for_timeout(5400)
                assert not any('/hy2/state' in p for p,d in requests[end:]),requests[end:]
                pg.go_back();pg.wait_for_url(base+'hysteria');expect(pg.locator('.fc-protocol[aria-current]')).to_have_attribute('href','/control/hysteria')
                pg.go_forward();pg.wait_for_url(base+'amnezia');expect(pg.locator('.fc-protocol[aria-current]')).to_have_attribute('href','/control/amnezia')
                expect(pg.locator('#users [data-user]').first).to_be_visible()
                pg.click('.rm-top button:last-child');expect(pg.locator('.rm-top strong')).to_contain_text('Fixture exit')
                change('hysteria');expect(pg.locator('.rm-top strong')).to_contain_text('Fixture exit')
                docs0=sum(d=='document' for _,d in requests)
                pg.locator('[data-tab=events]').click();pg.locator('[data-tab=keys]').click()
                assert docs0==sum(d=='document' for _,d in requests)
                # Create, rename, revisit and delete real fixture profiles without reloading.
                from panelturn_flows import profiles
                profiles(pg,base,navigate=change)
                assert docs0==sum(d=='document' for _,d in requests)
                change('hysteria')
                for w in [1440,1200,1024,874,800,540,390,320]:
                    pg.set_viewport_size(dict(width=w,height=880))
                    geom=pg.evaluate("""() => {
                      const b=s=>document.querySelector(s).getBoundingClientRect();
                      const a=b('.rm-top'),c=b('#rm-open'),h=b('.fc-header');
                      return [document.documentElement.scrollWidth<=innerWidth,a.height,c.height,
                        Math.round(a.top+a.height/2-c.top-c.height/2),Math.round(h.height)]
                    }""")
                    assert geom[0] and geom[1]>0 and geom[2]>0,(w,geom)
                    if w>=1000:assert abs(geom[3])<=4,(w,geom)
                    print('geometry',w,geom)
                    if os.environ.get('PANELTURN_SCREENSHOT_DIR') and w in (1440,390):
                        out=Path(os.environ['PANELTURN_SCREENSHOT_DIR']);out.mkdir(parents=True,exist_ok=True)
                        pg.locator('.fc-header').screenshot(path=str(out/f'header-{w}.png'))
                # Six management modules now use the same scoped route contract.
                pg.set_viewport_size(dict(width=1280,height=900))
                from panelturn_management import management
                management(pg,base,st,requests,delay_post)
                pg.reload();expect(pg.locator('.fc-protocol[aria-current]')).to_have_attribute('href','/control/hysteria')
                ctx.clear_cookies();pg.locator('a.fc-protocol[href="/control/amnezia"]').evaluate('e=>e.click()')
                expect(pg.locator('[name=password]')).to_be_visible()
            assert not errors,errors[:6]
            assert not ext,ext[:3]
            print('PASS protocol navigation',flush=True);browser.close()
if __name__=='__main__':
    run(Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parents[1],len(sys.argv)>1)
