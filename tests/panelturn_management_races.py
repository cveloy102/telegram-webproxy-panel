"""Exercise real management views with deterministic delayed/failed fetches in a separate local browser context."""
import json
from contextlib import contextmanager
from urllib.parse import urlsplit

from playwright.sync_api import expect


def management_races(browser, base, storage):
    origin = urlsplit(base).netloc
    init = """({mode, ms}) => {
      const reads=[], polls=[], realFetch=window.fetch, realTimer=window.setInterval;
      window.qa={reads, tick:()=>polls.forEach(fn=>fn()), answer:(i,code,data)=>{
        reads[i].resolve(new Response(JSON.stringify(data),{status:code,headers:{'Content-Type':'application/json'}}));
      }};
      window.setInterval=(fn,t,...args)=> t===ms ? (polls.push(()=>fn(...args)),0) : realTimer(fn,t,...args);
      window.fetch=(url,opts={})=>new URL(url,location.href).pathname.startsWith('/control/api/'+mode+'/')
        ? new Promise(resolve=>reads.push({url,method:opts.method||'GET',resolve}))
        : realFetch.call(window,url,opts);
    }"""

    @contextmanager
    def screen(path, mode, period):
        ctx = browser.new_context(ignore_https_errors=True, storage_state=storage)
        try:
            ctx.route('**/*',lambda r:r.continue_() if urlsplit(r.request.url).netloc==origin else r.abort())
            ctx.add_init_script('('+init+')('+json.dumps({'mode':mode,'ms':period})+');')
            p=ctx.new_page();p.goto(base+path)
            nth(p,1)
            yield p
        finally:
            ctx.close()

    def nth(p,n):
        p.wait_for_function('n=>window.qa.reads.length>=n',arg=n,timeout=5000)

    def answer(p,i,code,data):
        p.evaluate('([i,c,d])=>{qa.answer(i,c,d);return new Promise(resolve=>requestAnimationFrame(resolve));}',[i,code,data])

    def tick(p):
        p.evaluate('qa.tick()')

    def posted(p):
        return p.evaluate("qa.reads.filter(r=>r.method==='POST').length")

    def mig(phase):
        return {'phase':phase,'busy':False,'step':'','services':['fixture'],'backup':{'uploaded':0}}

    with screen('migration','migration',3000) as p:
        tick(p);nth(p,2);answer(p,1,200,mig('stopped'));answer(p,0,200,mig('running'))
        expect(p.locator('#migration-stop')).to_be_disabled();expect(p.locator('#migration-resume')).to_be_enabled()
        tick(p);nth(p,3);answer(p,2,503,{'error':'fixture offline'})
        expect(p.locator('#migration-stop')).to_be_disabled();expect(p.locator('#migration-resume')).to_be_disabled()
        expect(p.locator('#migration-error')).to_have_text('fixture offline')
        tick(p);nth(p,4);answer(p,3,200,mig('running'))
        tick(p);nth(p,5)  # A snapshot read remains outstanding while the operator stops the fixture.
        p.locator('#migration-confirm').fill('fixture.example.invalid')
        p.once('dialog',lambda d:d.accept());p.locator('#migration-stop').click();nth(p,6)
        answer(p,5,200,mig('stopped'));nth(p,7);answer(p,6,200,mig('stopped'));answer(p,4,200,mig('running'))
        expect(p.locator('#migration-stop')).to_be_disabled();expect(p.locator('#migration-resume')).to_be_enabled()
        assert posted(p)==1

    # The same operation may resume the old source or activate a restored standby.
    # Neither the UI nor the controller verifies external DNS/the other node itself.
    with screen('migration','migration',3000) as p:
        expect(p.locator('.pt-migration-resume p')).to_contain_text('другой узел остановлен, а DNS указывает на этот сервер')
        p.locator('#migration-confirm').fill('fixture.example.invalid')
        for i,phase in enumerate(('stopped','standby')):
            if i:tick(p);nth(p,i+1)
            answer(p,i,200,mig(phase));seen=[]
            def cancel(dialog):
                seen.append(dialog.message);dialog.dismiss()
            p.once('dialog',cancel);p.locator('#migration-resume').click()
            assert len(seen)==1 and 'другой узел остановлен, а DNS указывает на этот сервер' in seen[0]
            assert posted(p)==0

    conf={'folder':'server-folder','recipient':'age1-fixture','automatic':False,'running':False,
          'pending':False,'uploaded':0,'error':'','connected':True}
    with screen('backups','backup',5000) as p:
        expect(p.locator('#backup-now')).to_be_disabled()
        folder=p.locator('#backup-settings [name=folder]');auto=p.locator('#backup-settings [name=automatic]')
        folder.fill('unsaved-user-input');auto.uncheck();auto.check();answer(p,0,200,conf)
        expect(folder).to_have_value('unsaved-user-input');expect(auto).to_be_checked()
        expect(p.locator('#backup-settings [name=recipient]')).to_have_value('age1-fixture')
        tick(p);nth(p,2)
        p.locator('#backup-now').dblclick(delay=70);assert posted(p)==1
        expect(p.locator('#backup-now')).to_be_disabled()
        answer(p,2,200,{**conf,'pending':True});answer(p,1,200,conf)
        # The real daemon queues manual work before the worker starts. Block a second click even after fast HTTP 200.
        p.locator('#backup-now').evaluate('el=>el.click()');assert posted(p)==1
        expect(p.locator('#backup-now')).to_be_disabled()
        tick(p);nth(p,4);tick(p);nth(p,5)
        answer(p,4,503,{'error':'fixture offline'});answer(p,3,200,conf)
        expect(p.locator('#backup-now')).to_be_disabled();expect(p.locator('#backup-error')).to_have_text('fixture offline')
        tick(p);nth(p,6);answer(p,5,200,conf)
        expect(p.locator('#backup-now')).to_be_enabled();expect(p.locator('#backup-error')).to_be_empty()
        expect(folder).to_have_value('unsaved-user-input')

    with screen('cascade','cascade',10000) as p:
        answer(p,0,503,{'error':'fixture read failed'})
        expect(p.locator('#cascade-test')).to_be_disabled()
        sc={'enabled':False,'configured':True,'host':'192.0.2.1','port':51820,'name':'fixture',
            'error':'','pairing':None,'handshake':0,'last_check':None}
        tick(p);nth(p,2);answer(p,1,200,sc)
        expect(p.locator('#cascade-test')).to_be_enabled();expect(p.locator('#cascade-error')).to_be_empty()
        p.locator('#cascade-test').click();nth(p,3);answer(p,2,400,{'error':'fixture action failed'})
        nth(p,4);answer(p,3,200,sc)
        expect(p.locator('#cascade-error')).to_have_text('fixture action failed')

    print('PASS: management views preserve drafts, serialize commands, discard stale polls across writes/errors, and recover honestly',flush=True)
