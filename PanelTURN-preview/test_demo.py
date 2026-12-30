from pathlib import Path
from playwright.sync_api import sync_playwright
with sync_playwright() as pw:
 b=pw.chromium.launch(channel='chrome',headless=True)
 errors=[]
 for w in [390,1360]:
  pg=b.new_page(viewport=dict(width=w,height=970 if w>800 else 844))
  pg.set_default_timeout(1200)
  pg.on('pageerror',lambda e: errors.append(str(e)))
  pg.goto(Path(__file__).resolve().with_name('PanelTURN-Demo.html').as_uri())
  def click(x):
   if errors: raise Exception(errors)
   pg.locator(('dialog[open] ' if pg.locator('dialog[open]').count() else '')+'[data-a="'+x+'"]:visible').first.click()
  def go(i):
   if i>=4:click('menu')
   click('go:'+str(i))
  def submit(k):pg.locator('form[data-demo="'+k+'"] button.primary').click()
  def client():
   if w<800:click('client:1')
  def run(*xs):
   for x in xs:
    if x=='client':client()
    elif x.startswith('+'):submit(x[1:])
    elif x.startswith('@'):go(int(x[1:]))
    elif x.startswith('!'):pg.locator(x[1:]).first.click()
    else:click(x)
  try:
   run('monitor','load:2','next','close','client','link')
   pg.select_option('[name=format]','2')
   run('download','close','client','check','+ip','close','speed:1','preset:5','!#speedForm .primary','tab:2','rollback','confirmDemo','geo')
   for j in [0,1,2,3]:
    go(j);click('new');pg.fill('[name=name]','Тест');run('!#clientForm .primary')
    if w<800:click('close')
    if j==0:run('tab:1','ack','tab:2','+rules')
    if j==1:
     run('tab:2');pg.select_option('[name=cover]','1');run('+hy','confirmDemo')
    if j==2:run('client','rotate','confirmDemo','close')
    if j==3:run('client','extend','+extend','client','unbind','confirmDemo','tab:2','+split')
   run('@4','failure','failure','toggleDNS','confirmDemo','!details:nth-of-type(1)>summary','+address')
   pg.get_by_text('2. Данные RU и ответ установщика').click()
   run('+pair','testExit','toggleExit','confirmDemo','@5','connectDrive','+connect','saveCopy','restore:0','yes:restore:0','@6','+migrate','confirmDemo','+migrate','confirmDemo','@7','account','+account','password:0','+password','register','@8','prepare','+draft','recovery','![name=saved]','+newFeed','invite','![name=failure]','+issue','retry','reveal:0','clearCodes','invite','manual','+manual','+issue','@9','install','![name=fail]','+upgrade','menu','logout','setup','+owner','+factor','loginDemo')
   pg.get_by_text('0.8.1 · Ошибка · откат',exact=False).wait_for(timeout=9000)
   assert pg.evaluate('S.failed&&S.version==="0.8.0"')
   run('install','+upgrade')
   pg.get_by_text('Установлена последняя демоверсия.').wait_for(timeout=9000)
   assert not errors,errors
   print('pass',w,errors)
  except Exception as e:
   print(w,errors,str(e)[:800],pg.locator('body').inner_text()[-430:]);raise
  pg.close()
 b.close()
