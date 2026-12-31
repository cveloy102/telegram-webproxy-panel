// Route-owned motion and focus. Never snapshot live/secret DOM or delay a write.
(() => {
 'use strict';
 const ease='cubic-bezier(.18,.8,.22,1)', glide='cubic-bezier(.28,.05,.22,1)', spring='cubic-bezier(.18,.88,.32,1.12)';
 window.PanelMotion={create(ctx){
  const root=ctx.root, media=ctx.matchMedia('(prefers-reduced-motion: reduce)');
  // Some controllers serialize SQLite booleans as 0/1. Reject unknown
  // values rather than turning a truthy string into a confirmed transition.
  const flag=v=>v===true||v===1?true:v===false||v===0?false:null;
  const q=s=>root.querySelector(s), rows=()=>Array.from(root.querySelectorAll('#users button[data-user]'));
  const animations=new Set(), ghosts=new Set();let serial=0, frame=0, cascadeDue=0, cascadeAnchor=null, closed=false;
  const active=()=>!closed&&ctx.alive()&&!document.hidden;
  const enabled=()=>active()&&!media.matches;
  let followY=null;
  function cancel(keepCascade=false){
   followY=null;
   serial++;if(keepCascade!==true){cascadeDue=0;cascadeAnchor=null}
   if(frame){cancelAnimationFrame(frame);frame=0}
   for(const a of animations)a.cancel();animations.clear();
   for(const g of ghosts)g.remove();ghosts.clear();
  }
  ctx.onDispose(()=>{closed=true;cancel()});
  media.addEventListener('change',cancel);
  ctx.onWindow('resize',cancel);
  // A filter change or scrolling invalidates recorded viewport geometry.
  ctx.onWindow('scroll',e=>{
   if(e.target===document&&scrollY===followY)return;
   cancel(true);
  },{passive:true,capture:true});
  for(const event of ['pointerdown','wheel','keydown','touchstart']){
   ctx.onWindow(event,()=>{if(followY!==null)cancel(true)},{passive:true,capture:true});
  }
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
   const clean=()=>{if(remove){ghosts.delete(el);el.remove()}};
   if(!enabled()||!el?.isConnected||typeof el.animate!=='function'){clean();return}
   // Named, scoped animations make the real browser QA assertions meaningful.
   let a;try{a=el.animate(frames,{duration,easing,delay,fill:'backwards',id:'pt-'+type})}catch{clean();return}
   animations.add(a);
   a.finished.catch(()=>{}).finally(()=>{animations.delete(a);clean()});
  }
  function ghost(r,type){
   const el=document.createElement('div');el.className='pt-motion-ghost pt-motion-'+type;
   el.setAttribute('aria-hidden','true');el.inert=true;
   Object.assign(el.style,{left:r.x+'px',top:r.y+'px',width:r.w+'px',height:r.h+'px'});
   root.append(el);ghosts.add(el);return el;
  }
  // Travel along the bottom of the tabs or the left edge of the list.
  // Keeping the stroke in the gutter leaves every label readable in transit.
  function track(from,el,type){
   const to=rect(el,true);
   if(!from||!to)return;
   const across=type==='protocol';
   const marker=r=>across?{x:r.x+r.w/2,y:r.y+r.h-2}:{x:r.x-1,y:r.y+r.h/2};
   const a=marker(from),b=marker(to),dx=a.x-b.x,dy=a.y-b.y;
   if(Math.hypot(dx,dy)<1)return;
   const size=Math.min(48,(across?to.w:to.h)*.45);
   const edge=across?{x:b.x-size/2,y:b.y,w:size,h:3}:{x:b.x,y:b.y-size/2,w:3,h:size};
   const move=(t,k)=>`translate(${dx*t}px,${dy*t}px) scale${across?'X':'Y'}(${k})`;
   const ms=across?410:335;
   animate(el,[{borderColor:'var(--divider)'},{borderColor:'var(--divider)',offset:.52},
    {borderColor:'var(--accent)'}],ms,'border',glide);
   animate(ghost(edge,'track'),[
    {transform:move(1,.6)},{transform:move(.55,1.8),offset:.42},
    {transform:move(0,1),offset:.8},{transform:move(0,0)}],ms,type,glide,true);
  }
  function enter(el,type,x=0,y=12,delay=0){
   if(!el)return;
   animate(el,[{opacity:.35,transform:`translate(${x}px,${y}px)`},
    {opacity:1,transform:'translate(0,0)'}],320,type,ease,false,delay);
  }
  function reflow(list,positions){
   for(const row of list){
    const a=positions.get(row.dataset.user),b=a&&cardRect(row);
    if(!a||!b||Math.abs(a.x-b.x)>.5||Math.abs(a.w-b.w)>.5||Math.abs(a.h-b.h)>2)continue;
    const dy=a.y-b.y;
    if(Math.abs(dy)>.5)animate(card(row),[{transform:'translateY('+dy+'px)'},{transform:'translateY(0)'}],310,'flip',glide);
   }
  }
  function begin(p,old,paused){
   cancel();
   if(!active()||(media.matches&&p.op!=='create')||!['create','delete','toggle','activate','deactivate','global'].includes(p.op))return null;
   const positions=new Map();
   if(enabled()&&(p.op==='create'||p.op==='delete'))for(const el of rows()){
    const r=cardRect(el);if(r)positions.set(el.dataset.user,r);
   }
   return {seq:serial,at:performance.now(),op:p.op,id:p.id,name:typeof p.name==='string'?p.name.trim():null,group:p.group,
    enabled:flag(p.enabled),paused:flag(p.paused),oldPaused:flag(paused),ids:new Set((old||[]).map(x=>x.id)),
    old:flag((old||[]).find(x=>x.id===p.id)?.enabled),oldDeactivated:flag((old||[]).find(x=>x.id===p.id)?.is_deactivated),positions};
  }
  function revealCreated(target,ticket){
   const find=()=>rows().find(el=>el.dataset.user===target);
   const row=find(),el=card(row);
   if(!el?.getClientRects().length||q('dialog[open]'))return;
   const r=el.getBoundingClientRect(),start=scrollY;
   const visible=r.top>=0&&r.bottom<=innerHeight;
   const distance=r.top+(Math.min(r.height,innerHeight)-innerHeight)/2;
   const duration=media.matches?0:Math.min(440,230+Math.abs(distance)*.1);
   const began=performance.now();
   function show(){
    frame=0;followY=null;
    // A poll may have replaced the button during the scroll.
    const current=find(),item=card(current);
    if(!cardRect(current)||q('dialog[open]')||current.getAttribute('aria-pressed')!=='true')return;
    current.focus({preventScroll:true});
    if(!enabled())return;
    if(visible&&performance.now()-ticket.at<=2500)reflow(rows(),ticket.positions);
    animate(item,[{opacity:.3,transform:'translateY(-12px) scale(.97)',clipPath:'inset(0 0 78% round 15px)'},
     {opacity:1,transform:'translateY(0) scale(1)',clipPath:'inset(0 0 0 round 15px)'}],355,'create');
    animate(item,[{backgroundColor:'var(--tint-accent)',boxShadow:'inset 4px 0 var(--accent)'},
     {boxShadow:'inset 0 0 transparent'}],650,'land',ease,false,110);
   }
   if(visible){show();return}
   // Bound the trip even for a very long list. Only ignore our own scroll
   // events. Any user input, navigation or filter change cancels the trip.
   function step(now){
    const t=duration?Math.min(1,Math.max(0,(now-began)/duration)):1;
    window.scrollTo({top:start+distance*t*t*(3-2*t),behavior:'instant'});
    followY=scrollY;
    frame=requestAnimationFrame(t<1?step:show);
   }
   step(began);
  }
  function finish(ticket,result,state){
   if(!ticket||ticket.seq!==serial||!active()||!state||!result||result.ok===false||result.notice)return;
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
    if(!q('dialog[open]'))q('#users')?.dispatchEvent(new CustomEvent('pt-created',{detail:target}));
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
    frame=0;if(!active()||ticket.seq!==serial)return;
    if(op==='create'){revealCreated(target,ticket);return}
    if(!enabled())return;
    const list=rows();
    if(op==='delete'){
     const gone=positions.get(id);
     if(!gone||performance.now()-ticket.at>2500)return;
     animate(ghost(gone,'remove'),[{opacity:1,transform:'scale(1)'},
      {opacity:0,transform:'scale(.96,.04)'}],245,'remove',glide,true);
     reflow(list,positions);
    }else{
     const row=list.find(el=>el.dataset.user===target);
     let el=op==='global'?q('#global'):card(row);
     if(op!=='global'&&!rect(el,true)&&q('#detail [data-rm-detail]')?.dataset.rmDetail===target)
       el=q('#detail :is([data-toggle],[data-op=toggle],[data-op=activate],[data-op=deactivate])');
     if(!rect(el,true))return;
     const on=op==='global'?!ticket.paused:op==='toggle'?ticket.enabled:op==='activate';
     const color=on?'var(--online)':'var(--accent)';
     animate(el,[{boxShadow:`inset 4px 0 ${color}`},{boxShadow:'inset 0 0 transparent'}],580,'toggle');
     enter(el.querySelector('.fc-status'),'status',0,7);
    }
   });
  }
  function route(previous){
   if(!enabled())return;
   const current=q('.fc-protocol[aria-current]');
   // Measure both tabs in the incoming layout, including on Back/Forward.
   const prior=previous&&Array.from(root.querySelectorAll('.fc-protocol')).find(a=>a.pathname===previous);
   const from=rect(prior),to=rect(current);
   const direction=from&&to?Math.sign(to.x-from.x):0;
   if(from&&to)track(from,current,'protocol');
   else if(to)enter(current.querySelector('.pt-symbol')||current.querySelector('strong'),'protocol',0,6);
   const heading=q('.fc-heading h2');
   if(!heading)return;
   // Sweep the terminal cursor once across the title. No rewriting text,
   // synthetic typing, or layout changes for assistive technology.
   const box=rect(heading);
   if(box&&box.h<parseFloat(getComputedStyle(heading).lineHeight)*1.5){
    // Share a percentage coordinate system even if fonts or live data
    // change the title's width or position during the first paint.
    const cursor=document.createElement('span');
    cursor.className='pt-motion-cursor';cursor.setAttribute('aria-hidden','true');
    heading.append(cursor);ghosts.add(cursor);
    animate(cursor,[{backgroundPosition:'0% 0',opacity:1},
     {backgroundPosition:'100% 0',opacity:1,offset:.87},
     {backgroundPosition:'100% 0',opacity:0}],380,'cursor',glide,true);
    animate(heading,[{clipPath:'inset(-4px 100% -4px -4px)'},
     {clipPath:'inset(-4px 0% -4px -4px)',offset:.87},
     {clipPath:'inset(-4px)'}],380,'title',glide);
   }else if(box){
    // A fallback font can wrap a title just before the display font loads.
    // Keep its baseline fixed when switching back to a single line.
    animate(heading,[{opacity:.35},{opacity:1}],240,'title');
   }
   const stats=Array.from(q('.fc-stats')?.querySelectorAll('.fc-stat')||[]);
   if(direction<0)stats.reverse();
   stats.forEach((stat,i)=>enter(stat.querySelector('.fc-number'),'metric',0,7,40+i*45));
   enter(q('.fc-grid'),'profiles',direction*9,8,65);
  }
  // Delegated capture survives the controllers rebuilding #users. Verify the
  // rendered selection after the click, so polling never triggers a transition.
  root.addEventListener('click',e=>{
   if(!enabled())return;
   const row=e.target.closest?.('#users button[data-user]'),tab=e.target.closest?.('.fc-nav button');
   if(!row&&!tab)return;
   const selected=q('#users button[aria-pressed=true]');
   if((row&&row===selected)||tab?.matches('[aria-pressed=true],[aria-selected=true]'))return;
   cancel();
   const from=row&&cardRect(selected);
   frame=requestAnimationFrame(()=>{
    frame=0;if(!enabled())return;
    if(tab){
     if(!tab.matches('[aria-pressed=true],[aria-selected=true]'))return;
     const panel=tab.dataset.tab?q('[data-page]:not([hidden]) .fc-nav + *'):
      [q('.fc-grid'),q('#events')?.closest('section'),q('.pt-routing-slot')].find(el=>el&&!el.hidden);
     enter(panel?.id==='alerts'?q('.fc-grid'):panel,'section',0,10);
     return;
    }
    const current=q('#users button[aria-pressed=true]');
    if(current?.dataset.user!==row.dataset.user||q('.pt-detail-view[open]'))return;
    track(from,card(current),'selection');
    enter(q('#detail'),'detail',-16,0,45);
   });
  },true);
  function dialog(el){
   if(!el?.open||el.querySelector('img.fc-qr,#qr'))return;
   animate(el,[{opacity:.45,transform:'translateY(16px)'},
    {opacity:1,transform:'translateY(0)'}],270,'dialog',spring);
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
