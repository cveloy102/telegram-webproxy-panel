// Decorative, route-owned motion. Never snapshot live/secret DOM or wait on animation.
(() => {
 'use strict';
 const ease='cubic-bezier(.2,.8,.2,1)', spring='cubic-bezier(.2,.85,.35,1.08)';
 window.PanelMotion={create(ctx){
  const root=ctx.root, media=ctx.matchMedia('(prefers-reduced-motion: reduce)');
  // Some controllers serialize SQLite booleans as 0/1. Reject unknown
  // values rather than turning a truthy string into a confirmed transition.
  const flag=v=>v===true||v===1?true:v===false||v===0?false:null;
  const q=s=>root.querySelector(s), rows=()=>Array.from(root.querySelectorAll('#users button[data-user]'));
  const animations=new Set(), ghosts=new Set();let serial=0, frame=0, cascadeDue=0, cascadeAnchor=null, closed=false;
  const enabled=()=>!closed&&ctx.alive()&&!media.matches&&!document.hidden;
  function cancel(keepCascade=false){
   serial++;if(keepCascade!==true){cascadeDue=0;cascadeAnchor=null}
   if(frame){cancelAnimationFrame(frame);frame=0}
   for(const a of animations)a.cancel();animations.clear();
   for(const g of ghosts)g.remove();ghosts.clear();
  }
  ctx.onDispose(()=>{closed=true;cancel()});
  media.addEventListener('change',cancel);
  ctx.onWindow('resize',cancel);
  // A filter change or scrolling invalidates recorded viewport geometry.
  ctx.onWindow('scroll',()=>cancel(true),{passive:true,capture:true});
  ctx.document.addEventListener('visibilitychange',()=>{if(document.hidden)cancel()});
  const filter=e=>{if(e.target.closest?.('.pt-filter'))cancel()};
  root.addEventListener('input',filter);root.addEventListener('change',filter);
  const rect=(el,partial=false)=>{
   if(!el?.isConnected||!el.getClientRects().length||el.closest('[hidden]'))return null;
   const r=el.getBoundingClientRect();
   if(r.width<2||r.height<2||r.left<0||r.right>innerWidth||r.bottom<=0||r.top>=innerHeight||(!partial&&(r.top<0||r.bottom>innerHeight)))return null;
   return {x:r.x,y:r.y,w:r.width,h:r.height};
  };
  // AWG artwork is absolutely positioned relative to its whole row. A transform
  // on the position:static inner button would become a new containing block
  // and split it from its speed footer. Move the composite as one unit.
  const card=row=>row?.closest('.pt-awg-row')||row;
  const cardRect=row=>rect(card(row),true);
  function animate(el,frames,duration,type,easing=ease,remove=false,delay=0){
   if(!enabled()||!el?.isConnected||typeof el.animate!=='function'){if(remove)el?.remove();return}
   // Named, scoped animations make the real browser QA assertions meaningful.
   let a;try{a=el.animate(frames,{duration,easing,delay,id:'pt-'+type})}catch{if(remove)el.remove();return}
   animations.add(a);
   a.finished.catch(()=>{}).finally(()=>{animations.delete(a);if(remove){ghosts.delete(el);el.remove()}});
  }
  function ghost(r,type){
   const el=document.createElement('div');el.className='pt-motion-ghost pt-motion-'+type;
   el.setAttribute('aria-hidden','true');el.inert=true;
   Object.assign(el.style,{left:r.x+'px',top:r.y+'px',width:r.w+'px',height:r.h+'px'});
   root.append(el);ghosts.add(el);return el;
  }
  const flare=(el,delay=0)=>animate(el,[{boxShadow:'inset 0 0 0 1px var(--accent)'},{boxShadow:'inset 0 0 0 2px var(--accent)',offset:.25},{boxShadow:'inset 0 0 0 0px transparent'}],165,'land',ease,false,delay);
  function begin(p,old,paused){
   cancel();
   if(!enabled()||!['create','delete','toggle','activate','deactivate','global'].includes(p.op))return null;
   const list=rows(),positions=new Map(list.map(el=>[el.dataset.user,cardRect(el)]).filter(([,r])=>r));
   const dialog=q('#dialog[open]'), source=rect(dialog?.querySelector('form button[type=submit],form button.fc-primary,.fc-primary'))||rect(dialog);
   return {seq:serial,at:performance.now(),op:p.op,id:p.id,name:typeof p.name==='string'?p.name.trim():null,group:p.group,
    enabled:flag(p.enabled),paused:flag(p.paused),oldPaused:flag(paused),ids:new Set((old||[]).map(x=>x.id)),
    old:flag((old||[]).find(x=>x.id===p.id)?.enabled),oldDeactivated:flag((old||[]).find(x=>x.id===p.id)?.is_deactivated),positions,source};
  }
  function finish(ticket,result,state){
   if(!ticket||ticket.seq!==serial||!enabled()||!state||!result||result.ok===false||result.notice)return;
   const next=state.users||state.profiles;
   if(!Array.isArray(next))return;
   const {op,id,positions}=ticket;
   let target=null;
   if(op==='create'){
    const exact=result.created_id||result.profile?.id;
    const matches=next.filter(x=>!ticket.ids.has(x.id)&&(exact?x.id===exact:
     (x.name??x.label)===ticket.name&&(ticket.group===undefined||(x.group??x.grp)===ticket.group)));
    if(matches.length!==1)return;
    target=matches[0].id;
   }else if(op==='delete'){
    if(!ticket.ids.has(id)||next.some(x=>x.id===id))return;
   }else if(op==='global'){
    if(ticket.paused===null||ticket.oldPaused===null||ticket.oldPaused===ticket.paused||flag(state.paused)!==ticket.paused)return;
   }else{
    const x=next.find(x=>x.id===id);if(!x)return;
    if(op==='toggle'&&(ticket.old===null||ticket.enabled===null||ticket.old===ticket.enabled||flag(x.enabled)!==ticket.enabled))return;
    if(op!=='toggle'&&(ticket.oldDeactivated===null||ticket.oldDeactivated===(op==='deactivate')||flag(x.is_deactivated)!==(op==='deactivate')))return;
    target=id;
   }
   // Filter/decoration MutationObservers run before this paint. No deferred
   // token survives failures or polling. Do not autoscroll to hidden profiles.
   frame=requestAnimationFrame(()=>{
    frame=0;if(!enabled()||ticket.seq!==serial)return;
    const list=rows();
    if(op==='delete'){
     const gone=positions.get(id);
     if(!gone||performance.now()-ticket.at>2500)return;
     const el=ghost(gone,'remove');
     animate(el,[{opacity:.7,transform:'scale(1)'},{opacity:0,transform:'scale(.88,.65)'}],150,'remove',ease,true);
     for(const row of list){
      const a=positions.get(row.dataset.user),b=cardRect(row);
      if(!a||!b||Math.abs(a.x-b.x)>.5||Math.abs(a.w-b.w)>.5||Math.abs(a.h-b.h)>2)continue;
      const dy=a.y-b.y;if(Math.abs(dy)>.5)animate(card(row),[{transform:'translateY('+dy+'px)'},{transform:'translateY(0)'}],210,'flip');
     }
    }else if(op==='create'){
     const row=list.find(el=>el.dataset.user===target),to=cardRect(row);
     if(!to)return;
     const from=ticket.source;
     if(!from||performance.now()-ticket.at>2500){flare(card(row));return}
     const el=ghost(to,'create'),sx=Math.min(.52,from.w/to.w),sy=Math.min(.62,from.h/to.h);
     const dx=from.x+from.w/2-(to.x+to.w/2),dy=from.y+from.h/2-(to.y+to.h/2);
     animate(el,[{transform:`translate(${dx}px,${dy}px) scale(${sx},${sy})`,opacity:.74},
       {transform:'translate(0,-2px) scale(1.015)',opacity:.80,offset:.77},
       {transform:'translate(0,0) scale(1)',opacity:0}],300,'create',spring,true);
     flare(card(row),195);
    }else{
     const row=list.find(el=>el.dataset.user===target);
     let el=op==='global'?q('#global'):card(row);
     if(op!=='global'&&!rect(el,true)&&q('#detail [data-rm-detail]')?.dataset.rmDetail===target)
       el=q('#detail :is([data-toggle],[data-op=toggle],[data-op=activate],[data-op=deactivate])');
     if(rect(el,true))animate(el,[{transform:'scale(1)'},{transform:'scale(.985)',offset:.38},{transform:'scale(1)'}],175,'toggle',spring);
    }
   });
  }
  function route(){
   const icon=q('.fc-protocol[aria-current] .pt-symbol');
   if(!rect(icon))return;
   animate(icon,[{transform:'scale(.76) translateY(2px)'},{transform:'scale(1.12)',offset:.64},{transform:'scale(1)'}],210,'protocol',spring);
   // Larger public emblem in an existing empty header gap; on a dense
   // mobile layout the selected tab itself supplies the motion instead.
   const header=rect(q('.fc-header')),credit=rect(q('.fc-credit')),monitor=rect(q('#rm-cluster'));
   const heading=q('.fc-heading'),title=rect(heading?.firstElementChild),actions=rect(heading?.querySelector('.fc-actions')),headingRect=rect(heading);
   let pos;
   if(header&&credit&&monitor&&monitor.x-credit.x-credit.w>=56)
     pos={x:(credit.x+credit.w+monitor.x-40)/2,y:header.y+(header.h-40)/2,w:40,h:40};
   else if(title&&headingRect&&(actions?.x??headingRect.x+headingRect.w)-title.x-title.w>=56)
     pos={x:title.x+title.w+12,y:headingRect.y+(headingRect.h-40)/2,w:40,h:40};
   if(!pos||pos.y<0||pos.y+40>innerHeight)return;
   const emblem=ghost(pos,'emblem');emblem.className='pt-motion-emblem';
   const svg=icon.cloneNode(true),renames=new Map();
   for(const node of svg.querySelectorAll('[id]')){renames.set(node.id,'pt-emblem-'+node.id);node.id=renames.get(node.id)}
   for(const node of svg.querySelectorAll('*'))for(const attr of ['href','clip-path']){
    const value=node.getAttribute(attr);if(!value)continue;
    for(const [old,id] of renames)if(value==='#'+old||value==='url(#'+old+')')node.setAttribute(attr,value.replace('#'+old,'#'+id))
   }
   emblem.append(svg);
   animate(emblem,[{opacity:0,transform:'scale(.72)'},{opacity:1,transform:'scale(1.03)',offset:.36},{opacity:1,transform:'scale(1)',offset:.66},{opacity:0,transform:'scale(.96)'}],330,'emblem',ease,true);
  }
  function dialog(el){
   if(!el?.open||el.querySelector('img.fc-qr,#qr'))return;
   animate(el,[{transform:'translateY(4px)'},{transform:'translateY(0)'}],145,'dialog');
  }
  function qr(el){
   if(!enabled()||!el)return;
   const draw=()=>{if(el.closest('dialog[open]')&&el.complete&&el.naturalWidth)animate(el,[{outline:'2px solid var(--accent)',outlineOffset:'2px'},{outline:'2px solid transparent',outlineOffset:'9px'}],210,'qr')};
   if(el.complete)draw();else el.addEventListener('load',draw,{once:true});
  }
  function copy(el){
   if(!el?.isConnected||!el.closest('dialog[open]'))return;
   el.classList.add('pt-copy-ok');
   animate(el,[{transform:'scale(.97)'},{transform:'scale(1.025)',offset:.58},{transform:'scale(1)'}],185,'copy',spring);
  }
  function switchUser(el){if(enabled())el?.classList.add('pt-user-switched')}
  function armCascade(state,trigger){if(enabled()&&state?.enabled&&state.last_check?.ok&&!state.error){cascadeDue=performance.now()+8000;cascadeAnchor=trigger}}
  function observeCascade(indicator){
   if(!cascadeDue)return;if(performance.now()>cascadeDue){cascadeDue=0;cascadeAnchor=null;return}
   if(indicator.state!=='healthy')return;
   cascadeDue=0;
   const anchor=cascadeAnchor;cascadeAnchor=null;
   let visibleLED=false;
   for(const el of root.querySelectorAll('[data-cascade-state=healthy] .pt-cascade-led')){
    if(rect(el)){visibleLED=true;animate(el,[{boxShadow:'0 0 0 0 var(--online)'},{boxShadow:'0 0 0 7px transparent'}],275,'cascade')}
   }
   const head=q('.fc-heading'),title=rect(head?.firstElementChild),area=rect(head),button=rect(anchor);
   if(!visibleLED&&button)animate(anchor,[{boxShadow:'inset 0 0 0 1px var(--online)'},{boxShadow:'inset 0 0 0 2px var(--online)',offset:.28},{boxShadow:'inset 0 0 0 0 transparent'}],275,'cascade');
   // The operator may have scrolled to the bottom action. Do not autoscroll
   // just to reveal an effect: place the tiny track at the visible action.
   let point;
   if(q('#cascade-state')&&title&&area&&area.x+area.w-title.x-title.w>=64)
    point={x:title.x+title.w+12,y:title.y+(title.h-18)/2,w:46,h:18};
   else if(button&&button.w>=60&&button.y+button.h+6<innerHeight)
    point={x:button.x+(button.w-46)/2,y:button.y+button.h-11,w:46,h:18};
   if(point){
    const signal=ghost(point,'signal');
    signal.className='pt-motion-signal';
    const bead=document.createElement('span');signal.append(bead);
    animate(bead,[{transform:'translateX(0)',opacity:0},{opacity:1,offset:.12},{transform:'translateX(36px)',opacity:1,offset:.86},{transform:'translateX(36px)',opacity:0}],270,'signal');
    animate(signal,[{opacity:0},{opacity:1,offset:.18},{opacity:1,offset:.78},{opacity:0}],300,'signal-track',ease,true);
   }
  }
  return {cancel,begin,finish,route,dialog,qr,copy,switchUser,armCascade,observeCascade};
 }};
})();
