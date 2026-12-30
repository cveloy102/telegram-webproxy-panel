'use strict';
PanelView.define('presentation',function({document,MutationObserver,matchMedia}){
// Presentation only: keep the original controls, Flask routes and polling handlers.


 const $=s=>document.querySelector(s), mobile=matchMedia('(max-width:800px)');
 const menu=$('.pt-menu'),header=$('.fc-header'),logout=$('.fc-logout'),nav=$('.fc-navigation'),menuBox=$('#pt-menu');
 if(!menu||!header||!logout||!nav||!menuBox)return;
 const sync=()=>{
   if(mobile.matches){header.append(menu);menuBox.append(logout)}
   else{nav.insertBefore(menu,menuBox);header.append(logout)}
 };
 sync();mobile.addEventListener('change',sync);
 const users=$('#users'),detail=$('#detail'),grid=users?.closest('.fc-grid');
 if(!users||!detail||!grid)return;
 // On smaller screens the detailed, live card is opened on request. The original
 // element moves, so timers, icon bindings, controls and nested dialogs still work.
 const drawer=document.createElement('dialog'),close=document.createElement('button');
 drawer.className='pt-detail-view';drawer.setAttribute('aria-label',detail.getAttribute('aria-label')||'Карточка');
 close.type='button';close.className='fc-button pt-detail-close';close.textContent='← К списку';
 drawer.append(close);grid.after(drawer);
 const placeholder=document.createComment('panelturn-selected-detail');detail.before(placeholder);
 let ownerId='';
 close.onclick=()=>drawer.close();
 drawer.addEventListener('close',()=>{
    placeholder.after(detail);grid.classList.remove('rm-focused');
    if(mobile.matches&&ownerId)Array.from(users.querySelectorAll('button[data-user]')).find(el=>el.dataset.user===ownerId)?.focus({preventScroll:true});
 });
 users.addEventListener('click',ev=>{
   const row=ev.target.closest('button[data-user]');
   if(!row||!mobile.matches||drawer.open)return;
   ownerId=row.dataset.user;drawer.append(detail);drawer.showModal();close.focus();
 });
 mobile.addEventListener('change',()=>{if(!mobile.matches&&drawer.open)drawer.close()});
 const tabs=$('.fc-nav'), main=$('.fc-main');
 if(tabs&&main){
   const parts=Array.from(main.querySelectorAll('[data-page]'));
   function place(){
     const live=parts.find(el=>!el.hidden);
     const anchor=live?.querySelector('.fc-stats,.fc-heading');
     // A section heading precedes the stats; prefer stats when the page has one.
     const after=live?.querySelector('.fc-stats')||anchor;
     if(after&&after.nextElementSibling!==tabs)after.after(tabs);
   }
   for(const el of parts)new MutationObserver(place).observe(el,{attributes:true,attributeFilter:['hidden']});
   place();
 }
 // AWG and qWDTT already have separate live sections. Reveal only the selected
 // section without changing backend-owned [hidden] flags (e.g. unavailable routes).
 const routing=$('#routing-panel');
 if(!routing)return;
 const buttonBar=document.createElement('nav');buttonBar.className='fc-nav pt-sections';buttonBar.setAttribute('aria-label','Разделы протокола');
 const q=location.pathname.endsWith('/qwdtt'),events=$('#events')?.closest('section');
 const items=[[grid,q?'Профили':'Ключи']];
 if(events)items.push([events,'События']);
 const routingSlot=document.createElement('div');routingSlot.className='pt-routing-slot';routing.before(routingSlot);routingSlot.append(routing);items.push([routingSlot,q?'Выход':'Маршруты']);
 const notice=document.createElement('p');notice.className='fc-muted pt-route-unavailable';notice.textContent='Сервер не предоставил данные о маршрутах.';routingSlot.append(notice);
 const desc=main.querySelector('.pt-about');
 if(desc)routingSlot.append(desc);
 const select=i=>{
   items.forEach(([target],j)=>{target.hidden=i!==j;buttonBar.children[j].setAttribute('aria-pressed',String(i===j));});
 };
 for(let i=0;i<items.length;i++){
   const btn=document.createElement('button');btn.type='button';btn.className='fc-button';btn.textContent=items[i][1];btn.onclick=()=>select(i);buttonBar.append(btn);
 }
 main.querySelector('.fc-stats')?.after(buttonBar);select(0);
});
