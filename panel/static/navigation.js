// Authenticated protocol-to-protocol navigation. Other routes, modified links,
// JS errors, upgrades and auth redirects keep the native server entry point.
(() => {
 'use strict';
 const routes=new Map([['/control/telegram','panel'],['/control/hysteria','hysteria'],
  ['/control/amnezia','amnezia'],['/control/qwdtt','qwdtt']]);
 const common=['monitor','devices','presentation','updates','terminal'];
 const definitions=new Map(), loads=new Map();
 const build=document.querySelector('meta[name=pt-build]').content;
 const asset='/control/static/'+encodeURIComponent(build)+'/';
 let scope, active=location.pathname, seq=0, inflight;
 // A mounted route owns its DOM, events and polling. Late responses may only
 // touch its detached subtree, never a new profile with the same element IDs.
 function lifetime(root){
  const stop=new AbortController(), timers=new Set(), intervals=new Set(), observers=[];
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
   setInterval(fn,ms){if(stop.signal.aborted)return;const id=window.setInterval(fn,ms);intervals.add(id);return id},
   setTimeout(fn,ms){if(stop.signal.aborted)return;const id=window.setTimeout(()=>{timers.delete(id);fn()},ms);timers.add(id);return id},
   MutationObserver:class extends MutationObserver{constructor(fn){super(fn);observers.push(this)}},
   matchMedia(query){const m=window.matchMedia(query);return {get matches(){return m.matches},
      addEventListener:(...args)=>listen(m,...args)}},
   fetch:(input,options={})=>{
    if(stop.signal.aborted)return Promise.reject(new DOMException('Left screen','AbortError'));
    const method=(options.method||'GET').toUpperCase(), writing=method!=='GET'&&method!=='HEAD';
    if(writing)ctx.writes++;
    const combined=options.signal&&AbortSignal.any?AbortSignal.any([options.signal,stop.signal]):options.signal||stop.signal;
    return window.fetch(input,{...options,signal:combined}).finally(()=>{if(writing)ctx.writes--});
   },
   writes:0,dispose(){stop.abort();for(const t of timers)clearTimeout(t);
    for(const t of intervals)clearInterval(t);for(const ob of observers)ob.disconnect()}
  };
  return ctx;
 }
 const currentRoot=()=>document.querySelector('#fsociety-preview>.fc');
 function mount(){
  const root=currentRoot()||document;
  scope=lifetime(root);
  for(const name of [routes.get(active),...common]){
   if(name&&definitions.has(name))definitions.get(name)(scope);
  }
 }
 window.PanelView={define(name,fn){definitions.set(name,fn)}};
 function load(key,css=false){
  if(!css&&definitions.has(key))return Promise.resolve();
  const url=asset+key+(css?'.css':'.js');
  if(css&&Array.from(document.querySelectorAll('link[rel=stylesheet]')).some(el=>el.getAttribute('href')===url))return Promise.resolve();
  if(loads.has(url))return loads.get(url);
  const el=document.createElement(css?'link':'script');
  if(css){el.rel='stylesheet';el.href=url}else{el.src=url;el.async=true}
  const job=new Promise((ok,fail)=>{
   el.onload=()=>ok();el.onerror=()=>{el.remove();loads.delete(url);fail(Error('asset'))};
   if(css){const terminal=document.querySelector('link[href$="/terminal.css"]');document.head.insertBefore(el,terminal)}
   else document.head.append(el);
  });
  loads.set(url,job);return job;
 }
 async function go(url,pop=false){
  const id=++seq;inflight?.abort();
  const ctrl=new AbortController();inflight=ctrl;
  const root=currentRoot(), key=routes.get(url.pathname);
  const native=()=>pop?location.replace(url):location.assign(url);
  if(!root||!key||!routes.has(active)||!root.querySelector('.fc-protocol')||scope.writes){native();return}
  root.querySelector('.fc-navigation')?.setAttribute('aria-busy','true');
  try{
   const [r]=await Promise.all([
    window.fetch(url,{headers:{Accept:'text/html'},cache:'no-store',credentials:'same-origin',signal:ctrl.signal}),
    load(key), ...(key==='panel'?[]:[load('hysteria',true)])
   ]);
   if(!r.ok||r.url!==url.href||!r.headers.get('Content-Type')?.includes('text/html'))throw Error('fresh page required');
   const next=new DOMParser().parseFromString(await r.text(),'text/html'), incoming=next.querySelector('#fsociety-preview>.fc');
   const csrf=next.querySelector('meta[name=csrf]')?.content;
   if(!incoming?.querySelector('#rm-cluster')||!csrf||csrf!==document.querySelector('meta[name=csrf]')?.content||
      next.querySelector('meta[name=pt-build]')?.content!==build||!definitions.has(key))throw Error('owner or revision changed');
   if(id!==seq||ctrl.signal.aborted)return;
   if(scope.writes||root.querySelector('dialog[open]'))throw Error('native navigation');
   // Never execute script from fetched HTML. Only whitelisted local modules
   // above run. Keep the actual header node, including selected role and focus.
   incoming.querySelectorAll('script,link').forEach(el=>el.remove());
   root.querySelectorAll('link[rel=stylesheet]').forEach(el=>document.head.append(el));
   const header=root.querySelector('.fc-header'),logout=root.querySelector('.fc-logout');
   header.querySelector('.pt-menu')?.remove();if(logout)header.append(logout);
   const freshCluster=incoming.querySelector('#rm-cluster');
   header.querySelector('#rm-cluster').dataset.initial=freshCluster.dataset.initial;
   scope.dispose();
   incoming.querySelector('.fc-header').replaceWith(header);
   root.replaceWith(incoming);
   if(!pop)history.pushState(null,'',url);
   document.title=next.title;active=url.pathname;
   mount();
   incoming.querySelector('.fc-protocol[aria-current]')?.focus({preventScroll:true});
   window.scrollTo(0,0);
  }catch(e){if(id===seq&&!ctrl.signal.aborted)native()}
  finally{if(id===seq){inflight=null;currentRoot()?.querySelector('.fc-navigation')?.removeAttribute('aria-busy')}}
 }
 document.addEventListener('DOMContentLoaded',()=>{
  mount();
  document.addEventListener('click',e=>{
   const a=e.target.closest?.('a.fc-protocol[href]');
   if(!a||e.defaultPrevented||e.button!==0||e.ctrlKey||e.shiftKey||e.metaKey||e.altKey||a.target||a.hasAttribute('download'))return;
   const url=new URL(a.href);
   if(url.origin!==location.origin||url.search||url.hash||!routes.has(url.pathname)||!routes.has(active)||!currentRoot()?.querySelector('.fc-protocol'))return;
   e.preventDefault();
   if(scope.writes)return; // Don't tear down a screen while a write is pending.
   if(url.pathname!==active)void go(url);
   else{++seq;inflight?.abort();currentRoot()?.querySelector('.fc-navigation')?.removeAttribute('aria-busy')}
  });
  window.addEventListener('popstate',()=>{
   if(!routes.has(active)||!currentRoot()?.querySelector('.fc-protocol'))return;
   if(location.pathname!==active)void go(new URL(location.href),true);
   else{++seq;inflight?.abort();currentRoot()?.querySelector('.fc-navigation')?.removeAttribute('aria-busy')}
  });
 });
})();
