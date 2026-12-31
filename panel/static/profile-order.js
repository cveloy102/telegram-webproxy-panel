'use strict';
// A fresh ordering belongs to one mounted protocol view, not to the polling clock.
// Capture the initial order; new keys append and deleted keys disappear. Soft
// navigation mounts a new view, which samples the current telemetry again.
globalThis.PanelProfiles = (() => {
 const byLabel=new Intl.Collator('ru',{numeric:true,sensitivity:'base'});
 const stamp=x=>Number.isFinite(Number(x))&&Number(x)>0?Number(x):0;
 function forView(){
  let ids=null;
  return function ordered(rows,status){
   const current=new Map(rows.map(x=>[x.id,x]));
   if(ids===null){
    const rank=x=>({id:x.id, live:status(x).startsWith('\u25cf'),
     last:Math.max(stamp(x.last),stamp(x.connected)),
     // qWDTT reports bound devices and traffic, not a last-seen timestamp.
     seen:(x.bound_devices>0||x.up_bytes>0||x.down_bytes>0),
     name:x.name??x.label??''});
    ids=rows.map(rank).sort((a,b)=>Number(b.live)-Number(a.live)
     || (!a.live && (b.last-a.last || Number(b.seen)-Number(a.seen)))
     || byLabel.compare(a.name,b.name) || (a.id<b.id?-1:a.id>b.id?1:0)).map(x=>x.id);
   }else{
    ids=ids.filter(id=>current.has(id));
    const known=new Set(ids);for(const x of rows)if(!known.has(x.id))ids.push(x.id);
   }
   return ids.map(id=>current.get(id))
  }
 }
 function draw(el,html){
  const active=el.ownerDocument?.activeElement, focused=active&&el.contains(active)?active.dataset?.user:null;
  el.innerHTML=html;
  if(focused)Array.from(el.querySelectorAll('button[data-user]')).find(e=>e.dataset.user===focused)?.focus({preventScroll:true});
 }
 return {forView,draw}
})();
