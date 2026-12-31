"""Profile cards on the authenticated Flask UI. Only telemetry responses are synthetic."""
import re
from copy import deepcopy
from playwright.sync_api import expect

def profile_order(pg,base):
    pg.set_viewport_size(dict(width=1440,height=1000))
    cold=['live','recent','older','never']
    for path,endpoint in [('telegram','api/state'),('amnezia','api/awg/state'),
                          ('hysteria','api/hy2/state'),('qwdtt','api/qwdtt/state')]:
        url=base+endpoint
        actual=pg.request.get(url).json()
        q=path=='qwdtt';key='profiles' if q else 'users'
        template=actual[key][0]
        def make(id,name,on,last):
            row=dict(deepcopy(template),id=id,name=name,label=name,last=last,connected=0,
                     enabled=True,allowed=True,online=on,active_devices=int(on),is_deactivated=False,
                     routing_pending=False,routing="cascade",
                     expires_at=0,bound_devices=int(bool(last)),up_bytes=0,down_bytes=0)
            if q:row.pop('last')
            return row
        # Alphabetical tiebreaker puts "A older" ahead of "Z recent" only
        # for qWDTT, where the backend has no last-seen timestamp at all.
        rows=[make('never','0 never',False,0),make('older','A older',False,111),
              make('recent','Z recent',False,222),make('live','X live',True,5)]
        state=dict(actual,paused=False,online=True,telemetry_ok=True,**{key:rows})
        initial=cold.copy() if not q else ['live','older','recent','never']
        def reply(route):route.fulfill(json=state)
        pg.route(url,reply)
        try:
            pg.goto(base+path)
            cards=pg.locator('#users button[data-user]')
            ids=lambda:cards.evaluate_all('(xs)=>xs.map(x=>x.dataset.user)')
            expect(cards).to_have_count(4);assert ids()==initial,(path,ids(),initial)
            offline=pg.locator('#users [data-user=recent]')
            offline.click()
            expect(offline).to_be_focused()
            pic=offline.locator('img.pt-image');expect(pic).to_be_visible()
            assert pic.evaluate("e=>getComputedStyle(e).filter==='none' && getComputedStyle(e).opacity==='1'")
            # Turn old off/on, shuffle the endpoint payload, keep selected/focused profile unchanged.
            rows[1].update(online=True,active_devices=1)
            rows[3].update(online=False,active_devices=0)
            state[key]=list(reversed(rows))
            expect(pg.locator('#users [data-user=older] .fc-status')).to_have_text(
                re.compile(r'^\u25cf'),timeout=14000)
            assert ids()==initial,(path,ids());expect(offline).to_have_attribute('aria-pressed','true')
            expect(offline).to_be_focused()
            pg.locator('.pt-filter input').fill('recent');expect(offline).to_be_visible()
            expect(pg.locator('#users [data-user=live]')).to_be_hidden()
            pg.locator('.pt-filter input').fill('')
            marker=pg.evaluate("window.__profileOrderNavigation='same-document'")
            other='hysteria' if path=='amnezia' else 'amnezia'
            pg.locator(f'.fc-protocol[href="/control/{other}"]').click()
            expect(pg).to_have_url(base+other);expect(cards.first).to_be_visible()
            pg.locator(f'.fc-protocol[href="/control/{path}"]').click()
            expect(pg).to_have_url(base+path)
            expect(cards.first).to_have_attribute('data-user','older');assert ids()[-1]=='never',(path,ids())
            assert pg.evaluate('window.__profileOrderNavigation')==marker,'expected same-document remount'
            print('PASS: '+path+' color + live status, fixed order/focus, filter and fresh re-entry',flush=True)
        finally:pg.unroute(url,reply)
