"""Controlled transport failures: verify GET retry without native reload or duplicate writes."""
from playwright.sync_api import expect

def resilience(pg,base,app,requests):
    def shell():
        assert pg.evaluate("window.__docCheck==='stable'&&window.__navHeader===document.querySelector('.fc-header')")
    def docs():return sum(d=='document' for _,d in requests)
    def protocol(path):
        pg.locator('a.fc-protocol[href="/control/'+path+'"]').click()
        expect(pg).to_have_url(base+path);shell()
        expect(pg.locator('#users [data-user]').first).to_be_visible()
    if not pg.url.endswith('/telegram'):protocol('telegram')
    docs0=docs()
    calls=[]
    def first_failure(r):
        calls.append(r.request.resource_type)
        if len(calls)==1:r.abort('connectionreset')
        else:r.continue_()
    target=base+'hysteria'
    pg.route(target,first_failure)
    try:protocol('hysteria')
    finally:pg.unroute(target,first_failure)
    assert calls==['fetch','fetch'] and docs()==docs0,calls
    repeated=[]
    def again(r):repeated.append(r.request.resource_type);r.abort('connectionreset')
    target=base+'telegram'
    pg.route(target,again)
    try:
        pg.locator('a.fc-protocol[href="/control/telegram"]').click()
        expect(pg.locator('.pt-nav-retry')).to_be_visible()
        expect(pg).to_have_url(base+'hysteria');shell()
        assert repeated==['fetch','fetch'] and docs()==docs0,repeated
    finally:pg.unroute(target,again)
    protocol('telegram');expect(pg.locator('.pt-nav-retry')).to_have_count(0)
    # First management JS intentionally fails to load once, then succeeds on
    # retry; it was not mounted earlier in this context.
    assets=[]
    pattern='**/control/static/**/cascade.js'
    def asset(r):
        assets.append(r.request.resource_type)
        if len(assets)==1:r.abort('connectionreset')
        else:r.continue_()
    pg.route(pattern,asset)
    try:
        pg.click('.pt-menu');pg.locator('#pt-menu a[href="/control/cascade"]').click()
        expect(pg).to_have_url(base+'cascade');shell()
        expect(pg.locator('#cascade-state')).to_contain_text('включён')
    finally:pg.unroute(pattern,asset)
    assert assets==['script','script'] and docs()==docs0,assets
    # Repeated script failure leaves the existing screen hydrated.
    target='**/control/static/**/svalka.js'
    unavailable=[]
    def no_asset(r):unavailable.append(r.request.resource_type);r.abort('connectionreset')
    pg.route(target,no_asset)
    try:
        pg.click('.pt-menu');pg.locator('#pt-menu a[href="/control/svalka"]').click()
        expect(pg.locator('.pt-nav-retry')).to_be_visible()
        expect(pg).to_have_url(base+'cascade');shell()
        assert unavailable==['script','script'] and docs()==docs0,unavailable
    finally:pg.unroute(target,no_asset)
    pg.click('.pt-menu');pg.locator('#pt-menu a[href="/control/svalka"]').click()
    expect(pg).to_have_url(base+'svalka');shell();expect(pg.locator('.pt-nav-retry')).to_have_count(0)
    protocol('telegram')
    # A gallery opens with only its near-viewport images requested. The last
    # cold tile loads after scrolling, without changing profile image preloads.
    pg.set_viewport_size(dict(width=390,height=500))
    mark=len(requests)
    pg.click('.pt-menu');pg.click('#pt-library')
    expect(pg.locator('#pt-pack')).to_be_visible()
    expect(pg.locator('#pt-search')).to_be_enabled()
    first=pg.locator('#pt-grid .pt-tile').first
    pg.wait_for_function("()=>{const i=document.querySelector('#pt-grid .pt-tile img');return i?.complete&&i.naturalWidth>0}")
    last=pg.locator('#pt-grid img[data-pt-artwork="Yandex_Station_2"]')
    assert last.count()==1
    assert not any(p.endswith('/Yandex_Station_2.ico') for p,d in requests[mark:])
    last.locator("xpath=..").scroll_into_view_if_needed()
    pg.wait_for_function("()=>{const i=document.querySelector('#pt-grid img[data-pt-artwork=Yandex_Station_2]');return i?.complete&&i.naturalWidth>0}")
    assert any(p.endswith('/Yandex_Station_2.ico') for p,d in requests[mark:])
    pg.keyboard.press('Escape');expect(pg.locator('#pt-pack')).to_be_hidden()
    pg.set_viewport_size(dict(width=1440,height=900))
    from contextlib import closing
    target='tg:'+pg.locator('#users [data-user]').first.get_attribute('data-user')
    with closing(app.db()) as con:
        old=con.execute('SELECT profile,device,icon,revision FROM pt_devices WHERE profile=?',(target,)).fetchone()
    def write_and_fail_readback(name,failures):
        pg.locator('#users [data-user]').first.click()
        pg.locator('#detail .pt-assign').click()
        expect(pg.locator('#pt-pack')).to_be_visible()
        expect(pg.locator('#pt-search')).to_be_enabled()
        pg.fill('#pt-device',name)
        posted=[];reads=[]
        def intercept(r):
            if r.request.method=='POST':
                posted.append(r.request.method);r.continue_()
            elif posted and len(reads)<failures:
                reads.append(r.request.method);r.abort('connectionreset')
            else:r.continue_()
        path=base+'api/device-icons'
        pg.route(path,intercept)
        try:
            pg.click('#pt-save')
            if failures==1:expect(pg.locator('#pt-pack')).to_be_hidden()
            else:
                expect(pg.locator('#pt-error')).to_contain_text('Запись принята, но не удалось перечитать результат')
                expect(pg.locator('#pt-pack')).to_be_visible()
            assert posted==['POST'] and reads==['GET']*failures,(posted,reads)
            with closing(app.db()) as con:
                assert con.execute('SELECT device FROM pt_devices WHERE profile=?',(target,)).fetchone()[0]==name
        finally:pg.unroute(path,intercept)
        if failures>1:pg.keyboard.press('Escape');expect(pg.locator('#pt-pack')).to_be_hidden()
    try:
        write_and_fail_readback('Readback retry fixture',1)
        write_and_fail_readback('Readback exhausted fixture',2)
    finally:
        with closing(app.db()) as con,con:
            con.execute('DELETE FROM pt_devices WHERE profile=?',(target,))
            if old:con.execute('INSERT INTO pt_devices VALUES(?,?,?,?)',old)
    protocol('hysteria');protocol('telegram')
    assert docs()==docs0
    print('PASS: transient HTML and static GET retries, exhausted route retains shell, lazy gallery, accepted write readback retry once and persistent failure without duplicate POST',flush=True)
