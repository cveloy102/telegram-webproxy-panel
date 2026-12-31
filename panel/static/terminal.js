(() => {
 'use strict';
 const root=document.documentElement;
 const read=(key,fallback)=>{try{return localStorage.getItem('pt-'+key)||fallback}catch{return fallback}};
 const save=(key,value)=>{try{localStorage.setItem('pt-'+key,value)}catch{}};
 root.dataset.theme=read('theme','dark');
 root.dataset.icons=read('icons','color');
 // Install before any protocol script, including scripts loaded with defer.
 const send=window.fetch.bind(window);
 let expired=false;
 window.fetch=async (input,opts)=>{
  const response=await send(input,opts);
  if(response.status===401){
   // Several pollers may see the same expired session simultaneously. Only the
   // first may navigate; none of them may reach a legacy redirect handler.
   if(!expired){
    expired=true;
    sessionStorageSafe();
    location.replace('/control/?next='+encodeURIComponent(location.pathname));
   }
   throw Error('Сессия истекла');
  }
  return response
 };
 function sessionStorageSafe(){try{sessionStorage.setItem('pt-expired','1')}catch{}}
 PanelView.define('terminal',function({document,MutationObserver,setTimeout}){
  const $=s=>document.querySelector(s);
  document.querySelectorAll('.pt-theme').forEach(el=>el.onclick=()=>{
   root.dataset.theme=root.dataset.theme==='light'?'dark':'light';
   save('theme',root.dataset.theme)
  });
  const menu=$('#pt-menu');
  if(!menu){
   try{
    if(sessionStorage.getItem('pt-expired')){
     const p=document.createElement('p');p.role='alert';p.textContent='Сессия истекла. Войдите снова.';
     $('main')?.prepend(p);sessionStorage.removeItem('pt-expired')
    }
   }catch{}
   return
  }
  $('.pt-menu').onclick=()=>menu.showModal();
  $('#pt-icons').value=root.dataset.icons;
  $('#pt-icons').onchange=e=>{root.dataset.icons=e.target.value;save('icons',root.dataset.icons)};
  const users=$('#users');
  if(!users)return;
  const search=document.createElement('input');
  search.type='search';search.placeholder=location.pathname==='/control/amnezia'?'Имя, устройство или IP':
     location.pathname==='/control/qwdtt'?'Имя или устройство':'Имя, устройство или группа';
  search.setAttribute('aria-label','Поиск клиентов');
  const filter=document.createElement('select');filter.setAttribute('aria-label','Статус клиента');
  const options=[['all','Все'],['online','Онлайн'],['offline','Офлайн'],['paused','На паузе']];
  if(location.pathname!=='/control/telegram')options.push(['soon','До 7 дней']);
  options.forEach(([value,label])=>filter.add(new Option(label,value)));
  const bar=document.createElement('div');bar.className='pt-filter';bar.append(search,filter);
  const empty=document.createElement('p');empty.hidden=true;empty.textContent='Совпадений нет';empty.setAttribute('role','status');
  users.before(bar);users.after(empty);
  // Respect the actual status rendered by the protocol; a missing telemetry
  // sample, expired key or pending route is neither confirmed online nor offline.
  function status(el){
   const text=el.querySelector('.fc-status')?.textContent.trim()||'';
   if(text.startsWith('●'))return 'online';
   if(text.startsWith('○'))return 'offline';
   if(text.startsWith('Ⅱ')||text.startsWith('× Приостановлен')||text.startsWith('× Прокси на паузе'))return 'paused';
   return 'unknown'
  }
  function apply(event){
   const rows=Array.from(users.querySelectorAll('button[data-user]'));
   const created=event?.type==='pt-created'?rows.find(el=>el.dataset.user===event.detail):null;
   const identity=el=>[el.querySelector('.fc-user-name')?.textContent,el.querySelector('.pt-model')?.textContent,
    el.querySelector('.fc-user-sub')?.firstElementChild?.textContent].join(' ').toLocaleLowerCase('ru');
   const accepts=(el,now)=>{
    const expires=Number(el.dataset.ptExpires)||0;
    return filter.value==='all'||(filter.value==='soon'?expires>now&&expires<=now+7*86400:status(el)===filter.value);
   };
   // Relax only filters that would hide this confirmed creation.
   if(created){
    if(!identity(created).includes(search.value.trim().toLocaleLowerCase('ru')))search.value='';
    if(!accepts(created,Date.now()/1000))filter.value='all';
   }
   const term=search.value.trim().toLocaleLowerCase('ru'), now=Date.now()/1000;
   const matches=rows.filter(el=>{
    el.hidden=!identity(el).includes(term)||!accepts(el,now);
    return !el.hidden
   });
   empty.hidden=matches.length>0||rows.length===0;
   // Do not change the selected profile underneath an open editor, picker or
   // mobile detail dialog. Once it closes, match the first visible profile.
   const modal=document.querySelector('dialog[open]');
   const detail=$('#detail');if(detail&&!modal)detail.hidden=rows.length>0&&!matches.length;
   const selected=matches.find(el=>el.getAttribute('aria-pressed')==='true');
   const target=created||selected||matches[0];
   if(!modal&&target&&target!==selected){
    users.dispatchEvent(new CustomEvent('pt-filter-select',{detail:target.dataset.user}))
   }
  }
  users.addEventListener('pt-created',apply);
  search.oninput=filter.onchange=apply;
  new MutationObserver(apply).observe(users,{childList:true});
  document.addEventListener('close',()=>setTimeout(apply,0),true);
  users.addEventListener('pt-ready',apply);
  apply()
 })
})();
