'use strict';
PanelView.define('amnezia',function({document,fetch,setInterval,setTimeout,motion}){
const orderProfiles=PanelProfiles.forView();
const $=s=>document.querySelector(s), csrf=$('meta[name="csrf"]').content;
let state=null, busy=false, downloadURL=null, selected=null;
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const bytes=n=>{if(n===null||n===undefined)return '—';if(!n)return '0 Б';const a=['Б','КБ','МБ','ГБ','ТБ'],i=Math.max(0,Math.min(4,Math.floor(Math.log(n)/Math.log(1024))));return (n/1024**i).toLocaleString('ru-RU',{maximumFractionDigits:1})+' '+a[i];};
const expiryDay=t=>new Date((t+21600)*1000).toISOString().slice(0,10);
const expiryLabel=t=>t?expiryDay(t).split('-').reverse().join('.')+' (UTC+6)':'Без срока';
const date=t=>t?new Intl.DateTimeFormat('ru-RU',{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit'}).format(new Date(t*1000)):'—';
function status(u){if(!u.enabled)return 'Ⅱ Приостановлен';if(state.paused)return 'Ⅱ Всё на паузе';if(!u.allowed)return '× '+u.reason;if(u.routing_pending)return '↻ Применяется маршрут';if(u.routing==='ru_split'&&hasCascade()&&state.routing&&!state.routing.ready)return '× Нет исправной RU-базы';if(!state.telemetry_ok)return '? Нет свежих данных';return u.online?'● Онлайн':'○ Офлайн';}
function graph(history){const days=[];for(let i=13;i>=0;i--){const day=new Date(Date.now()+6*3600000-i*86400000).toISOString().slice(0,10),r=history.find(x=>x.day===day);days.push({day,n:r?r.up+r.down:0});}const max=Math.max(1,...days.map(x=>x.n));return '<h4>// Трафик за 14 дней</h4><div class="hy-bars" role="img" aria-label="Трафик по дням">'+days.map(x=>`<div class="hy-bar hy-h${Math.max(1,Math.round(x.n/max*18))}" title="${x.day}: ${bytes(x.n)}"></div>`).join('')+`</div><div class="hy-legend"><span>${days[0].day}</span><span>${days[13].day}</span></div>`;}
function message(s){$('#message').textContent=s;}
let stateUnavailable=false,stateEpoch=0;
async function api(path,p){if(p&&stateUnavailable)throw Error('Нет свежих данных. Дождись восстановления связи.');const r=await fetch('/control/api/awg/'+path,{method:p?'POST':'GET',signal:p?undefined:globalThis.AbortSignal?.timeout?.(15000),headers:p?{'Content-Type':'application/json','X-CSRF-Token':csrf}:{},body:p?JSON.stringify(p):undefined});let d;try{d=await r.json();}catch{throw Error('Служба временно недоступна');}if(!r.ok)throw Error(d.error||'Запрос не выполнен');return d;}
const hasCascade=()=>state?.routing?.cascade_configured===true;
let exitName='', nextNameUpdate=0, pendingName=null;
async function updateExitName(configured){
  if(!configured){exitName='';nextNameUpdate=0;pendingName=null;return;}
  if(!pendingName||Date.now()>=nextNameUpdate){
    nextNameUpdate=Date.now()+60000;
    pendingName=fetch('/control/api/cascade/state',{signal:globalThis.AbortSignal?.timeout?.(2500)})
      .then(r=>r.ok?r.json():null)
      .then(data=>typeof data?.name==='string'?data.name.trim():'')
      .catch(()=>'');
  }
  exitName=await pendingName;
}
const exitLabel=()=>exitName||'каскад';
const routeLabel=mode=>!hasCascade()?'Прямой выход через сервер':mode==='ru_split'?
  'Российские IP через RU, остальные через '+exitLabel():'Всё через '+exitLabel();
function routeBadge(u){
if(!hasCascade())return '<span class="awg-route awg-route-direct" title="Прямой выход через сервер">DIRECT</span>';
let label=u.routing==='ru_split'?'RU + EU':'EU',kind=u.routing==='ru_split'?'split':'eu',description=routeLabel(u.routing);
if(state.routing?.cascade_enabled===false){label='RU';kind='direct';description='Каскад выключен: прямой выход через RU';}
if(u.routing==='ru_split'&&state.routing&&!state.routing.ready){label='БЛОК';kind='blocked';description='Нет исправной RU-базы: соединения профиля заблокированы';}
return `<span class="awg-route awg-route-${kind}" title="${esc(description)}" aria-label="${esc(description)}">${label}</span>`;
}
const routeOptions=mode=>['ru_split','cascade'].map(x=>`<option value="${x}" ${x===mode?'selected':''}>${esc(x==='ru_split'?'RU + '+exitLabel():routeLabel(x))}</option>`).join('');
function renderRouting(){
const r=state.routing;
$('#routing-panel').hidden=!hasCascade();
$('#geo-update').disabled=busy||!r;$('#geo-rollback').disabled=busy||!r?.can_rollback;
$('#routing-status').textContent=!r?'Нет данных о RU-базе':[
 r.ready?`${r.count.toLocaleString('ru-RU')} RU-сетей · база от ${date(r.fetched)}`:'Нет исправной RU-базы: раздельные профили заблокированы',
 r.checked?'Проверено '+date(r.checked):'Обновления проверяются автоматически раз в сутки',
 r.auto_paused?'После отката автообновление приостановлено до ручного обновления':'',
 r.cascade_enabled?'Каскад включён':'Каскад глобально выключен: разрешён прямой выход через RU',
 r.error||''
].filter(Boolean).join('. ');
}
const limitText=u=>u.limit_down||u.limit_up?'Лимит ↓ '+(u.limit_down||'∞')+' ↑ '+(u.limit_up||'∞')+' Мбит/с':'Без ограничений';
function focusSpeed(id){
 if(!id||document.activeElement!==document.body)return;
 const b=Array.from($('#users').querySelectorAll('button[data-speed-for]')).find(el=>el.dataset.speedFor===id);
 if(b&&!b.disabled&&b.getClientRects().length)b.focus({preventScroll:true});
}
function render(){
const list=orderProfiles(state.users,status);
const focusedSpeed=document.activeElement?.dataset?.speedFor;
renderRouting();
const u=state.users.find(x=>x.id===selected)||list[0];selected=u?.id||null;
$('#global').textContent=state.paused?'▶ Включить всё':'Ⅱ Приостановить всё';$('#global').disabled=busy;$('#new').disabled=busy;
$('#empty').hidden=state.users.length!==0;$('#online').textContent=state.telemetry_ok?state.users.filter(x=>x.online).length:'—';
$('#traffic').textContent=bytes(state.users.reduce((n,x)=>n+x.today,0));$('#warnings').textContent=state.users.filter(x=>x.reason).length;
$('#updated').textContent=state.telemetry_ok?'Обновлено '+date(state.updated):'Нет свежих данных';
$('#alerts').innerHTML=state.speed_error?'<div class="fc-alert">Применение лимитов скорости не подтверждено. Повторяем попытку.</div>':state.telemetry_ok?'':'<div class="fc-alert">Нет свежих данных AmneziaWG. Онлайн временно неизвестен; показаны последние сохранённые счётчики.</div>';
PanelProfiles.draw($('#users'),list.map(x=>`<article class="pt-awg-row"><button type="button" class="fc-user" data-pt-expires="${Number(x.expires)||0}" data-user="${x.id}" aria-pressed="${selected===x.id}"><span class="fc-user-top"><span class="awg-user-title"><span class="fc-user-name">${esc(x.name)}</span>${routeBadge(x)}</span><span class="fc-status ${x.online&&state.telemetry_ok?'':'off'}">${esc(status(x))}</span></span><span class="fc-user-sub"><span>${esc(x.grp)} · ${esc(x.address)}</span><span>Всего <b>${bytes(x.up+x.down)}</b></span></span></button><div class="pt-awg-foot"><span class="rm-speed" data-rm-user="${x.id}">Скорость —</span><button type="button" class="fc-button pt-speed-chip" data-speed-for="${x.id}" aria-label="Ограничение скорости: ${esc(x.name)}, ${limitText(x)}" ${busy||stateUnavailable?'disabled':''}>${limitText(x)}</button></div></article>`).join(''));
focusSpeed(focusedSpeed);
if(!u){$('#detail').innerHTML='<h3>Выдай первый ключ</h3>';return;}
$('#detail').innerHTML=`<div class="fc-label">AMNEZIAWG 3.1 / USER</div><h3 class="awg-user-title">${esc(u.name)} ${routeBadge(u)}</h3><p class="fc-status ${u.online&&state.telemetry_ok?'':'off'}">${esc(status(u))}</p><div class="pt-speed-line"><button type="button" class="fc-button pt-speed-chip" data-op="speed" data-id="${u.id}" ${busy||stateUnavailable?'disabled':''}>Ограничение скорости</button><small>${limitText(u)}</small></div><div class="rm-rate" data-rm-detail="${u.id}" data-down="${u.limit_down||0}" data-up="${u.limit_up||0}"></div><dl><dt>Группа</dt><dd>${esc(u.grp)}</dd><dt>Сервер</dt><dd>${esc(state.host)}:${state.port} / UDP</dd><dt>Адрес в VPN</dt><dd>${esc(u.address)}</dd><dt>Маршрутизация</dt><dd>${esc(routeLabel(u.routing))}${u.routing_pending?' · применяется, соединения временно закрыты':''}</dd><dt>Сегодня</dt><dd>${bytes(u.today)}</dd><dt>За текущий месяц</dt><dd>${bytes(u.month)}</dd><dt>Всего</dt><dd>${bytes(u.up+u.down)}</dd><dt>Получено ↓ / отправлено ↑</dt><dd>${bytes(u.down)} / ${bytes(u.up)}</dd><dt>Последний обмен ключами</dt><dd>${date(u.last)}</dd><dt>Создан</dt><dd>${date(u.created)}</dd><dt>Действует до</dt><dd>${expiryLabel(u.expires)}</dd><dt>Лимит за весь срок ключа</dt><dd>${u.quota?bytes(u.quota):'Без лимита'}</dd><dt>При превышении</dt><dd>${u.enforce?'Отключать':'Предупреждать'}</dd></dl>${u.reason?'<p class="fc-risk">'+esc(u.reason)+'</p>':''}<div class="fc-actions">${[['key','Конфиг / QR'],['rename','Переименовать'],['toggle',u.enabled?'Приостановить':'Включить'],...(hasCascade()?[['routing','Маршрутизация'],['route_check','Проверить IP']]:[]),['limits','Срок / лимит'],['rotate','Заменить ключ'],['delete','Удалить профиль']].map(([op,label])=>`<button class="fc-button ${op==='delete'?'fc-risk':''}" data-op="${op}" data-id="${u.id}" ${busy?'disabled':''}>${label}</button>`).join('')}</div>${graph(u.history)}<p class="fc-muted">Онлайн — обмен ключами за последние 3 минуты. После отключения статус меняется с задержкой. Один профиль не показывает точное число устройств.</p>`;
}
async function showKey(u,format='awg',previous=null){
try{
const d=await api('key',{id:u.id,format}),amnezia=format==='amnezia',beta=format==='ru_beta';
if(previous && !previous.isConnected)return;
const info=beta?`
  <p><strong>Для iPhone с AmneziaWG 3.1</strong><br>После импорта трафик к адресам из списка пойдёт напрямую через провайдера. Остальной трафик пойдёт через VPN.</p>
  <details><summary>Что входит в RU-Beta</summary>
    <p>Один набор исключений по IPv4 для магазинов, банков, операторов, видео и других сервисов, включая Wildberries, Ozon, Госуслуги и Кинопоиск. Адреса могут меняться, поэтому часть запросов может остаться в VPN.</p>
    <p>Ключ, настройки DNS и маршруты IPv6 сохраняются. Файл слишком большой для QR-кода.</p>
  </details>
  <p><strong>Риск раскрытия IP.</strong> Исключения действуют во всех приложениях. Любой сервис на исключённом IP увидит адрес провайдера. Для Claude Code и других задач, где недопустима утечка IP, выбери стандартный .conf без исключений.</p>
  <p class="fc-muted">На Android лучше исключать нужные приложения в AutoTurn или другом клиенте с такой функцией.</p>`
  :`<img alt="QR для ${amnezia?'AmneziaVPN':'AmneziaWG'}" id="qr">`;
modal(`<h2>${esc(u.name)}</h2>${d.enabled?'':'<p>Ключ сейчас приостановлен.</p>'}
<label>Формат выдачи<select id="export-format">
  <option value="awg" ${format==='awg'?'selected':''}>AmneziaWG · .conf + QR</option>
  <option value="amnezia" ${amnezia?'selected':''}>AmneziaVPN · .vpn + QR</option>
  <option value="ru_beta" ${beta?'selected':''}>RU-Beta для iOS · .conf</option>
</select></label>
${info}
<p><a class="fc-button fc-primary" id="download">Скачать ${beta?'RU-Beta (.conf)':amnezia?'.vpn':'.conf'}</a></p>
${amnezia?'<label>Ключ подключения<textarea id="vpn-key" class="hy-secret" rows="4" readonly>'+esc(d.vpn)+'</textarea></label><button class="fc-button" id="copy-vpn">Копировать ключ</button><p id="copy-status" role="status"></p>':''}
<p class="fc-muted">${beta?'':amnezia?'В AmneziaVPN с поддержкой AWG 3.1 вставь ключ vpn://, импортируй .vpn или отсканируй QR. ':'Импортируй .conf или QR в AmneziaWG с поддержкой AWG 3.1. '}Все варианты содержат приватный ключ. Передавай их только владельцу доступа.</p>
<p id="export-error" role="alert" hidden></p>`);
if(!beta){$('#qr').src='data:image/png;base64,'+d.qr;motion?.qr($('#qr'));}
downloadURL=URL.createObjectURL(new Blob([amnezia?d.vpn:d.conf],{type:'text/plain;charset=utf-8'}));
$('#download').href=downloadURL;$('#download').download=d.filename;
$('#export-format').onchange=async e=>{
  const select=e.target;
  select.disabled=true;
  $('#download').removeAttribute('href');
  await showKey(u,select.value,select);
  if(select.isConnected){
    select.value=format;
    select.disabled=false;
    $('#download').href=downloadURL;
  }
};
if(amnezia){let copyAttempt=0;$('#copy-vpn').onclick=async(e)=>{const copy=e?.currentTarget||$('#copy-vpn'),attempt=++copyAttempt;copy.classList?.remove('pt-copy-ok');$('#copy-status').textContent='Копирование…';try{await navigator.clipboard.writeText(d.vpn);if(attempt!==copyAttempt||copy.isConnected===false||!$('#dialog').open)return;$('#copy-status').textContent='Ключ скопирован';motion?.copy(copy);}catch{if(attempt===copyAttempt&&copy.isConnected!==false&&$('#dialog').open){$('#vpn-key').focus();$('#vpn-key').select();$('#copy-status').textContent='Скопируй выделенный ключ вручную';}}};}
}catch(error){
  if(!previous)message(error.message);
  else if(previous.isConnected){
    $('#export-error').textContent=error.message;
    $('#export-error').hidden=false;
  }
}
}
async function refresh(){if(busy)return false;const stamp=++stateEpoch;try{const next=await api('state');await updateExitName(next.routing?.cascade_configured);if(stamp!==stateEpoch||busy)return false;if(selectNew){const previous=new Set(state?.users.map(u=>u.id)||[]);selected=next.users.find(u=>!previous.has(u.id))?.id||selected;selectNew=false;}stateUnavailable=false;state=next;render();return true;}catch(e){if(stamp!==stateEpoch||busy)return false;stateUnavailable=true;message(e.message);if(state){state.telemetry_ok=false;state.users.forEach(u=>u.online=false);render();}$('#new').disabled=true;$('#global').disabled=true;$('#geo-update').disabled=true;$('#geo-rollback').disabled=true;return false;}}
let selectNew=false;
function close(){if(downloadURL){URL.revokeObjectURL(downloadURL);downloadURL=null;}$('#dialog').close();$('#dialogbody').replaceChildren();}
function modal(html){close();$('#dialogbody').innerHTML=html;
  const field=$('#dialogbody select[name="routing"]');
  if(field){
    const hint=document.createElement('p');
    hint.className='fc-muted awg-route-hint';
    hint.id='route-description';
    field.setAttribute('aria-describedby',hint.id);
    field.parentElement.insertAdjacentElement('afterend',hint);
    field.onchange=()=>{hint.textContent=routeLabel(field.value);};
    field.onchange();
  }
  $('#dialog').showModal();motion?.dialog($('#dialog'));}
async function action(p){if(busy||stateUnavailable)return;const ticket=motion?.begin(p,state?.users,state?.paused);++stateEpoch;let result,accepted=false;busy=true;if(state)render();try{const d=result=await api('action',p);accepted=true;selectNew=p.op==='create';message(d.notice||'Сохранено');close();}catch(e){message(e.message);}finally{busy=false;const fresh=await refresh();if(fresh&&accepted)motion?.finish(ticket,result,state);}}
$('#geo-update').onclick=()=>action({op:'geo_update'});
$('#geo-rollback').onclick=()=>{if(confirm('Вернуть предыдущую RU-базу? Соединения раздельных профилей будут переподключены.'))action({op:'geo_rollback'});};
$('#cancel').onclick=close;
$('#dialog').addEventListener('cancel',e=>{e.preventDefault();close();});
$('#new').onclick=()=>{modal('<h2>Выдать ключ</h2><form id="create"><label>Имя<input name="name" maxlength="40" required autocomplete="off"></label><label>Группа<select name="group"><option>Личное</option><option>Семья</option><option>Друзья</option></select></label>'+(hasCascade()?'<label>Маршрутизация<select name="routing">'+routeOptions('ru_split')+'</select></label>' : '')+'<button class="fc-button fc-primary">Создать</button></form>');$('#create').onsubmit=e=>{e.preventDefault();const f=new FormData(e.target);action({op:'create',name:f.get('name'),group:f.get('group'),...(hasCascade()?{routing:f.get('routing')}:{})});};};
$('#global').onclick=()=>{if(confirm(state.paused?'Включить все ключи?':'Приостановить подключения всех пользователей?'))action({op:'global',paused:!state.paused});};
$('#users').addEventListener('pt-filter-select',e=>{if(state?.users.some(x=>x.id===e.detail)&&!busy){selected=e.detail;render()}});
function openSpeed(u,shortcutId){
 const down=u.limit_down||0,up=u.limit_up||0;
 modal(`<div class="fc-label">AMNEZIAWG / ЛИМИТ</div><h2>Ограничение скорости</h2><p class="fc-muted">${esc(u.name)} · ${esc(u.address)}</p>
 <form id="rm-speed-form">
 <div class="fc-label">Быстрый выбор · Мбит/с</div>
 <div class="rm-presets">${[5,10,20,50,100,0].map(n=>`<button type="button" class="fc-button" data-rate="${n}">${n||'Снять лимит'}</button>`).join('')}</div>
 <label>↓ Скачивание, Мбит/с<input name="down" type="number" min="0" max="10000" required value="${down}"></label>
 <label><input type="checkbox" name="same" ${down===up?'checked':''}> Одинаково в обе стороны</label>
 <label>↑ Отдача, Мбит/с<input name="up" type="number" min="0" max="10000" required value="${up}"></label>
 <small class="fc-muted">0 снимает ограничение в выбранном направлении. Лимит общий для всех устройств ключа.</small>
 <button class="fc-button fc-primary">Сохранить</button></form>`);
 const form=$('#rm-speed-form'),f=form.elements;
 function sync(){
  f.up.readOnly=f.same.checked;
  if(f.same.checked)f.up.value=f.down.value;
  form.querySelectorAll('[data-rate]').forEach(btn=>btn.setAttribute('aria-pressed',String(f.down.value!==''&&f.up.value!==''&&+f.down.value===+btn.dataset.rate&&+f.up.value===+btn.dataset.rate)));
 }
 form.oninput=sync;
 form.querySelectorAll('[data-rate]').forEach(btn=>btn.onclick=()=>{f.down.value=f.up.value=btn.dataset.rate;f.same.checked=true;sync()});
 form.onsubmit=async e=>{e.preventDefault();await action({op:'speed',id:u.id,down:+f.down.value,up:+f.up.value});if(!$('#dialog').open)focusSpeed(shortcutId)};
 sync();
}
$('#users').onclick=e=>{
 const shortcut=e.target.closest('button[data-speed-for]');
 if(shortcut?.dataset.speedFor){
  const u=state?.users.find(x=>x.id===shortcut.dataset.speedFor);
  if(u&&!busy&&!stateUnavailable)openSpeed(u,shortcut.dataset.speedFor);
  return;
 }
 const b=e.target.closest('button[data-user]');if(b&&state){selected=b.dataset.user;render();}
};
$('#detail').onclick=async e=>{const b=e.target.closest('button[data-op]');if(!b||busy)return;const u=state.users.find(v=>v.id===b.dataset.id);if(!u)return;const op=b.dataset.op;
if(op==='rename'){
modal(`<h2>Переименовать профиль</h2><form id="rename-form"><label>Имя<input name="name" maxlength="40" required autocomplete="off" value="${esc(u.name)}"></label><p class="fc-muted">Ключ, статистика и маршрутизация сохранятся. Название в уже импортированном приложении не изменится.</p><button class="fc-button fc-primary">Сохранить</button></form>`);
$('#rename-form').onsubmit=e=>{e.preventDefault();action({op,id:u.id,name:e.target.elements.name.value});};return;
}
if(op==='routing'){
if(!hasCascade())return;
modal(`<h2>Маршрутизация: ${esc(u.name)}</h2><form id="routing-form"><label>Выход в интернет<select name="routing">${routeOptions(u.routing||'cascade')}</select></label><p class="fc-muted">Ключ и конфиг сохранятся. Прежние соединения этого профиля будут сброшены; звонок или загрузку может понадобиться повторить.</p><button class="fc-button fc-primary">Применить</button></form>`);
$('#routing-form').onsubmit=e=>{e.preventDefault();action({op,id:u.id,routing:e.target.elements.routing.value});};return;
}
if(op==='route_check'){
if(!hasCascade())return;
modal(`<h2>Проверить маршрут: ${esc(u.name)}</h2><form id="route-check"><label>IPv4 назначения<input name="address" placeholder="Например, 1.1.1.1" required maxlength="15" autocomplete="off"></label><button class="fc-button">Проверить</button><p id="route-result" role="status"></p></form>`);
$('#route-check').onsubmit=async e=>{e.preventDefault();const out=$('#route-result');try{const d=await api('action',{op,id:u.id,address:e.target.elements.address.value});out.textContent=({ru:'Выход через RU',cascade:'Выход через '+exitLabel(),blocked:'Соединение заблокировано'}[d.route]||'Неизвестный маршрут')+'. '+d.reason;}catch(error){out.textContent=error.message;}};return;
}
if(op==='toggle')return action({op,id:u.id,enabled:!u.enabled});
if(op==='rotate'){if(confirm('Заменить ключ '+u.name+'? Прежний конфиг перестанет работать.'))return action({op,id:u.id});return;}
if(op==='delete'){
const name=prompt('Для удаления введи точное имя: '+u.name);
if(name===null)return;
if(name!==u.name){message('Введи точное имя профиля. Удаление отменено.');return;}
return action({op,id:u.id,confirm_name:name});
}
if(op==='speed'){openSpeed(u);return;}
if(op==='limits'){
const date=u.expires?expiryDay(u.expires):'';modal(`<h2>Лимиты: ${esc(u.name)}</h2><form id="limits"><label>Трафик, ГБ (0 — без лимита)<input name="quota" type="number" min="0" max="100000" step="any" value="${u.quota/1024**3}" required></label><label>Последний день доступа (UTC+6)<input name="expires" type="date" min="${expiryDay(Date.now()/1000)}" value="${date}"></label><label><input name="enforce" type="checkbox" ${u.enforce?'checked':''}>Отключать по лимиту или сроку</label><button class="fc-button fc-primary">Сохранить</button></form>`);$('#limits').onsubmit=e=>{e.preventDefault();const f=e.target;action({op,id:u.id,quota_gb:Number(f.elements.quota.value),expires:f.elements.expires.value,enforce:f.elements.enforce.checked});};return;}
if(op==='key')await showKey(u);
};
refresh();setInterval(()=>{if(!busy&&!$('#dialog').open)refresh();},5000);
});
