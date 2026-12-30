"""PanelTURN's visual contracts: real pages and real fixture-backed actions."""
from playwright.sync_api import expect


def controls(pg, base):
    pg.set_viewport_size(dict(width=1440, height=900))
    def size(css):
        return pg.locator(css).evaluate(
            'e=>[e.getBoundingClientRect().width,e.getBoundingClientRect().height].map(Math.round)')
    def icons():
        return pg.locator('#users [data-user] img.pt-image')
    def assert_default():
        expect(icons().first).to_have_attribute('data-pt-artwork','RJ-45')
        pg.wait_for_function(
            "()=>[...document.querySelectorAll('#users img.pt-image')].every(i=>i.complete&&i.naturalWidth>0)")
    def menu():
        pg.click('.pt-menu')
        expect(pg.locator('#pt-menu')).to_be_visible()
    def close_menu():
        pg.locator('#pt-menu').press('Escape')
    def metadata():
        return pg.evaluate("()=>fetch('/control/api/device-icons').then(r=>r.json()).then(j=>j.devices)")
    # All four profiles start unassigned. The fallback is a presentation choice.
    recorded = None
    for protocol in ('telegram','hysteria','amnezia','qwdtt'):
        pg.goto(base+protocol)
        assert_default()
        current=metadata()
        if recorded is None: recorded=current
        assert current==recorded
        pg.click('#new')
        assert size('#dialog')[0]==540, (protocol,size('#dialog'))
        pg.click('#cancel')
    pg.goto(base+'amnezia')
    assert_default()
    menu()
    assert size('#pt-menu')[0]<=430
    assert size('#pt-show')==[36,22]
    assert pg.locator('.pt-device-switch').evaluate(
        "e=>{const c=x=>{const r=x.getBoundingClientRect();return r.top+r.height/2};return Math.abs(c(e.querySelector('input'))-c(e.querySelector('span')))<2}")
    pg.locator('#pt-show').uncheck()
    close_menu()
    expect(icons()).to_have_count(0)
    pg.reload()
    expect(pg.locator('#users .fc-user')).to_have_count(1)
    expect(icons()).to_have_count(0)
    menu()
    pg.locator('#pt-show').check()
    close_menu()
    assert_default()
    assert metadata()==recorded, 'display preference must not assign or overwrite backend records'
    # Existing custom choice is preserved across toggling.
    pg.click('#detail .pt-assign')
    expect(pg.locator('#pt-search')).to_be_enabled()
    pg.locator('#pt-grid button').filter(has_text='PanelTURN').click()
    pg.click('#pt-save')
    expect(icons().first).to_have_attribute('data-pt-artwork','PanelTURN')
    choice=metadata()
    menu();pg.locator('#pt-show').uncheck();pg.locator('#pt-show').check();close_menu()
    expect(icons().first).to_have_attribute('data-pt-artwork','PanelTURN')
    assert metadata()==choice
    pg.click('#detail .pt-assign')
    pg.locator('#pt-grid button').filter(has_text='По умолчанию').click()
    pg.click('#pt-save')
    assert_default()
    # Quick speed action is separate from row selection. Both directions and
    # asymmetric and zero values must round-trip via the actual AWG controller.
    chip=pg.locator('[data-speed-for]').first
    expect(chip).to_have_text('Без ограничений')
    chip.focus()
    old_chip=chip.element_handle()
    pg.wait_for_function('element=>!element.isConnected',arg=old_chip,timeout=12000)
    expect(chip).to_be_focused()
    chip.press('Enter')
    f=pg.locator('#rm-speed-form')
    f.locator('[data-rate="50"]').click()
    expect(f.locator('[name=up]')).to_have_value('50')
    f.locator('[name=same]').uncheck()
    f.locator('[name=up]').fill('5')
    f.locator('button[type=submit],button:not([type])').last.click()
    expect(chip).to_have_text('Лимит ↓ 50 ↑ 5 Мбит/с')
    expect(chip).to_be_focused()
    pg.reload()
    expect(chip).to_have_text('Лимит ↓ 50 ↑ 5 Мбит/с')
    pg.click('#detail [data-op=speed]')
    expect(f.locator('[name=same]')).not_to_be_checked()
    f.locator('[data-rate="0"]').click()
    expect(f.locator('[name=same]')).to_be_checked()
    f.locator('button:not([type])').click()
    expect(chip).to_have_text('Без ограничений')
    # Keys, create and the rate editor all stay within the viewport, including
    # nested real key export on a small touch layout.
    pg.click('#detail [data-op=key]')
    expect(pg.locator('#download')).to_be_visible()
    assert size('#dialog')[0]==540
    pg.click('#cancel')
    for w in (390,320):
        pg.set_viewport_size(dict(width=w,height=780))
        expect(chip).to_be_visible()
        chip.click()
        expect(f).to_be_visible()
        assert size('#dialog')[0]<=w-24
        assert not pg.locator('#dialog').evaluate('d=>d.scrollWidth>d.clientWidth+1')
        expect(pg.locator('.pt-detail-view')).not_to_be_visible()
        pg.click('#cancel')
        pg.locator('#users button[data-user]').first.click()
        pg.click('#detail [data-op=key]')
        expect(pg.locator('#download')).to_be_visible()
        assert size('#dialog')[0]<=w-24
        pg.locator('#dialog').press('Escape')
        pg.locator('.pt-detail-view').press('Escape')
        assert not pg.evaluate('document.documentElement.scrollWidth>innerWidth')
    pg.set_viewport_size(dict(width=1280,height=720))
    print('PASS: fallback/switch/custom choice × four protocols, compact create/export × desktop/mobile, AWG speed round-trip and clear',flush=True)
