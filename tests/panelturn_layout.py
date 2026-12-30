"""The approved title rhythm and migration form's real geometry/semantics."""
from urllib.parse import parse_qs,urlsplit
from playwright.sync_api import expect

PROTOCOLS=('telegram','hysteria','amnezia','qwdtt')
WIDTHS=(1440,1000,880,800,700,600,580,390,320)

def protocol_header_geometry(pg,base,st):
    def measure(path):
        expect(pg.locator('#users button[data-user]').first).to_be_visible()
        pg.evaluate('document.fonts.ready')
        expect(pg.locator('.fc-heading #address')).to_have_count(0)
        if path in ('amnezia','qwdtt'):
            assert pg.locator('.pt-routing-slot .pt-about').count()==1
        assert pg.evaluate('document.documentElement.scrollWidth<=innerWidth'),path
        return pg.evaluate("""()=>{
          const h=document.querySelector('.fc-heading'),s=document.querySelector('.fc-stats'),t=h.querySelector('h2'),b=h.querySelector('.fc-actions');
          const r=e=>e.getBoundingClientRect();const a=r(h),c=r(s),d=r(t),z=r(b);
          return [a.top,d.top,c.top,c.top-d.bottom,z.height].map(x=>Math.round(x*10)/10)
        }""")
    def aligned(values,width,mode):
        ref=values[0]
        assert all(all(abs(a-b)<=1 for a,b in zip(ref,p)) for p in values),(width,mode,values)
    for width in WIDTHS:
        pg.set_viewport_size(dict(width=width,height=950))
        values=[]
        for path in PROTOCOLS:
            st.sample('ok');pg.goto(base+path)
            values.append(measure(path))
        aligned(values,width,'direct')
        print('HEADER',width,'all four summary y=',values[0][2],flush=True)
    for width in (1440,700,320):
        pg.set_viewport_size(dict(width=width,height=950))
        st.sample('ok');pg.goto(base+'telegram')
        pg.evaluate("window.__headingDocument='same'")
        values=[measure('telegram')]
        for path in PROTOCOLS[1:]:
            st.sample('ok')
            pg.locator('a.fc-protocol[href="/control/'+path+'"]').click()
            expect(pg).to_have_url(base+path)
            expect(pg.locator('.fc-protocol[aria-current]')).to_have_attribute('href','/control/'+path)
            values.append(measure(path))
            assert pg.evaluate("window.__headingDocument==='same'"),path
        aligned(values,width,'soft')
    pg.set_viewport_size(dict(width=1440,height=950))
    # Endpoint information still lives in the corresponding real profile
    # and the export retains it; only the redundant subtitle was removed.
    pg.goto(base+'amnezia')
    expect(pg.locator('#detail dl')).to_contain_text('vpn.example.invalid:51820 / UDP')
    pg.locator('#detail [data-op=key]').click()
    expect(pg.locator('#download')).to_be_visible()
    with pg.expect_download() as downloaded:
        pg.locator('#download').click()
    conf=downloaded.value.path().read_text(encoding='utf-8')
    assert 'Endpoint = vpn.example.invalid:51820' in conf
    pg.locator('#cancel').click()
    pg.goto(base+'qwdtt')
    expect(pg.locator('#detail dl')).to_contain_text('q.example.invalid:56000')
    pg.locator('#detail [data-op=key]').click()
    expect(pg.locator('#link')).to_be_visible()
    link=pg.locator('#link').input_value()
    assert parse_qs(urlsplit(link).query)['peer']==['q.example.invalid:56000']
    pg.locator('#cancel').click()
    print('PASS: identical title and summary positions across four protocols, 9 cold/3 soft widths; actual AWG and qWDTT exports unchanged',flush=True)

def migration_geometry(pg,base,st):
    pg.goto(base+'migration')
    expect(pg.locator('#migration-state')).to_contain_text('Сервер работает')
    field=pg.get_by_label('Введи домен этого сервера для подтверждения')
    expect(field).to_be_visible()
    expect(pg.locator('#migration-stop')).to_be_enabled()
    expect(pg.locator('#migration-resume')).to_be_disabled()
    for width in (1440,390,320):
        pg.set_viewport_size(dict(width=width,height=950))
        data=pg.locator('#migration-form').evaluate("""f=>{
          const r=e=>e.getBoundingClientRect(),l=r(f.querySelector('label')),i=r(f.confirm),s=r(f.querySelector('#migration-stop')),p=r(f.querySelector('.pt-migration-resume p')),b=r(f.querySelector('#migration-resume')),a=r(f.previousElementSibling),z=r(f);
          return {dividerToCard:z.top-a.bottom,dividerToLabel:l.top-a.bottom,labelToInput:i.top-l.bottom,inputToStop:s.top-i.bottom,warningToResume:b.top-p.bottom,formWidth:z.width,inputWidth:i.width}
        }""")
        assert data['dividerToCard']>=12 and data['dividerToLabel']>=24 and data['labelToInput']>=7 and data['inputToStop']>=12 and data['warningToResume']>=8,(width,data)
        assert data['formWidth']<=650 and data['inputWidth']<data['formWidth'] and pg.evaluate('document.documentElement.scrollWidth<=innerWidth'),(width,data)
        print('MIGRATION',width,data,flush=True)
    before=list(st.management_ops)
    pg.locator('#migration-stop').click() # native required field prevents a write
    assert st.management_ops==before and not field.evaluate('e=>e.validity.valid')
    field.fill('fixture.example.invalid')
    pg.once('dialog',lambda d:d.dismiss());pg.locator('#migration-stop').click()
    assert st.management_ops==before and st.migration['phase']=='running'
    pg.once('dialog',lambda d:d.accept());pg.locator('#migration-stop').click()
    expect(pg.locator('#migration-state')).to_contain_text('Сервер остановлен')
    expect(pg.locator('#migration-stop')).to_be_disabled()
    expect(pg.locator('#migration-resume')).to_be_enabled()
    expect(field).to_have_value('')
    field.fill('fixture.example.invalid')
    pg.once('dialog',lambda d:d.dismiss());pg.locator('#migration-resume').click()
    assert st.migration['phase']=='stopped'
    pg.once('dialog',lambda d:d.accept());pg.locator('#migration-resume').click()
    expect(pg.locator('#migration-state')).to_contain_text('Сервер работает')
    expect(pg.locator('#migration-stop')).to_be_enabled()
    expect(pg.locator('#migration-resume')).to_be_disabled()
    assert st.management_ops[len(before):]==[('migration','migration_stop'),('migration','migration_resume')]
    expect(field).to_have_value('')
    pg.set_viewport_size(dict(width=1440,height=950))
    print('PASS: migration form spacing / domain / cancel / confirm / stop & resume state flow',flush=True)
