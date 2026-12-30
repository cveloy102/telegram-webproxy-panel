"""Check each real profile card icon, covering artwork and AWG's sibling footer."""
import io
import re
from PIL import Image
from playwright.sync_api import expect

WIDTHS=(1440,1000,880,390,320)
PROTOCOLS=('telegram','hysteria','amnezia','qwdtt')
ROUTER='Keenetic Giga KN1012 SSD'
ROUTER_ID='Keenetic_Giga_KN1012_SSD'
CUSTOM='Geometry fixture rectangle'

def measure(pg, protocol):
    row=pg.locator('#users button[data-user]').first
    image=row.locator('img.pt-image')
    expect(row).to_be_visible()
    expect(image).to_be_visible()
    pg.wait_for_function("""()=>{const i=document.querySelector('#users button[data-user] img.pt-image');return i?.complete&&i.naturalWidth>0}""")
    return row.evaluate("""e=>{
        const i=e.querySelector('img.pt-image'),card=e.closest('.pt-awg-row')||e;
        const a=i.getBoundingClientRect(),c=card.getBoundingClientRect(),u=e.getBoundingClientRect();
        const t=e.querySelector('.fc-user-top').getBoundingClientRect();
        const chip=card.querySelector('.pt-speed-chip')?.getBoundingClientRect();
        const foot=card.querySelector('.rm-speed')?.getBoundingClientRect();
        const sty=getComputedStyle(i);
        return {height:c.height,button:u.height,delta:Math.round((a.top+a.height/2-c.top-c.height/2)*10)/10,
            width:a.width,inside:a.top>=c.top&&a.bottom<=c.bottom&&a.left>=c.left&&a.right<=c.right,
            noOverlap:a.right<=t.left&&(!chip||a.right<=chip.left)&&(!foot||a.right<=foot.left),
            parent:i.offsetParent?.className,filter:sty.filter,opacity:sty.opacity,offline:!!e.querySelector('.fc-status.off')}
    }""")

def icon_geometry(pg, base):
    current=None
    def picker():
        pg.locator('#detail .pt-assign').click()
        expect(pg.locator('#pt-search')).to_be_enabled()
    def assign(label,art,model=''):
        picker()
        if label!='По умолчанию':
            pg.locator('#pt-search').fill(label)
        pg.locator('#pt-grid button').filter(has_text=label).click()
        pg.locator('#pt-device').fill(model)
        pg.locator('#pt-save').click()
        expect(pg.locator('#pt-pack')).to_be_hidden()
        expect(pg.locator('#users img.pt-image').first).to_have_attribute('data-pt-artwork',art)
    def rate(value):
        chip=pg.locator('[data-speed-for]').first
        chip.click()
        form=pg.locator('#rm-speed-form')
        form.locator(f'[data-rate="{value}"]').click()
        form.locator('button[type=submit],button:not([type])').last.click()
        expect(chip).to_have_text(f'Лимит ↓ {value} ↑ {value} Мбит/с' if value else 'Без ограничений')
    def sizes(path,art):
        for width in WIDTHS:
            pg.set_viewport_size(dict(width=width,height=950))
            result=measure(pg,path)
            assert abs(result['delta'])<=1 and result['inside'] and result['noOverlap'],(path,art,width,result)
            if result['offline']:
                assert result['filter']=='grayscale(1)' and abs(float(result['opacity'])-.66)<.01,(path,art,width,result)
            else:
                assert result['filter']=='none' and result['opacity']=='1',(path,art,width,result)
            assert pg.evaluate('document.documentElement.scrollWidth<=innerWidth'),(path,art,width)
            if path=='amnezia':assert 'pt-awg-row' in result['parent'],result
        print('ICON centering',path,art,'×',len(WIDTHS),'desktop/mobile widths',flush=True)
        pg.set_viewport_size(dict(width=1440,height=950))
    pg.set_viewport_size(dict(width=1440,height=950))
    uploaded=None
    for path in PROTOCOLS:
        pg.goto(base+path)
        expect(pg.locator('#users img.pt-image').first).to_have_attribute('data-pt-artwork','RJ-45')
        if path=='amnezia':rate(20)
        sizes(path,'RJ-45')
        assign(ROUTER,ROUTER_ID,'Keenetic Giga · SSD')
        sizes(path,ROUTER_ID)
        if uploaded is None:
            picker()
            data=io.BytesIO()
            Image.new('RGBA',(72,36),(24,95,170,255)).save(data,format='PNG')
            pg.locator('#pt-files').set_input_files({'name':CUSTOM+'.png','mimeType':'image/png','buffer':data.getvalue()})
            expect(pg.locator('#pt-error')).to_contain_text('Библиотека обновлена')
            pg.locator('#pt-save').click()
            expect(pg.locator('#pt-pack')).to_be_hidden()
            row=pg.locator('#users img.pt-image').first
            expect(row).to_have_attribute('data-pt-artwork',re.compile('^img-'))
            uploaded=row.get_attribute('data-pt-artwork')
        else:
            assign(CUSTOM,uploaded,'Тестовое устройство')
        sizes(path,'uploaded PNG')
        if path=='amnezia':
            # Image spans the card, but it still opens the native profile button;
            # independent speed action must remain a sibling and open only its editor.
            pg.set_viewport_size(dict(width=390,height=950))
            icon=pg.locator('#users img.pt-image').first
            height=icon.bounding_box()['height']
            width=icon.bounding_box()['width']
            icon.click(position={'x':width/2,'y':height-3})
            expect(pg.locator('.pt-detail-view')).to_be_visible()
            pg.keyboard.press('Escape')
            pg.locator('[data-speed-for]').first.click()
            expect(pg.locator('#rm-speed-form')).to_be_visible()
            expect(pg.locator('.pt-detail-view')).not_to_be_visible()
            pg.locator('#cancel').click()
            pg.set_viewport_size(dict(width=1440,height=950))
            rate(0)
        assign('По умолчанию','RJ-45')
    pg.locator('.pt-menu').click()
    pg.locator('#pt-library').click()
    expect(pg.locator('#pt-search')).to_be_enabled()
    pg.locator('#pt-search').fill(CUSTOM)
    pg.once('dialog',lambda dlg:dlg.accept())
    pg.locator('#pt-grid .pt-cell button').click()
    expect(pg.locator('#pt-error')).to_have_text('Удалено')
    pg.keyboard.press('Escape')
    print('PASS: icon geometry 4 protocols, 3 artwork sources, 5 widths (60 checks), offline styling, AWG rate-row click',flush=True)
