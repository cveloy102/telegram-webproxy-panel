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
  if(response.status===401&&!expired){
   expired=true;
   sessionStorageSafe();
   location.replace('/control/');
   throw Error('Сессия истекла');
  }
  return response
 };
 function sessionStorageSafe(){try{sessionStorage.setItem('pt-expired','1')}catch{}}
 document.addEventListener('DOMContentLoaded',()=>{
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
  search.type='search';search.placeholder='Имя, группа или адрес';search.setAttribute('aria-label','Поиск клиентов');
  const filter=document.createElement('select');filter.setAttribute('aria-label','Статус клиента');
  ['Все','Онлайн','Остальные'].forEach((t,i)=>filter.add(new Option(t,i)));
  const bar=document.createElement('div');bar.className='pt-filter';bar.append(search,filter);
  const empty=document.createElement('p');empty.hidden=true;empty.textContent='Совпадений нет';
  users.before(bar);users.after(empty);
  function apply(){
   const term=search.value.trim().toLowerCase();
   let count=0;
   for(const el of users.querySelectorAll('[data-user]')){
    const off=!!el.querySelector('.fc-status.off');
    el.hidden=!el.textContent.toLowerCase().includes(term)||(filter.value==='1'&&off)||(filter.value==='2'&&!off);
    if(!el.hidden)count++
   }
   empty.hidden=count>0||!users.childElementCount
  }
  search.oninput=filter.onchange=apply;
  new MutationObserver(apply).observe(users,{childList:true});
  users.addEventListener('pt-ready',apply);
  apply()
 })
})();
