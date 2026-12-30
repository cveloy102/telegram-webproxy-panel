'use strict';
PanelView.define('devices',function({document,fetch,MutationObserver,setTimeout}){

 const $=s=>document.querySelector(s);
 const protocol=({'/control/telegram':'tg','/control/amnezia':'awg','/control/hysteria':'hy2','/control/qwdtt':'qwdtt'})[location.pathname];
 const users=$('#users'), detail=$('#detail'), pack=$('#pt-pack'), error=$('#pt-error');
 const url='/control/api/device-icons', csrf=$('meta[name=csrf]').content;
 const show=$('#pt-show'), save=$('#pt-save'), upload=$('#pt-upload'), files=$('#pt-files'), model=$('#pt-device');
 let catalogue=null, target=null, pick='', expected=null, busy=false, generation=0;
 let keyboard=false, opener=null, focusedAssignment=null;
 const visible=el=>el?.isConnected&&!el.closest('dialog:not([open])')&&el.getClientRects().length>0;
 // Periodic protocol renders recreate the card. Remember only an actual
 // keyboard-focused assignment, never a mouse selection or a different profile.
 document.addEventListener('keydown',()=>{keyboard=true},true);
 document.addEventListener('pointerdown',()=>{keyboard=false;focusedAssignment=null},true);
 document.addEventListener('focusin',e=>{
  if(keyboard&&e.target.matches?.('.pt-assign'))focusedAssignment=e.target;
  else if(e.target!==document.body)focusedAssignment=null
 },true);
 try{show.checked=localStorage.getItem('pt-devices')!=='off'}catch{}
 show.onchange=()=>{try{localStorage.setItem('pt-devices',show.checked?'on':'off')}catch{}decorate()};
 const key=id=>protocol+':'+id;
 const make=(tag,cls,text='')=>{
  const el=document.createElement(tag);el.className=cls;el.textContent=text;
  if(tag==='button')el.type='button';
  return el
 };
 // This neutral bundled illustration is a display fallback, not an assignment.
 // Read its bytes once per page (the authenticated catalogue is intentionally
 // no-store); polling reconstructs rows but should not redownload it each time.
 const defaultIcon='RJ-45';
 let defaultArtwork;
 function fallback(){
  if(!defaultArtwork)defaultArtwork=fetch(url+'/'+defaultIcon,{signal:AbortSignal.timeout(10000)}).then(async response=>{
   if(!response.ok)throw Error('default icon unavailable');
   const blob=await response.blob();
   return new Promise((ok,fail)=>{
    const reader=new FileReader();reader.onload=()=>ok(reader.result);reader.onerror=fail;
    reader.readAsDataURL(blob)
   })
  }).catch(reason=>{defaultArtwork=null;throw reason});
  return defaultArtwork
 }
 function image(id){
  const el=make('img','pt-image');
  el.dataset.ptArtwork=id;
  if(id===defaultIcon){
   el.alt='';el.loading='lazy';
   fallback().then(src=>{el.src=src}).catch(()=>{el.hidden=true});
   return el
  }
  el.alt='';el.loading='lazy';el.src=url+'/'+encodeURIComponent(id);
  el.onerror=()=>{el.hidden=true;if(el.parentElement)el.parentElement.title='Иконка недоступна'};
  return el
 }
 async function request(path='',body=null,type='application/json'){
  const opts={signal:AbortSignal.timeout(20000),cache:'no-store'};
  if(body)Object.assign(opts,{method:'POST',headers:{'X-CSRF-Token':csrf,'Content-Type':type},body});
  let response;
  try{response=await fetch(url+path,opts)}catch{throw Error('Нет ответа сервера. Проверьте подключение и повторите.')}
  const data=await response.json().catch(()=>null);
  if(!response.ok)throw Object.assign(Error(data?.error||(response.status===413?'Файл больше 2 МиБ':'Не удалось выполнить запрос')), {status:response.status});
  if(!data)throw Error('Некорректный ответ сервера');
  return data
 }
 async function refresh(){
  const rev=++generation,data=await request();
  if(rev!==generation)return false;
  if(!Array.isArray(data.icons)||!data.devices)throw Error('Не удалось получить библиотеку');
  catalogue=data;decorate();return true
 }
 function decorate(){
  if(!users||!protocol)return;
  for(const row of users.querySelectorAll('[data-user]')){
   const item=catalogue?.devices[key(row.dataset.user)], old=row.querySelector('.pt-image');
   const id=show.checked?(item?.icon||defaultIcon):'';
   if((old?.dataset.ptArtwork||'')!==id){old?.remove();if(id)row.prepend(image(id))}
   const model=row.querySelector('.pt-model');
   if((model?.textContent||'')!==(item?.device||'')){
    model?.remove();
    if(item?.device)row.querySelector('.fc-user-top')?.after(make('span','pt-model',item.device))
   }
  }
  const previous=detail.querySelector('.pt-assign');
  const id=detail.querySelector('[data-rm-detail]')?.dataset.rmDetail||users.querySelector('[aria-pressed=true]')?.dataset.user;
  const heading=detail.querySelector('h3');
  if(id&&show.checked&&heading){
   const profile=key(id),item=catalogue?.devices[profile];
   const same=previous?.dataset.ptProfile===profile;
   const b=same?previous:make('button','fc-button pt-assign');
   if(!same){previous?.remove();b.dataset.ptProfile=profile;heading.after(b)}
   const label=item?.device||'Выбрать иконку',icon=item?.icon||defaultIcon;
   if(b.dataset.ptLabel!==label||b.dataset.ptIcon!==icon){
    b.textContent=label;if(icon)b.prepend(image(icon));
    b.dataset.ptLabel=label;b.dataset.ptIcon=icon
   }
   b.onclick=e=>open(profile,e);
   if(focusedAssignment&&!focusedAssignment.isConnected){
    const sameProfile=focusedAssignment.dataset.ptProfile===profile;
    focusedAssignment=null;
    if(sameProfile&&keyboard&&!pack.open&&document.activeElement===document.body&&visible(b))b.focus({preventScroll:true})
   }
  }else{previous?.remove();focusedAssignment=null}
  users.dispatchEvent(new Event('pt-ready'))
 }
 if(users&&protocol){
  const observer=new MutationObserver(records=>{
   if(records.some(r=>[...r.addedNodes,...r.removedNodes].some(n=>!n.classList?.contains('pt-assign'))))decorate()
  });
  observer.observe(users,{childList:true});observer.observe(detail,{childList:true});
  refresh().catch(e=>{decorate();$('#pt-library').textContent='Иконки · повторить загрузку';$('#pt-library').title=e.message})
 }
 function setBusy(flag){
  busy=flag;
  pack.querySelectorAll('button,input,select').forEach(b=>b.disabled=flag)
 }
 pack.oncancel=e=>{if(busy)e.preventDefault()};
 pack.addEventListener('close',()=>{
  const origin=opener;opener=null;
  if(!origin||!keyboard||pack.open)return;
  // A library launched from the closed management menu returns to its visible
  // menu trigger. A profile picker returns to the current button for that ID.
  const button=origin.profile?detail?.querySelector('.pt-assign'):$('.pt-menu');
  if(!visible(button)||origin.profile&&button.dataset.ptProfile!==origin.profile)return;
  const active=document.activeElement;
  // Do not steal focus from another control or dialog opened in the meantime.
  if(active===button)return;
  if(active===document.body||active===origin.node||pack.contains(active)||
     origin.profile&&active?.classList.contains('pt-detail-close'))button.focus({preventScroll:true})
 });
 function grid(){
  const list=$('#pt-grid');list.replaceChildren();
  const q=$('#pt-search').value.toLowerCase().trim();
  const filter=$('#pt-kind').value;
  const items=catalogue.icons.filter(i=>i.name.toLowerCase().includes(q)&&(!filter||(filter==='custom')===!i.stock));
  if(target&&!q)items.unshift({id:'',name:'По умолчанию · RJ-45',stock:true});
  for(const item of items){
   const cell=make('div','pt-cell'),b=make(target?'button':'div','pt-tile');
   b.append(image(item.id||defaultIcon));
   b.append(make('span','',item.name));cell.append(b);
   if(target){
    b.setAttribute('aria-pressed',String(item.id===pick));
    b.onclick=()=>{pick=item.id;list.querySelector('[aria-pressed=true]')?.setAttribute('aria-pressed','false');b.setAttribute('aria-pressed','true')}
   }else if(!item.stock){
    const remove=make('button','fc-button','Удалить');
    remove.onclick=()=>{if(confirm('Удалить «'+item.name+'»? Привязок к устройствам сейчас: '+item.uses+'.'))commit({remove:item.id,expected:item.remove_revision})};
    cell.append(remove)
   }
   list.append(cell)
  }
  if(!items.length)list.textContent='Нет совпадений'
 }
 function sync(){
  const current=catalogue.devices[target];
  pick=current?.icon||'';expected=current?.revision??null;model.value=current?.device||'';
  grid()
 }
 async function open(id,event){
  opener={profile:id,node:event?.currentTarget};
  if(event?.detail===0)keyboard=true;
  target=id;save.hidden=$('#pt-device-label').hidden=!id;
  $('#pt-title').textContent=id?'Устройство · '+id:'Иконки устройств';
  $('#pt-grid').replaceChildren();model.value='';$('#pt-search').value=$('#pt-kind').value='';
  error.textContent='Загрузка…';pack.showModal();setBusy(true);
  try{await refresh();sync();error.textContent='';$('#pt-library').textContent='Иконки устройств'}
  catch(e){error.textContent=e.message}
  finally{setBusy(false);if(!$('#pt-grid').childElementCount&&target)save.disabled=true}
 }
 async function commit(payload){
  if(busy)return;
  setBusy(true);error.textContent='Сохранение…';
  let written=false;
  try{
   const result=await request('',JSON.stringify(payload));
   if(!result.ok)throw Error('Сервер не подтвердил операцию');
   written=true;await refresh();sync();
   if(target)pack.close();else error.textContent='Удалено'
  }catch(e){
   if(e.status===409){
    try{await refresh();sync()}catch{error.textContent='Конфликт. Откройте библиотеку заново.';return}
   }
   error.textContent=written?'Запись принята, но не удалось перечитать результат. Откройте карточку заново.':e.message
  }finally{setBusy(false)}
 }
 save.onclick=()=>{
  const old=catalogue.devices[target],patch={};
  if((old?.icon||'')!==pick)patch.icon=pick;
  if((old?.device||'')!==model.value.trim())patch.device=model.value.trim();
  if(Object.keys(patch).length)commit({profile:target,patch,expected});else pack.close()
 };
 $('#pt-library').onclick=e=>{$('#pt-menu').close();open(null,e)};
 $('#pt-search').oninput=$('#pt-kind').onchange=grid;
 $('#pt-copy').onclick=async()=>{
  const text=$('#pt-prompt');
  try{await navigator.clipboard.writeText(text.value);error.textContent='Промпт скопирован'}
  catch{text.select();error.textContent='Нажмите Ctrl+C для копирования'}
 };
 upload.onclick=()=>files.click();
 async function add(batch){
  if(busy||!batch.length)return;
  setBusy(true);const errors=[];let last;
  try{
   for(const f of batch){
    error.textContent='Загрузка '+f.name;
    try{
     if(f.size>2097152)throw Error('Размер больше 2 МиБ');
     const name=f.name.replace(/\.[^.]*$/,'').slice(0,80);
     const result=await request('/upload?name='+encodeURIComponent(name),f,/\.ico$/i.test(f.name)?'image/x-icon':f.type);
     last=result.id
    }catch(e){errors.push(f.name+' — '+e.message)}
   }
   await refresh();
   if(last&&target)pick=last;
   $('#pt-search').value=$('#pt-kind').value='';grid();
   error.textContent=errors.join(' · ')||'Библиотека обновлена'
  }catch(e){error.textContent=e.message}finally{files.value='';setBusy(false)}
 }
 files.onchange=()=>add([...files.files]);
 pack.ondragover=e=>e.preventDefault();
 pack.ondrop=e=>{e.preventDefault();add([...e.dataTransfer.files])}
});
