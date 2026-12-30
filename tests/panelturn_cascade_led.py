"""Cascade LED using the real sampler, SSR and five-second monitor API."""
import json
from pathlib import Path
from playwright.sync_api import expect


def cascade_led(pg, base, st):
    import telemetry
    mode_cases=[
        ('telegram','disabled','disabled'), ('hysteria','unknown','unknown'),
        ('amnezia','stale','stale'), ('qwdtt','noexit','noexit'),
        ('cascade','down','down'), ('backups','noprobe','noprobe'),
        ('migration','noexit','noexit'), ('updates','disabled','disabled'),
        ('svalka','unknown','unknown'), ('buferturn','stale','stale'),
    ]
    selectors='a[data-cascade-state]'
    desktop='.fc-navigation > .pt-cascade'
    menu='#pt-menu a[href="/control/cascade"]'
    def paint(state):
        expect(pg.locator(selectors)).to_have_count(2)
        for link in (pg.locator(desktop),pg.locator(menu)):
            expect(link).to_have_attribute('data-cascade-state',state,timeout=9000)
            assert link.text_content()=='Каскад'
            assert link.get_attribute('title') and link.get_attribute('aria-label')
            result=link.locator('.pt-cascade-led').evaluate("""e => {
                const s=getComputedStyle(e);
                const ref=document.createElement('span');
                ref.style.color='var(--online)';e.append(ref);
                const good=getComputedStyle(ref).color;ref.remove();
                return [s.backgroundColor,s.borderTopStyle,s.color,good]
            }""")
            color,stroke,border,good=result
            assert (color==good)==(state=='healthy'),(state,result)
            if state=='down':assert color==border and color!='rgba(0, 0, 0, 0)',(state,result)
            if state=='disabled':assert stroke=='solid' and color=='rgba(0, 0, 0, 0)',(state,result)
            if state in ('unknown','stale','noexit','noprobe'):
                assert stroke=='dashed' and color=='rgba(0, 0, 0, 0)',(state,result)
    def change(mode):
        st.sample('ok' if mode=='noprobe' else mode)
        if mode=='noprobe':
            file=telemetry.RUNTIME/'sample.json'
            data=json.loads(file.read_text())
            data['rtt']=None
            temp=file.with_suffix('.next')
            temp.write_text(json.dumps(data))
            temp.replace(file)
    pg.set_viewport_size(dict(width=1360,height=950))
    for page,mode,state in mode_cases:
        change('ok')
        response=pg.goto(base+page)
        raw=response.text()
        assert 'data-cascade-state="healthy"' in raw,page
        paint('healthy')
        assert pg.locator(desktop).is_visible(),page
        pg.evaluate("()=>{window.__cascadeDoc='same';window.__cascadeLed=document.querySelector('.pt-cascade-led')}")
        change(mode)
        paint(state)
        assert pg.evaluate("window.__cascadeDoc==='same'&&window.__cascadeLed===document.querySelector('.pt-cascade-led')"),page
        print('Cascade LED',page,'healthy -> '+state,flush=True)
    # A mobile menu is the only cascade navigation; it must show the same
    # status, including a real recovery without closing the menu or reloading.
    change('ok');pg.goto(base+'amnezia');paint('healthy')
    pg.set_viewport_size(dict(width=390,height=844))
    pg.locator('.pt-menu').click()
    expect(pg.locator(menu)).to_be_visible()
    paint('healthy')
    change('down');paint('down')
    change('ok');paint('healthy')
    pg.keyboard.press('Escape')
    pg.locator('.pt-theme').click();paint('healthy')  # live light/dark palette
    pg.locator('.pt-theme').click()
    # Real protocol soft navigation: no document reload and the *incoming*
    # cascade nav gets the correct state from the on-going monitor lifecycle.
    pg.set_viewport_size(dict(width=1360,height=950))
    pg.evaluate("window.__cascadeSoft='same'")
    for page in ('hysteria','qwdtt','telegram','amnezia'):
        change('ok')
        pg.locator('a.fc-protocol[href="/control/'+page+'"]').click()
        expect(pg).to_have_url(base+page)
        paint('healthy')
        assert pg.evaluate("window.__cascadeSoft==='same'"),page
    # A failed poll must invalidate the green mark rather than keeping it
    # until a subsequent successful sample.
    pg.route('**/api/monitor?*',lambda route:route.abort())
    paint('stale')
    pg.unroute('**/api/monitor?*')
    change('ok');paint('healthy')
    print('PASS: all ten pages SSR and live LED, mobile menu, two themes, soft nav, failed poll/recovery',flush=True)
