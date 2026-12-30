// Render embedded and personal files as images only, never as inline markup.
const serverKey=document.querySelector('meta[name=icon-server]')?.content;
async function iconAPI(items){
 const headers={'X-Preview':serverKey,'X-CSRF-Token':serverKey,'Content-Type':'application/json'};
 const opts={headers,cache:'no-store'};
 if(items){
  opts.method='POST';
  opts.body=JSON.stringify(await Promise.all(items.map(async item=>{
   if(!item.blob)return item;
   const data=await new Promise((ok,fail)=>{
    const reader=new FileReader();reader.onerror=fail;
    reader.onload=()=>ok(reader.result.split(',')[1]);reader.readAsDataURL(item.blob)
   });
   return {id:item.id,name:item.name,mime:item.blob.type,data}
  })))
 }
 const res=await fetch('/control/api/device-icons',opts);
 if(!res.ok)throw Error('Storage unavailable');
 if(items)return true;
 return (await res.json()).map(item=>item.data?{id:item.id,name:item.name,hash:item.hash,blob:new Blob([Uint8Array.from(atob(item.data),c=>c.charCodeAt(0))],{type:item.mime})}:item)
}
let saveQueue=Promise.resolve();
const stockIcons=/*DEVICE_FILES*/;
const iconPrompt=/*ICON_PROMPT*/;
function promptHelp(){
 return '<details id="promptHelp"><summary>Как создать иконку в этом стиле?</summary>'+
 '<p>Скопируйте промпт в нейросеть для генерации изображений. Замените <b>[ОБЪЕКТ]</b> названием устройства, например «ноутбук с серебристым корпусом».</p>'+
 '<p>Сохраните квадратный PNG с прозрачным фоном. Его можно загрузить сразу или преобразовать в ICO с размерами от 16 до 256 пикселей, как в этом наборе.</p>'+
 '<textarea id="promptText" readonly aria-label="Исходный промпт">'+esc(iconPrompt)+'</textarea>'+
 group(btn('copyPrompt','Скопировать промпт','primary'),'<small id="copyResult" role="status"></small>')+'</details>'
}
async function copyPrompt(){
 const msg=$('#copyResult');
 try{await navigator.clipboard.writeText(iconPrompt);msg.textContent='Скопировано'}catch{
  const area=$('#promptText');area.focus();area.select();
  msg.textContent=document.execCommand('copy')?'Скопировано':'Выделено. Нажмите Ctrl+C или «Копировать».'
 }
}
const iconPref='panelturn.demo.deviceIcons';
let showDevices=true;
try{showDevices=localStorage.getItem(iconPref)!=='off'}catch{}
function toggleDevices(){
 showDevices=!showDevices;
 try{localStorage.setItem(iconPref,showDevices?'on':'off')}catch{}

 if(page<4&&part===0)draw();
 box.close()
}
function iconSwitch(){
 return '<button type="button" class="device-switch" role="switch" aria-checked="'+showDevices+'" data-a="showDevices">Показывать иконки устройств<span aria-hidden="true"></span></button>'
}
const library=new Map(stockIcons.map(item=>[item.id,item]));
let iconDB,iconStorage='Открываем библиотеку…';
const assignments=new Map();
function readStore(db){
 return new Promise((ok,fail)=>{
  const req=db.transaction('icons').objectStore('icons').getAll();
  req.onsuccess=()=>ok(req.result);req.onerror=()=>fail(req.error)
 })
}
function storeChange(...items){
 if(serverKey){
  saveQueue=saveQueue.then(()=>iconAPI(items)).catch(()=>{
   iconStorage='Сервер не сохранил изменения. Проверьте подключение.';log(iconStorage);return false
  });
  return saveQueue
 }
 if(!iconDB)return Promise.resolve(false);
 return new Promise(resolve=>{
  try{
   const t=iconDB.transaction('icons','readwrite'),os=t.objectStore('icons');
   for(const item of items)item.remove?os.delete(item.id):os.put(item);
   t.oncomplete=()=>resolve(true);t.onabort=()=>resolve(false)
  }catch{resolve(false)}
 }).then(ok=>{if(!ok){iconStorage='Не удалось сохранить изменения. Они доступны только до закрытия страницы.';log(iconStorage)}return ok})
}
async function loadDevices(){
 try{
  const db=serverKey?null:await new Promise((yes,no)=>{
   const r=indexedDB.open('PanelTURN-DevicePack-v1',1);
   r.onupgradeneeded=()=>r.result.createObjectStore('icons',{keyPath:'id'});
   r.onsuccess=()=>yes(r.result);r.onerror=r.onblocked=()=>no(r.error)
  });
  const items=serverKey?await iconAPI():await readStore(db);
  for(const item of items){
   if(item.id.startsWith('client:'))assignments.set(item.id,item);
   else if(item.blob)library.set(item.id,{...item,src:URL.createObjectURL(item.blob)})
  }
  for(const l of lists)for(const u of l){
   const rec=assignments.get(u.storageKey);
   if(rec){u.icon=library.has(rec.icon)?rec.icon:'';u.device=rec.device}
  }
  iconDB=db;iconStorage=serverKey?'Личные загрузки хранятся на сервере демо.':'Личные загрузки хранятся в этом браузере.';
 }catch{iconStorage='Хранилище недоступно. Значки сохранятся только до закрытия страницы.'}
 if(page<4&&part===0&&$('#rows'))rows();
 if($('#packGrid'))showGrid();else if(location.hash==='#device-icons'&&!box.open)openPack('manage')
}
function saveDevice(u){
 if(!u.storageKey)return;
 const item={id:u.storageKey,icon:u.icon,device:u.device};
 assignments.set(item.id,item);storeChange(item)
}
function artwork(id){
 const icon=library.get(id);
 return icon?'<img class="device-image" src="'+esc(icon.src)+'" alt="'+esc(icon.name)+'" draggable="false">':'<span class="noicon" aria-hidden="true">∅</span>'
}
function deviceControl(u){
 if(!showDevices)return '';
 const title=library.get(u.icon)?.name||'Без значка';
 return '<button type="button" class="device-control '+(live(u)?'':'inactive')+'" data-a="devicePick" title="Выбрать значок устройства" aria-label="Значок устройства: '+esc(title)+'">'+artwork(u.icon)+'</button>'
}
function deviceField(u){
 if(!showDevices)return field('device','Устройство',u.device,'maxlength="32"');
 return '<div class="device-field"><div>'+field('device','Устройство',u.device,'maxlength="32"')+'</div><input type="hidden" name="icon" value="'+esc(u.icon||'')+'">'+btn('deviceForm',artwork(u.icon)+'<span>Выбрать</span>','device-select')+'</div>'
}
// A separate native dialog keeps unsaved fields and selection in the underlying form.
const packBox=document.createElement('dialog');packBox.id='devicePack';packBox.setAttribute('aria-labelledby','packTitle');document.body.append(packBox);
let pickMode='manage',pendingIcon='',linkedClient=null;
function openPack(mode){
 pickMode=mode;linkedClient=mode==='client'?user():null;
 pendingIcon=mode==='form'?$('#clientForm').elements.icon.value:linkedClient?.icon||'';
 const manager=mode==='manage';
 const same=[...library.values()].find(x=>x.blob&&x.hash===library.get(pendingIcon)?.hash);
 if(same)pendingIcon=same.id;
 packBox.classList.toggle('choosing',!manager);
 packBox.innerHTML='<div class="row"><span class="cap">PanelTURN / '+(manager?'Управление':'Устройство')+'</span>'+btn('packClose','×','icon')+'</div><h2 id="packTitle">'+(manager?'Иконки устройств':'Выберите иконку')+'</h2>'+
 '<div class="row pack-tools"><input id="packFind" placeholder="Поиск иконки" aria-label="Поиск иконки">'+btn('packLoad','+ Загрузить','primary')+'<input id="packFiles" type="file" hidden multiple></div>'+
 '<div id="dropzone">Перетащите файлы сюда. Подойдут ICO, PNG, WebP, SVG, JPG и другие изображения, которые открывает браузер.</div>'+promptHelp()+
 '<div class="row pack-filter"><select id="packFilter" aria-label="Категория иконок">'+['Все иконки','Мои загрузки',...new Set(stockIcons.map(it=>it.group))].map(x=>'<option>'+x+'</option>').join('')+'</select><small id="packCount"></small></div>'+
 '<div role="status" id="packNote"></div><div id="packGrid"></div><div class="pack-bottom"><small id="packStorage"></small>'+
 (manager?btn('packClose','Готово'):btn('packApply','Применить','primary'))+'</div>';
 showGrid();packBox.showModal();packBox.scrollTop=0;packBox.querySelector('button').focus()
}
function showGrid(){
 const list=$('#packGrid');if(!list)return;
 const manager=pickMode==='manage',term=$('#packFind').value.trim().toLowerCase();
 const filter=$('#packFilter').value;
 const personalHashes=new Set([...library.values()].filter(x=>x.blob).map(x=>x.hash));
 const found=[...library.values()].filter(x=>x.blob||!personalHashes.has(x.hash)).filter(item=>(filter==='Все иконки'||(item.blob?'Мои загрузки':item.group)===filter)&&item.name.toLowerCase().includes(term)).sort((a,b)=>Number(!!b.blob)-Number(!!a.blob));
 $('#packCount').textContent=found.length+' из '+new Set([...library.values()].map(x=>x.hash)).size;
 const tile=(id,name)=>'<div class="pack-cell">'+
 '<button type="button" class="pack-tile" data-a="packItem:'+id+'" aria-pressed="'+(pendingIcon===id)+'">'+artwork(id)+'<span>'+esc(name)+'</span></button>'+
 (manager?(library.get(id)?.blob?btn('packRemove:'+id,'Удалить','tiny flat red'):'<small>В наборе</small>'):'')+'</div>';
 list.innerHTML=(!manager&&!term&&filter==='Все иконки'?tile('','Без значка'):'')+found.map(x=>tile(x.id,x.name)).join('')+(!found.length?'<small>Ничего не найдено</small>':'');
 $('#packStorage').textContent=iconStorage;
}
function packApply(){
 if(pickMode==='form'){
  const f=$('#clientForm');
  const device=f.elements.device;
  if(pendingIcon&&library.get(pendingIcon)?.group!=='Универсальные'&&(!device.value.trim()||device.dataset.suggested===device.value||(!+f.dataset.edit&&device.value==='Телефон'&&!device.dataset.touched))){
   device.value=library.get(pendingIcon).name.slice(0,32);device.dataset.suggested=device.value
  }
  f.elements.icon.value=pendingIcon;
  f.querySelector('.device-select').innerHTML=artwork(pendingIcon)+'<span>Выбрать</span>'
 }else if(linkedClient){
  linkedClient.icon=pendingIcon;saveDevice(linkedClient);rows();
  if(box.open&&box.querySelector('.device-control'))box.querySelector('.device-control').outerHTML=deviceControl(linkedClient)
 }
 packBox.close()
}
function showIcon(id){
 const v=library.get(id);if(!v)return;
 $('#packNote').innerHTML='<div class="pack-preview">'+artwork(id)+'<div>'+esc(v.name)+'<br><small>'+lists.flat().filter(c=>c.icon===id).length+' профилей</small></div>'+btn('packHide','×','icon')+'</div>'
}
async function clearIcon(id){
 const v=library.get(id);if(!v?.blob)return;
 const changes=[{id,remove:true}];
 for(const item of assignments.values())if(item.icon===id)changes.push({...item,icon:''});
 if(!await storeChange(...changes)&&(serverKey||iconDB)){if($('#packNote'))$('#packNote').textContent='Не удалось удалить иконку. Повторите попытку.';return}
 for(const item of changes.slice(1))assignments.set(item.id,item);
 for(const l of lists)for(const c of l)if(c.icon===id)c.icon='';
 for(const copy of copies)if(copy.data)for(const c of copy.data.flat())if(c.icon===id)c.icon='';
 library.delete(id);URL.revokeObjectURL(v.src);
 if(page<4&&part===0)rows();
 showGrid();if($('#packNote'))$('#packNote').textContent='Иконка удалена из набора. Профили сохранены.'
}
async function importFiles(input){
 const files=Array.from(input);if(!files.length)return;
 const note=$('#packNote'),pick=pickMode;
 note.textContent='Проверяю изображения…';let last='',count=0,dups=0;const bad=[];
 for(const file of files){
  const src=URL.createObjectURL(file),img=new Image();
  try{
   img.src=src;await img.decode();
   if(!img.naturalWidth)throw Error();
   const bytes=new Uint8Array(await file.arrayBuffer());
   const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
   const exists=[...library.values()].find(x=>x.blob&&x.hash===hash)||stockIcons.find(x=>x.hash===hash);
   if(exists){last=exists.id;dups++;URL.revokeObjectURL(src);continue}
   const item={id:'img-'+hash,hash,name:file.name.replace(/\.[^.]*$/,'').replaceAll('_',' ')||file.name,blob:file};
   const saved=await storeChange(item);
   if(!saved&&serverKey){bad.push(file.name+' (не сохранено)');URL.revokeObjectURL(src);continue}
   library.set(item.id,{...item,src});last=item.id;count++
  }catch{bad.push(file.name);URL.revokeObjectURL(src)}
 }
 if(!note.isConnected||!packBox.open)return;
 $('#packFind').value='';$('#packFilter').selectedIndex=0;
 if(last&&pick!=='manage')pendingIcon=last;
 showGrid();note.textContent=['Добавлено: '+count,dups?'Уже в наборе: '+dups:'',bad.length?'Браузер не открыл: '+bad.join(', '):''].filter(Boolean).join(' · ');
}
packBox.addEventListener('click',e=>{
 const b=e.target.closest('button');if(!b)return;e.stopPropagation();
 const [op,id]=b.dataset.a.split(':');
 if(op==='copyPrompt')copyPrompt();
 if(op==='packClose')packBox.close();
 if(op==='packLoad')$('#packFiles').click();
 if(op==='packApply')packApply();
 if(op==='packItem'){
  if(pickMode==='manage'){showIcon(id);$('#packNote').scrollIntoView({block:'nearest'})}
  else{pendingIcon=id;for(const t of packBox.querySelectorAll('.pack-tile'))t.setAttribute('aria-pressed',String(t===b))}
 }
 if(op==='packRemove')$('#packNote').innerHTML='<div>Удалить «'+esc(library.get(id).name)+'» из набора и снять с устройств?'+group(btn('packDelete:'+id,'Удалить','red'),btn('packHide','Отмена'))+'</div>';
 if(op==='packRemove')$('#packNote').scrollIntoView({block:'nearest'});
 if(op==='packDelete')clearIcon(id);
 if(op==='packHide')$('#packNote').textContent='';
});
document.addEventListener('input',e=>{if(e.target.name==='device'){e.target.dataset.touched='yes';delete e.target.dataset.suggested}});
packBox.addEventListener('change',e=>{if(e.target.id==='packFilter')showGrid();if(e.target.id==='packFiles'){importFiles(e.target.files);e.target.value=''}});
packBox.addEventListener('input',e=>{if(e.target.id==='packFind')showGrid()});
packBox.addEventListener('dragover',e=>{e.preventDefault();packBox.classList.add('drag')});
packBox.addEventListener('dragleave',()=>packBox.classList.remove('drag'));
packBox.addEventListener('drop',e=>{e.preventDefault();packBox.classList.remove('drag');importFiles(e.dataTransfer.files)});
