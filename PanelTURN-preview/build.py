from pathlib import Path
import base64, hashlib, json
p=Path(__file__).parent
f=p/'PanelTURN-Demo.html'
s=(p/'demo.src.html').read_text('utf8')
s=s.replace('/*FEATURES*/',(p/'features.js').read_text('utf8'))
s=s.replace('/*THEME*/',(p/'theme.css').read_text('utf8')).replace('/*QR*/',(p/'sample.svg').read_text('utf8'))
devices=[]
keys={'iPhone_17_Pro_Max':'iphone','OnePlus_15_Sand_Storm':'oneplus','keenetic-ssd':'router'}
def category(name):
    if name in ('RJ-45','PanelTURN'):return 'Универсальные'
    for group,prefixes in [('Смартфоны',('iphone','poco','samsung','oneplus')),('Роутеры',('keenetic','netis','xiaomi_mi_router')),('Ноутбуки',('honor','macbook')),('Компьютеры',('gaming','hl100')),('Планшеты',('ipad',))]:
        if name.lower().startswith(prefixes):return group
    return 'Другие'
for file in sorted((p/'device-icons').glob('*.ico'),key=lambda f:(f.stem not in ("RJ-45","PanelTURN"),f.stem not in keys,f.name.lower())):
    raw=file.read_bytes()
    label='Keenetic + SSD' if file.stem=='keenetic-ssd' else file.stem.replace('_',' ')
    devices.append(dict(id=keys.get(file.stem,'stock-'+file.stem),name=label,group=category(file.stem),hash=hashlib.sha256(raw).hexdigest(),src='data:image/x-icon;base64,'+base64.b64encode(raw).decode()))
prompt=(p/'icon-prompt.txt').read_text('utf-8-sig')
s=s.replace('/*DEVICES*/',(p/'devices.js').read_text('utf8').replace('/*DEVICE_FILES*/',json.dumps(devices,ensure_ascii=False)).replace('/*ICON_PROMPT*/',json.dumps(prompt,ensure_ascii=False).replace('<',r'\u003c')))
s=s.replace('/*DEVICE_CSS*/',(p/'devices.css').read_text('utf8'))
assert not any(k in s for k in ['Р›РёРјРёС‚ С‚СЂР°С„РёРєР°','u.limit','/*THEME*/','/*QR*/'])
f.write_text(s,'utf8')
