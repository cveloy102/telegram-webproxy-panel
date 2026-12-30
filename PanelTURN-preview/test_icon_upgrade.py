import sys,tempfile,threading
from pathlib import Path
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright
d=Path(__file__).resolve().parent
sys.path.insert(0,str(d))
from icon_server import demo_app
with tempfile.TemporaryDirectory() as tmp,sync_playwright() as pw:
 data=Path(tmp)
 sample=data/'example.png'
 sample.write_bytes(bytes.fromhex('89504e470d0a1a0a0000000d4948445200000001000000010804000000b51c0c020000000b4944415478da6364f80f00010501012718e3660000000049454e44ae426082'))
 def start():
  srv=make_server('127.0.0.1',0,demo_app(data))
  threading.Thread(target=srv.serve_forever,daemon=True).start()
  return srv
 b=pw.chromium.launch(channel='chrome',headless=True)
 for i in [0,1,2]:
  pg=b.new_page(viewport=dict(width=390 if i==0 else 1360,height=900));pg.set_default_timeout(9000)
  pg.on('pageerror',lambda e: print(e))
  pg.add_init_script("Object.defineProperty(navigator,'clipboard',{value:{writeText:async t=>window.copied=t}})")
  if i:srv=start()
  if i==2:
   import base64,hashlib,json
   datafile=sample.read_bytes()
   extra=dict(id='stock-test',hash=hashlib.sha256(datafile).hexdigest(),name='Update copy',src='data:image/png;base64,'+base64.b64encode(datafile).decode())
   @srv.app.after_request
   def updated(res):
    if res.mimetype=='text/html':
     res.set_data(res.get_data(as_text=True).replace('const stockIcons=[','const stockIcons=['+json.dumps(extra)+',',1))
    return res
  pg.goto('http://127.0.0.1:'+str(srv.server_port) if i else (d/'PanelTURN-Demo.html').as_uri())
  def click(x):pg.locator('[data-a="'+x+'"]:visible').first.click()
  click('menu');click('pack')
  pg.locator('#packStorage').filter(has_text='хранятся').wait_for()
  pg.evaluate('Promise.all(Array.from(document.images,i=>i.decode()))')
  print(i,pg.inner_text('#packStorage'),pg.inner_text('#packCount'),pg.evaluate('library.size'))
  if i!=2:
   assert pg.evaluate('library.size')==len(list((d/'device-icons').glob('*.ico')))

   pg.locator('#promptHelp summary').click();click('copyPrompt')
   assert pg.evaluate('window.copied')==(d/'icon-prompt.txt').read_text('utf8')
   pg.locator('#promptHelp summary').click()
   pg.set_input_files('#packFiles',sample)
   pg.get_by_text('Добавлено: 1',exact=False).wait_for()
   pg.keyboard.press('Escape')
   if not i:click('client:1')
   click('devicePick');pg.locator('[data-a^="packItem:img-"]').first.click();click('packApply')
   pg.evaluate('saveQueue')
  else:
   assert pg.evaluate('library.size')==len(list((d/'device-icons').glob('*.ico')))+2 and pg.locator('.pack-tile').count()==len(list((d/'device-icons').glob('*.ico')))+1
   assert pg.evaluate('user().icon.startsWith("img-")')
   pg.select_option('#packFilter',label='Мои загрузки')
   assert pg.locator('.pack-tile').count()==1
  pg.close()
  if i:srv.shutdown();srv.server_close()
  if i==1:
   import sqlite3
   from contextlib import closing
   archive=d.parent/'panel/backup_archive.py'
   if not archive.exists():archive=d.parent/'source/panel/backup_archive.py'
   if archive.is_file():
    import runpy
    restored=data/'restored'
    restored.mkdir()
    import os
    old=Path.cwd()
    try:
     os.chdir(data)
     runpy.run_path(str(archive))['sqlite_snapshot']('panel.sqlite3',restored/'panel.sqlite3')
    finally:
     os.chdir(old)
    data=restored
   with closing(sqlite3.connect(data/'panel.sqlite3')) as db:
    assert db.execute('select data from device_uploads').fetchone()[0]==sample.read_bytes()
    assert db.execute('select count(*) from device_choices').fetchone()[0]==1
   assert demo_app(data/'other').test_client().get('/control/api/device-icons',base_url='http://127.0.0.1').status_code==403
 b.close()
