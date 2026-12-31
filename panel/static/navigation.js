// Authenticated navigation between all ten application routes. Modified links,
// JS errors, upgrades and auth redirects keep the native server entry point.
(() => {
 'use strict';
 const routes=new Map([['/control/telegram','panel'],['/control/hysteria','hysteria'],
  ['/control/amnezia','amnezia'],['/control/qwdtt','qwdtt'],
  ['/control/cascade','cascade'],['/control/backups','backups'],
  ['/control/migration','migration'],['/control/updates','updates'],
  ['/control/svalka','svalka'],['/control/buferturn','buferturn']]);
 const routeStyle=new Map([['hysteria','hysteria'],['amnezia','hysteria'],['qwdtt','hysteria'],
  ['cascade','cascade'],['backups','backups'],['svalka','svalka'],['buferturn','buferturn']]);
 const styleNames=new Set(routeStyle.values());
 // Per-transition state, shared once with the relevant mounted module.
 const initialState=new Map([
  ['panel',['/control/api/state','#new']],['hysteria',['/control/api/hy2/state','#new']],
  ['amnezia',['/control/api/awg/state','#new']],['qwdtt',['/control/api/qwdtt/state','#new']],
  ['cascade',['/control/api/cascade/state','#cascade-config']],
  ['backups',['/control/api/backup/state','#backup-settings']],
  ['migration',['/control/api/migration/state','#migration-form']],
  ['updates',['/control/api/updates','#up-page']],
  ['svalka',['/control/api/svalka/state','#svalka-create']],
  ['buferturn',['/control/api/buferturn/state','#bt-issue']]
 ]);
 const common=['monitor','devices','presentation','updates','terminal'];
 const definitions=new Map(), loads=new Map();
 const build=document.querySelector('meta[name=pt-build]').content;
 const asset='/control/static/'+encodeURIComponent(build)+'/';
 // Only bundled, build-versioned artwork is retained across route changes.
 // A private upload is fetched no-store, decoded to a transient in-memory
 // data URL, and discarded when its route ends or its catalogue entry goes.
 const stockArtwork=new Map(), defaultIcon='RJ-45';
 function decodedArtwork(local,id,stock,signal){
   const map=stock?stockArtwork:local;
   if(map.has(id))return map.get(id);
   const item={image:null};
   const deadline=signal&&AbortSignal.any&&AbortSignal.timeout?AbortSignal.any([signal,AbortSignal.timeout(10000)]):signal;
   const src=stock?Promise.resolve(asset+'device-icons/'+encodeURIComponent(id)+'.ico'):
     window.fetch('/control/api/device-icons/'+encodeURIComponent(id),{cache:'no-store',credentials:'same-origin',signal:deadline})
      .then(async r=>{
       if(!r.ok)throw Error('artwork unavailable');
       const blob=await r.blob();
       return new Promise((ok,fail)=>{const reader=new FileReader();reader.onload=()=>ok(reader.result);reader.onerror=fail;reader.readAsDataURL(blob)});
      });
   item.ready=src.then(async url=>{
     if(!stock&&(signal?.aborted||map.get(id)!==item))throw new DOMException('Left screen','AbortError');
     const image=new Image();image.src=url;
     let timeout,abort;
     const limit=new Promise((_,reject)=>{
       function cancel(error){image.removeAttribute('src');reject(error)}
       timeout=setTimeout(()=>cancel(Error('Artwork decode timed out')),10000);
       if(!stock&&signal){
         abort=()=>cancel(new DOMException('Left screen','AbortError'));
         signal.addEventListener('abort',abort,{once:true});
         if(signal.aborted)abort();
       }
     });
     try{await Promise.race([image.decode(),limit])}
     finally{clearTimeout(timeout);if(abort)signal.removeEventListener('abort',abort)}
     if(!stock&&(signal?.aborted||map.get(id)!==item))throw new DOMException('Left screen','AbortError');
     item.image=image;return image
   }).catch(error=>{if(map.get(id)===item)map.delete(id);throw error});
   // The preload is optional, including on an aborted route.
   item.ready.catch(()=>{});
   map.set(id,item);
   return item
 }

 class RouteUnavailable extends Error {}
 const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
 function deadline(parent,ms){
   const controller=new AbortController(),abort=()=>controller.abort(parent.reason);
   parent.addEventListener('abort',abort,{once:true});if(parent.aborted)abort();
   const timer=setTimeout(()=>controller.abort(new DOMException('Read timed out','TimeoutError')),ms);
   return {signal:controller.signal,close(){clearTimeout(timer);parent.removeEventListener('abort',abort)}};
 }
 async function freshPage(url,ctrl){
   for(let attempt=0;attempt<2;attempt++){
     const bounded=deadline(ctrl.signal,4000);
     try{
       const r=await window.fetch(url,{headers:{Accept:'text/html'},cache:'no-store',credentials:'same-origin',signal:bounded.signal});
       if(r.redirected||r.status<500){
         // A redirect or unexpected auth/build response must follow the
         // native server route. Never reuse or fabricate owner content.
         const html=r.ok&&r.url===url.href&&r.headers.get('Content-Type')?.includes('text/html')?await r.text():null;
         return {r,html};
       }
       if(![500,502,503,504].includes(r.status))return {r,html:null};
     }catch(e){
       if(ctrl.signal.aborted)throw e;
       if(!(e instanceof TypeError)&&e.name!=='TimeoutError'&&!bounded.signal.aborted)throw e;
     }finally{bounded.close()}
     if(attempt===0)await pause(180);
     if(ctrl.signal.aborted)throw new DOMException('Left screen','AbortError');
   }
   throw new RouteUnavailable('Fresh page unavailable');
 }
 async function retryAsset(key,css,ctrl){
   for(let attempt=0;attempt<2;attempt++){
     try{return await load(key,css)}catch(e){
       if(ctrl.signal.aborted)throw e;
       if(attempt===0)await pause(180);
     }
   }
   throw new RouteUnavailable('Page asset unavailable');
 }
 function routeNotice(root){
   root.querySelector('.pt-nav-retry')?.remove();
   const note=document.createElement('p');note.className='pt-nav-retry';note.setAttribute('role','status');
   note.textContent='Не удалось открыть раздел. Текущая страница сохранена. Попробуйте ещё раз.';
   root.append(note);scope.setTimeout(()=>note.remove(),8000);
 }
 let scope, active=location.pathname, seq=0, inflight;
 let navIndex=0;
 const historyKey='panelturn-route-index';
 const setIndex=index=>history.replaceState({...history.state,[historyKey]:index},'',location.href);
 const clearPending=()=>{
   const r=currentRoot();r?.querySelector('.fc-navigation')?.removeAttribute('aria-busy');
   r?.querySelectorAll('.fc-protocol.pt-pending').forEach(el=>el.classList.remove('pt-pending'));
 };
 // A mounted route owns its DOM, events and polling. Late responses may only
 // touch its detached subtree, never a new profile with the same element IDs.
 function lifetime(root,prepared=new Map(),cancelPreparation=()=>{},artwork=new Map()){
  const stop=new AbortController(), timers=new Set(), intervals=new Set(), observers=[], cleanup=[], guards=[];
  const listen=(target,type,fn,opts={})=>target.addEventListener(type,fn,{
    ...(typeof opts==='boolean'?{capture:opts}:opts),signal:stop.signal
  });
  const doc={
   querySelector:s=>s.startsWith('meta[')?document.querySelector(s):root.querySelector(s),
   querySelectorAll:s=>root.querySelectorAll(s),getElementById:id=>root.querySelector('#'+CSS.escape(id)),
   createElement:t=>document.createElement(t),createComment:t=>document.createComment(t),
   addEventListener:(...args)=>listen(document,...args),get body(){return document.body},
   get activeElement(){return document.activeElement},get documentElement(){return document.documentElement},
   get hidden(){return document.hidden},get cookie(){return document.cookie},set cookie(v){document.cookie=v}
  };
  const ctx={
   root,document:doc,alive:()=>!stop.signal.aborted,
   onDispose(fn){cleanup.push(fn)}, navigationGuard(fn){guards.push(fn)},
   onWindow:(...args)=>listen(window,...args),
   edits:0, holds:0, hold(){ctx.holds++;let released=false;return ()=>{if(!released){released=true;ctx.holds--}}},
   leaveReason(){return guards.map(fn=>fn()).find(Boolean)||''},
   setInterval(fn,ms){if(stop.signal.aborted)return;const id=window.setInterval(fn,ms);intervals.add(id);return id},
   setTimeout(fn,ms){if(stop.signal.aborted)return;const id=window.setTimeout(()=>{timers.delete(id);fn()},ms);timers.add(id);return id},
   MutationObserver:class extends MutationObserver{constructor(fn){super(fn);observers.push(this)}},
   IntersectionObserver:typeof window.IntersectionObserver==='function'?class extends window.IntersectionObserver{constructor(fn,opts){super(fn,opts);observers.push(this)}}:null,
   matchMedia(query){const m=window.matchMedia(query);return {get matches(){return m.matches},
      addEventListener:(...args)=>listen(m,...args)}},
   fetch:(input,options={})=>{
    if(stop.signal.aborted)return Promise.reject(new DOMException('Left screen','AbortError'));
    const method=(options.method||'GET').toUpperCase(), writing=method!=='GET'&&method!=='HEAD';
    if(writing){ctx.writes++;ctx.revision++}
    if(!writing&&typeof input==='string'&&prepared.has(input)){
      const read=prepared.get(input);prepared.delete(input);
      return read.then(result=>{
       if(stop.signal.aborted)throw new DOMException('Left screen','AbortError');
       if(result.error)throw result.error;
       return result.response;
      });
    }
    const combined=options.signal&&AbortSignal.any?AbortSignal.any([options.signal,stop.signal]):options.signal||stop.signal;
    return window.fetch(input,{...options,signal:combined}).finally(()=>{if(writing)ctx.writes--});
   },
   artwork:(id,stock)=>decodedArtwork(artwork,id,stock,stop.signal),
   retainArtwork:ids=>{for(const id of artwork.keys())if(!ids.has(id))artwork.delete(id)},
   revision:0,writes:0,dispose(){artwork.clear();for(const fn of cleanup)try{fn()}catch{}stop.abort();cancelPreparation();prepared.clear();for(const t of timers)clearTimeout(t);
    for(const t of intervals)clearInterval(t);for(const ob of observers)ob.disconnect()}
  };
  listen(root,'input',()=>ctx.edits++);
  listen(root,'change',()=>ctx.edits++);
  listen(root,'click',e=>{if(e.target.closest?.('.fc-main button,.fc-main select,.fc-main input,.fc-main textarea'))ctx.edits++});
  ctx.motion=window.PanelMotion?.create(ctx);
  return ctx;
 }
 const currentRoot=()=>document.querySelector('#fsociety-preview>.fc');
 function mount(prepared,cancelPreparation,artwork){
  const root=currentRoot()||document;
  scope=lifetime(root,prepared,cancelPreparation,artwork);
  for(const name of new Set([routes.get(active),...common])){
   if(name&&definitions.has(name))definitions.get(name)(scope);
  }
 }
 window.PanelView={define(name,fn){definitions.set(name,fn)}};
 function load(key,css=false){
  if(!css&&definitions.has(key))return Promise.resolve();
  const url=asset+key+(css?'.css':'.js');
  if(loads.has(url))return loads.get(url);
  if(css&&Array.from(document.querySelectorAll('link[rel=stylesheet]')).some(el=>el.getAttribute('href')===url))return Promise.resolve();
  const el=document.createElement(css?'link':'script');
  if(css){el.rel='stylesheet';el.href=url;el.media='not all'}else{el.src=url;el.async=true}
  const job=new Promise((ok,fail)=>{
   let settled=false;
   const failed=()=>{if(settled)return;settled=true;clearTimeout(timer);el.remove();loads.delete(url);fail(Error('asset'))};
   const timer=setTimeout(failed,4000);
   el.onload=()=>{if(settled)return;settled=true;clearTimeout(timer);ok()};el.onerror=failed;
   if(css){const terminal=document.querySelector('link[href$="/terminal.css"]');document.head.insertBefore(el,terminal)}
   else document.head.append(el);
  });
  loads.set(url,job);return job;
 }
 function applyRouteStyle(key){
  for(const el of document.querySelectorAll('link[rel=stylesheet]')){
   const name=el.getAttribute('href')?.split('/').pop()?.replace(/\.css$/,'');
   if(styleNames.has(name))el.media=routeStyle.get(key)===name?'all':'not all';
  }
 }
 function restoreHistory(targetIndex){
  if(Number.isInteger(targetIndex)&&targetIndex!==navIndex)history.go(navIndex-targetIndex);
  else history.replaceState({...history.state,[historyKey]:navIndex},'',active);
 }
 function allowLeave(){
  if(scope.writes||scope.holds){alert('Дождитесь завершения операции перед переходом.');return false}
  const reason=scope.leaveReason()||(currentRoot()?.querySelector('dialog[open]:not(#pt-menu)')?'Есть открытое окно. Закрыть его и перейти в другой раздел?':'');
  return !reason||confirm(reason);
 }
 function prepare(key,root,ctrl){
   const reads=new Map(),artwork=new Map();
   const entry=initialState.get(key);
   if(!entry||!root.querySelector(entry[1]))return {reads,artwork,ready:Promise.resolve()};
   function read(path,timeout=15000){
    const signal=AbortSignal.any&&AbortSignal.timeout?AbortSignal.any([ctrl.signal,AbortSignal.timeout(timeout)]):ctrl.signal;
    // Keep the actual HTTP status and JSON parsing errors consumed by existing
    // API clients. This map belongs to exactly one navigation; its entries are
    // shared once with the mounted scope, then discarded.
    const job=window.fetch(path,{cache:'no-store',credentials:'same-origin',signal}).then(async response=>{
     let data,error;try{data=await response.json()}catch(e){error=e}
     response.json=()=>error?Promise.reject(error):Promise.resolve(data);
     return {response,data};
    }).catch(error=>({error}));
    reads.set(path,job);return job;
   }
   const state=read(entry[0],key==='buferturn'?9500:key==='updates'?12000:key==='svalka'?20000:15000);
   const chain=state.then(result=>{
    if(key==='amnezia'&&result.response?.ok&&result.data?.routing?.cascade_configured&&!ctrl.signal.aborted){
     return read('/control/api/cascade/state',2500);
    }
   });
   const icons=root.querySelector('#users')?read('/control/api/device-icons',20000):Promise.resolve();
   const prepareArtwork=Promise.all([state,icons]).then(async ([stateResult,iconResult])=>{
    let show=true;try{show=localStorage.getItem('pt-devices')!=='off'}catch{}
    if(!show||ctrl.signal.aborted||!stateResult.response?.ok||!iconResult?.response?.ok)return;
    const prefix=({panel:'tg',hysteria:'hy2',amnezia:'awg',qwdtt:'qwdtt'})[key];
    const data=iconResult.data,rows=stateResult.data?.users||stateResult.data?.profiles;
    if(!prefix||!Array.isArray(rows)||!Array.isArray(data?.icons)||!data.devices)return;
    const stock=new Set(data.icons.filter(i=>i.stock).map(i=>i.id));
    const visible=[...rows.slice(0,12),...rows.filter(u=>u.id==='default')];
    const ids=new Set(visible.map(u=>data.devices[prefix+':'+u.id]?.icon||defaultIcon));
    const jobs=[...ids].map(id=>decodedArtwork(artwork,id,stock.has(id)||id===defaultIcon,ctrl.signal).ready);
    // Limit additional visual warming; slow or failed images never pin a route.
    let timer;await Promise.race([Promise.allSettled(jobs),new Promise(ok=>timer=setTimeout(ok,700))]).finally(()=>clearTimeout(timer));
   }).catch(()=>{});

   // Slow or failing upstreams still open their standard error/loading UI
   // after a bounded wait. On timeout, mount reuses the pending reads.
   let timer;
   return {reads,artwork,ready:Promise.race([Promise.all([chain,icons,prepareArtwork]),new Promise(ok=>timer=setTimeout(ok,2000))])
     .finally(()=>clearTimeout(timer))};
 }
 async function go(url,pop=false,targetIndex=null){
  const id=++seq;inflight?.abort();
  if(!allowLeave()){
   clearPending();
   if(pop)restoreHistory(targetIndex);
   return;
  }
  scope.motion?.cancel();
  for(const dialog of currentRoot()?.querySelectorAll('dialog[open]:not(#pt-menu)')||[])dialog.close();
  const ctrl=new AbortController();inflight=ctrl;
  const root=currentRoot(), key=routes.get(url.pathname);
  const native=()=>pop?location.replace(url):location.assign(url);
  if(!root||!key||!routes.has(active)||!root.querySelector('.fc-protocol')){native();return}
  clearPending();root.querySelector('.pt-nav-retry')?.remove();root.querySelector('#pt-menu[open]')?.close();
  const sourceScope=scope, originalReason=scope.leaveReason(), editEpoch=scope.edits,previousRevision=scope.revision;
  root.querySelector('.fc-navigation')?.setAttribute('aria-busy','true');
  root.querySelector('.fc-protocol[href="'+url.pathname+'"]')?.classList.add('pt-pending');
  try{
   const [{r,html}]=await Promise.all([
    freshPage(url,ctrl),retryAsset(key,false,ctrl),
    ...(routeStyle.has(key)?[retryAsset(routeStyle.get(key),true,ctrl)]:[])
   ]);
   if(!r.ok||r.url!==url.href||!html)throw Error('fresh page required');
   const next=new DOMParser().parseFromString(html,'text/html'), incoming=next.querySelector('#fsociety-preview>.fc');
   const csrf=next.querySelector('meta[name=csrf]')?.content;
   if(!incoming?.querySelector('#rm-cluster')||!csrf||csrf!==document.querySelector('meta[name=csrf]')?.content||
      next.querySelector('meta[name=pt-build]')?.content!==build||!definitions.has(key))throw Error('owner or revision changed');
   if(id!==seq||ctrl.signal.aborted)return;
   const pending=prepare(key,incoming,ctrl);
   await pending.ready;
   if(id!==seq||ctrl.signal.aborted)return;
   // The old screen remains interactive while fresh HTML and modules arrive.
   // If work started or input changed while waiting, stay there; don't fall back
   // to a native load that would silently discard work or abort a mutation.
   const lateReason=scope.leaveReason();
   if(scope.revision!==previousRevision||scope.writes||scope.holds||root.querySelector('dialog[open]:not(#pt-menu)')||
      scope.edits!==editEpoch||(lateReason&&lateReason!==originalReason)){
    ctrl.abort();if(pop)restoreHistory(targetIndex);
    return;
   }
   root.querySelector('#pt-menu[open]')?.close();
   // Never execute script from fetched HTML. Only whitelisted local modules
   // above run. Keep the actual header node, including selected role and focus.
   incoming.querySelectorAll('script,link').forEach(el=>el.remove());
   root.querySelectorAll('link[rel=stylesheet]').forEach(el=>document.head.append(el));
   const header=root.querySelector('.fc-header'),logout=root.querySelector('.fc-logout');
   header.querySelector('.pt-menu')?.remove();if(logout)header.append(logout);
   const freshCluster=incoming.querySelector('#rm-cluster');
   header.querySelector('#rm-cluster').dataset.initial=freshCluster.dataset.initial;
   scope.dispose();
   applyRouteStyle(key);
   incoming.querySelector('.fc-header').replaceWith(header);
   root.replaceWith(incoming);
   if(!pop)history.pushState({[historyKey]:++navIndex},'',url);
   else if(Number.isInteger(targetIndex))navIndex=targetIndex;else setIndex(navIndex);
   const previous=active;
   document.title=next.title;active=url.pathname;
   mount(pending.reads,()=>ctrl.abort(),pending.artwork);
   const focus=incoming.querySelector('.fc-protocol[aria-current]')||incoming.querySelector('.fc-main h2');
   if(focus){if(focus.tagName==='H2')focus.tabIndex=-1;focus.focus({preventScroll:true})}
   window.scrollTo(0,0);
   scope.motion?.route(previous);
  }catch(e){if(id===seq&&!ctrl.signal.aborted){
   ctrl.abort();
   if(e?.message==='Сессия истекла')return; // terminal.js already selected the safe login URL.
   // A slow failing read must not discard edits or in-flight writes.
   if(scope===sourceScope&&(e instanceof RouteUnavailable||scope.writes||scope.holds||scope.revision!==previousRevision||scope.edits!==editEpoch)){
    if(pop)restoreHistory(targetIndex);
    if(e instanceof RouteUnavailable)routeNotice(root);
   }else native();
  }}
  finally{if(id===seq){inflight=null;clearPending()}}
 }
 document.addEventListener('DOMContentLoaded',()=>{
  mount();
  if(routes.has(active)&&currentRoot()?.querySelector('.fc-protocol')){setIndex(navIndex);scope.motion?.route()}
  document.addEventListener('click',e=>{
   const a=e.target.closest?.('#fsociety-preview>.fc a[href]');
   if(!a||e.defaultPrevented||e.button!==0||e.ctrlKey||e.shiftKey||e.metaKey||e.altKey||a.target||a.hasAttribute('download'))return;
   const url=new URL(a.href);
   if(url.origin!==location.origin||url.search||url.hash||!routes.has(url.pathname)||!routes.has(active)||!currentRoot()?.querySelector('.fc-protocol'))return;
   e.preventDefault();
   if(url.pathname!==active)void go(url);
   else{++seq;inflight?.abort();clearPending();currentRoot()?.querySelector('#pt-menu[open]')?.close()}
  });
  window.addEventListener('popstate',event=>{
   if(!routes.has(active)||!currentRoot()?.querySelector('.fc-protocol'))return;
   if(location.pathname!==active)void go(new URL(location.href),true,event.state?.[historyKey]);
   else{++seq;inflight?.abort();clearPending()}
  });
 });
})();
