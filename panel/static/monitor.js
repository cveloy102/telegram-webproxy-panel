'use strict';
PanelView.define('monitor',function({document,fetch,setInterval,MutationObserver,matchMedia,alive,motion}){
const $=s=>document.querySelector(s), all=s=>[...document.querySelectorAll(s)];
const protocol=({'/control/telegram':'tg','/control/amnezia':'awg','/control/hysteria':'hy2','/control/qwdtt':'qwdtt'})[location.pathname]||'';
const modal=$('#rm-modal'), dials=all('.rm-dial');
let lastGood=0, receivedAt=performance.now();
let snapshot=JSON.parse($('#rm-cluster').dataset.initial), full=false, exit=document.cookie.split('; ').includes('pt-monitor-role=exit'),
    fetching=false;
const number=(n,d=1)=>Number.isFinite(n)?n.toLocaleString('ru-RU',{maximumFractionDigits:d}):'—';
const speed=n=>n>0&&n<.01?'&lt;0,01':number(n,n<1?2:n>=100?0:1);
const traffic=v=>Array.isArray(v)?'<span class="rm-down">↓ '+speed(v[0])+'</span> <span class="rm-up">↑ '+speed(v[1])+'</span>':'—';
const tone=n=>n>=90?'rm-bad':n>=70?'rm-warn':'rm-ok';
const percent=pair=>pair?.[1]>0?Math.min(100,Math.round(pair[0]*100/pair[1])):null;
const bar=(n,color='var(--tone)')=>'<svg class="rm-bar '+tone(n)+'" aria-hidden="true"><rect width="100%" height="5" fill="#393b41"/><rect width="'+Math.min(100,Math.max(0,+n))+'%" height="5" fill="'+color+'"/></svg>';
const line=(key,val)=>'<div class="rm-row"><span>'+key+'</span><b>'+val+'</b></div>';
const clock=t=>new Date(t*1000).toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit'});
function chart(rows,period,ceiling,end){
 if(!rows||rows.length<2)return '<p class="rm-muted">Собираем первые измерения…</p>';
 const trace=index=>{
  let last=0,path='';
  for(const row of rows){
   const t=row[0],value=row[index];
   if(!Number.isFinite(value)||!Number.isFinite(t)||t<end-period)continue;
   const x=420*(1-(end-t)/period),y=94-88*Math.min(1,value/ceiling);
   path+=(t-last>18?'M':'L')+x.toFixed(2)+' '+y.toFixed(2)+' ';
   last=t;
  }
  return '<path d="'+path+'" stroke="'+(index===1?'#8cdbad':'#a7c8ff')+'" fill="none" stroke-width="2"/>';
 };
 return '<svg class="rm-chart" viewBox="0 0 422 100" role="img" aria-label="График за '+(period/60)+' минут"><path d="M0 6H420M0 50H420M0 94H420" stroke="#42434a" stroke-dasharray="3 5"/>'+trace(1)+(period===300?trace(2):'')+'</svg><div class="rm-row rm-muted">'+clock(end-period)+'<span>'+clock(end)+'</span></div>';
}
function paint(target){
 // Paint sampled values, not invented intermediate percentages. No rAF churn.
 dials.forEach((dial,i)=>{
  const v=Number.isFinite(target[i])?Math.round(target[i]):null, next=v===null?'—':v+'%';
  dial.className='rm-dial '+tone(v);
  if(dial.querySelector('b').textContent!==next)dial.querySelector('b').textContent=next;
  const circle=dial.querySelector('circle:last-child');
  circle.setAttribute('stroke-dasharray',(v||0)+' 100');
  circle.setAttribute('opacity',v?'1':'0');
 });
}
function details(host){
 if(!modal.open)return;
 $('#rm-services').replaceChildren();
 if(host&&!full){$('#rm-body').textContent='Загружаем подробные измерения…';return}
 if(!host){
  $('#rm-body').textContent=exit?'Нет свежих данных с выхода':'Нет свежих данных сервера';
  return;
 }
 const uptime=Math.floor(host.uptime/3600);
 const levels=[['Процессор',host.cpu,number(host.cpu)+'%'],...['ram','disk'].map((k,i)=>{
  const pair=host[k];
  return [i?'Диск':'Память',percent(pair),number(pair[0]/2**30,2)+' / '+number(pair[1]/2**30,2)+' ГиБ'];
 })];
 $('#rm-body').innerHTML='<div class="rm-row rm-muted">'+number(host.cores)+' vCPU · Без перезагрузки '+Math.floor(uptime/24)+' д '+uptime%24+' ч</div>'+
 levels.map(([key,n,value])=>line(key,n==null?'—':value)+bar(n)).join('')+
 line('Сеть',traffic(host.net)+' Мбит/с')+'<h3>// Загрузка CPU за час</h3>'+chart(host.history,3600,100,snapshot.time);
 const rows=Object.entries(snapshot.labels||{}).filter(([id])=>host.services?.[id]);
 if(!rows.length)$('#rm-services').textContent='Нет данных о службах';
 if(rows.length)$('#rm-services').innerHTML='<h3>// Службы</h3><table><thead><tr><th>Служба</th><th>CPU</th><th>RAM</th></tr></thead><tbody>'+rows.map(([id,name])=>{
  const [cpu,mem]=host.services[id];
  return '<tr><td>'+name+'</td><td>'+(cpu==null?'—':number(cpu)+'%')+'</td><td>'+number(mem/2**20,0)+' МиБ</td></tr>';
 }).join('')+'</tbody></table>';
}
function display(){
 const {cascade,rtt,down}=snapshot, enabled=!!cascade?.enabled;
 if(cascade&&!enabled)exit=false;
 const indicator=snapshot.cascade_indicator||{state:'unknown',text:'Состояние каскада неизвестно'};
 const stale=!snapshot.entry||indicator.state==='stale', unknown=indicator.state==='unknown';
 const noExit=indicator.state==='noexit', blocked=indicator.state==='down', noProbe=indicator.state==='noprobe';
 const host=exit?(blocked?null:snapshot.exit):snapshot.entry;
 const alert=$('#pt-alert');
 const age=lastGood?' Последние данные '+Math.floor((Date.now()-lastGood)/1000)+' с назад.':'';
 alert.hidden=!(blocked||stale||unknown||noExit||noProbe);
 alert.textContent=blocked?'Туннель недоступен. Выход через каскад не подтверждён.'+age:stale?'Нет свежих данных мониторинга.'+age:unknown?'Состояние каскада неизвестно.':noExit?'Нет свежих данных с выхода. Обрыв туннеля не подтверждён.':noProbe?'Нет свежего замера туннеля. Соединение не подтверждено.':'';
 document.documentElement.classList.toggle('pt-outage',blocked);
 // The real status is a separate LED. Keep the link label, geometry and
 // focus stable when samples arrive (also for the management menu on mobile).
 all('[data-cascade-state]').forEach(jump=>{
  if(jump.dataset.cascadeState!==indicator.state)jump.dataset.cascadeState=indicator.state;
  if(jump.title!==indicator.text){
   jump.title=indicator.text;
   jump.setAttribute('aria-label','Каскад: '+indicator.text);
  }
 });
 motion?.observeCascade(indicator);
 const title=exit?'ВЫХОД · '+cascade?.name:'ВХОД · RU';
 const summary=$('.rm-tunnel'),known=Number.isFinite(rtt)&&rtt>=0;
 summary.textContent=enabled?(down?'Обрыв':known?number(rtt,0)+' мс':'Нет замера'):unknown?'Нет данных':'Один сервер';
 summary.className='rm-tunnel '+(blocked?'rm-bad':unknown||!enabled?'rm-muted':indicator.state!=='healthy'||rtt>=150?'rm-warn':'rm-down');
 all('.rm-picker').forEach(p=>{
  p.hidden=!enabled&&!p.closest('.rm-top');
  for(const arrow of p.querySelectorAll('button'))arrow.disabled=!enabled;
  p.querySelector('strong').textContent=p.closest('.rm-top')?(exit?cascade.name:'Вход'):title;
  p.title=title;
 });
 all('.rm-link').forEach(el=>{
  const known=Number.isFinite(rtt)&&rtt>=0;
  el.hidden=!enabled;
  el.className='rm-link '+(blocked?'rm-bad':indicator.state!=='healthy'||rtt>=150?'rm-warn':'');
  el.innerHTML='● Туннель <b>'+(down?'Обрыв':known?number(rtt,0)+' мс':'—')+'</b>';
  el.title=down?'Три проверки подряд без ответа':known?'Задержка между входом и выходом':'Нет измерений';
 });
 $('#rm-open').setAttribute('aria-label','Мониторинг '+(enabled?title:'сервера'));
 const net=$('.rm-net>span');
 net.innerHTML=traffic(host?.net);
 net.classList.toggle('rm-wide',host?.net?.some(n=>n>=1000)??false);
 paint([host?.cpu,percent(host?.ram),percent(host?.disk)]);
 details(host);
}
function userRates(){
 const rates=snapshot.rates||{},total=Object.values(rates).reduce((sum,r)=>sum+r.down+r.up,0);
 all('[data-rm-user]').forEach(slot=>{
  const r=rates[slot.dataset.rmUser];
  slot.innerHTML=!r?'<small>Скорость —</small>':r.down||r.up?traffic([r.down,r.up])+' <small>Мбит/с</small>':'<small>Нет передачи данных</small>';
 });
 const card=$('[data-rm-detail]');
 if(!card)return;
 const r=rates[card.dataset.rmDetail];
 if(!r){card.textContent='Скорость — нет свежих измерений';return}
 const share=total?100*(r.down+r.up)/total:0;
 const column=(key,label,limit)=>{
  const v=r[key],pct=100*v/limit;
  return '<div class="rm-'+key+'">'+label+'<strong>'+speed(v)+' <small>Мбит/с</small></strong>'+
   (limit?'<small>Из '+number(limit)+' · '+number(pct,0)+'%</small>'+bar(pct,'currentColor'):'')+'</div>';
 };
 const max=Math.max(.01,...r.history.flatMap(p=>p.slice(1)));
 card.innerHTML='<div class="rm-pair">'+column('down','↓ Скачивание',+card.dataset.down)+column('up','↑ Отдача',+card.dataset.up)+'</div>'+
 line('Доля трафика протокола',number(share)+'%')+bar(share,'#8cdbad')+
 line('// Скорость за 5 минут',number(max,2)+' Мбит/с макс.')+chart(r.history,300,max,r.history.at(-1)[0])+
 line('Пик скачивания сегодня',speed(r.peak)+' Мбит/с')+line('Средняя при активности',speed(r.avg)+' Мбит/с');
}
const users=$('#users');
if(users&&protocol){
 const grid=users.closest('.fc-grid'), detail=$('#detail');
 const small=matchMedia('(max-width:720px)');
 const back=document.createElement('button');
 back.type='button';
 back.className='fc-button rm-back';
 back.textContent='← К списку';
 detail.before(back);
 back.onclick=()=>{
  grid.classList.remove('rm-focused');
  const current=users.querySelector('[aria-pressed=true]')||users;
  current.scrollIntoView({block:'center'});
  current.focus({preventScroll:true});
 };
 users.addEventListener('click',e=>{
  if(!small.matches||!e.target.closest('[data-user]'))return;
  grid.classList.add('rm-focused');
  back.scrollIntoView({block:'start'});
  back.focus({preventScroll:true});
 });
 new MutationObserver(()=>{
  if(!users.childElementCount)grid.classList.remove('rm-focused');
  userRates();
 }).observe(users,{childList:true});
}
all('.rm-picker button').forEach(b=>b.onclick=()=>{
 exit=!exit;
 // Nonsecret UI preference; the next server-rendered page starts on the same node.
 document.cookie='pt-monitor-role='+(exit?'exit':'entry')+'; Path=/control/; SameSite=Strict; Secure';
 display();
});
$('#rm-open').onclick=()=>{modal.showModal();display()};
const tabs=all('#pt-tabs button');
function tab(i){
 modal.dataset.view=String(i);
 tabs.forEach((b,j)=>b.setAttribute('aria-pressed',String(i===j)))
}
tabs.forEach((b,i)=>b.onclick=()=>tab(i));
tab(0);
$('#rm-close').onclick=()=>modal.close();
async function refresh(){
 if(fetching||document.hidden)return;
 fetching=true;
 try{
  const resp=await fetch('/control/api/monitor?protocol='+protocol,{signal:AbortSignal.timeout(7000)});
  if(!resp.ok)throw Error();
  snapshot=await resp.json();full=true;receivedAt=performance.now();
  if(snapshot.entry&&['healthy','disabled'].includes(snapshot.cascade_indicator?.state))lastGood=Date.now();
 }catch{snapshot={cascade:snapshot.cascade,cascade_indicator:{state:'stale',text:'Нет свежих данных мониторинга'}}}
 finally{fetching=false}
 if(alive()){display();userRates()}
}
document.addEventListener('visibilitychange',()=>{
 if(!document.hidden&&performance.now()-receivedAt>=16000){
  snapshot={cascade:snapshot.cascade,cascade_indicator:{state:'stale',text:'Нет свежих данных мониторинга'}};
  display();userRates();
 }
 void refresh()
});
display();refresh();setInterval(refresh,5000);
});
