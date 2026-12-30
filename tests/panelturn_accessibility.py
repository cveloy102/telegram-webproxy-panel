"""Focused real-browser visual a11y regression: management heading and placeholder contrast."""
from contextlib import ExitStack
from pathlib import Path
import tempfile
from playwright.sync_api import expect
import browser_panelturn as browser_suite


class Complete(Exception):
    pass


def inspect(pg,base):
    problems=[]
    ratios=[]
    headings=[]
    for theme in ('dark','light'):
        for width in (1440,390,320):
            pg.set_viewport_size(dict(width=width,height=950 if width>720 else 844))
            pg.goto(base+'cascade')
            if pg.locator('html').get_attribute('data-theme')!=theme:
                pg.locator('.pt-theme').click()
                expect(pg.locator('html')).to_have_attribute('data-theme',theme)
            def geometry():
                return pg.evaluate("""()=>{
                  const main=document.querySelector('.fc-main'),box=main.querySelector('.fc-heading'),
                        label=box.querySelector('.fc-label'),title=box.querySelector('h2');
                  const m=main.getBoundingClientRect(), l=label.getBoundingClientRect(),h=title.getBoundingClientRect();
                  return {labelX:Math.round(l.left-m.left),titleX:Math.round(h.left-m.left),
                     labelY:Math.round(l.top-m.top),titleY:Math.round(h.top-m.top)}
                }""")
            reference=geometry()
            pg.goto(base+'buferturn');actual=geometry()
            headings.append((theme,width,reference,actual))
            if abs(reference['titleX']-actual['titleX'])>1 or abs(reference['titleY']-actual['titleY'])>1 or abs(actual['labelX']-actual['titleX'])>1 or actual['titleY']<=actual['labelY']:
                problems.append(('management heading alignment',theme,width,reference,actual))
            def contrast(selector,label):
                el=pg.locator(selector).first
                expect(el).to_be_visible()
                reported=el.evaluate("""e=>{
                  const parse=s=>{const x=s.match(/^rgba?\\(([^)]+)\\)$/);if(!x)throw Error('non-rgb '+s);
                     const p=x[1].split(/[,\\s/]+/).filter(Boolean).map(Number);return [p[0],p[1],p[2],p[3]??1]};
                  const blend=(below,above)=>{const a=above[3];return [0,1,2].map(i=>above[i]*a+below[i]*(1-a)).concat(1)};
                  let bg=[255,255,255,1],stack=[];for(let n=e;n;n=n.parentElement)stack.unshift(n);
                  for(let n of stack)bg=blend(bg,parse(getComputedStyle(n).backgroundColor));
                  const s=getComputedStyle(e,'::placeholder'),color=parse(s.color);color[3]*=Number(s.opacity);
                  const f=blend(bg,color),linear=x=>(x/=255)<=.04045?x/12.92:((x+.055)/1.055)**2.4;
                  const lum=x=>.2126*linear(x[0])+.7152*linear(x[1])+.0722*linear(x[2]);
                  const a=lum(f),b=lum(bg);
                  return {fg:s.color,opacity:s.opacity,bg:bg.slice(0,3).map(Math.round),ratio:(Math.max(a,b)+.05)/(Math.min(a,b)+.05)}
                }""")
                ratios.append((theme,width,label,reported))
                if reported['ratio']<4.5:
                    problems.append(('placeholder contrast',theme,width,label,reported))
            pg.goto(base+'amnezia')
            expect(pg.locator('#new')).to_be_enabled()
            contrast('.pt-filter input[placeholder]','profile search')
            # The picker is read-only here: test its own search without submitting.
            pg.click('.pt-menu');pg.locator('#pt-library').click()
            expect(pg.locator('#pt-search')).to_be_enabled()
            contrast('#pt-search','icon catalogue search')
            pg.keyboard.press('Escape');expect(pg.locator('#pt-pack')).to_be_hidden()
            pg.goto(base+'svalka')
            expect(pg.locator('#svalka-create input[name=email]')).to_be_visible()
            # Form readiness can be asynchronous; do not score disabled state.
            expect(pg.locator('#svalka-create button')).to_be_enabled()
            contrast('#svalka-create input[name=email]','Svalka email')
    for item in headings: print('HEADING',item,flush=True)
    for item in ratios: print('CONTRAST',item,flush=True)
    assert not problems,problems
    print('PASS BuferTURN management heading 6 theme/width cases and placeholder 18 contrast cases',flush=True)
    raise Complete()


if __name__=='__main__':
    browser_suite.controls=inspect
    with tempfile.TemporaryDirectory() as work,ExitStack() as stack:
        try: browser_suite.run(Path(work),stack)
        except Complete: pass
