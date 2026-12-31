'use strict';
PanelView.define('qwdtt',function({document,fetch,setInterval,setTimeout,motion}){
const orderProfiles=PanelProfiles.forView();
const $=s=>document.querySelector(s), csrf=$('meta[name="csrf"]').content;
let state=null, busy=false, selected=null, selectNew=false;
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const bytes=n=>{if(n===null||n===undefined)return '—';if(!n)return '0 Б';const a=['Б','КБ','МБ','ГБ','ТБ'],i=Math.max(0,Math.min(4,Math.floor(Math.log(n)/Math.log(1024))));return (n/1024**i).toLocaleString('ru-RU',{maximumFractionDigits:1})+' '+a[i];};
const date=t=>t?new Intl.DateTimeFormat('ru-RU',{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit'}).format(new Date(t*1000)):'—';
const days=p=>p.expires_at?Math.ceil((p.expires_at*1000-Date.now())/86400000):null;
const hasCascade=()=>state?.routing?.cascade_configured===true;
function message(s){$('#message').textContent=s;}
let stateUnavailable=false,stateEpoch=0;
async function api(path,p){if(p&&stateUnavailable)throw Error('Нет свежих данных. Дождись восстановления связи.');const r=await fetch('/control/api/qwdtt/'+path,{method:p?'POST':'GET',signal:p?undefined:globalThis.AbortSignal?.timeout?.(15000),headers:p?{'Content-Type':'application/json','X-CSRF-Token':csrf}:{},body:p?JSON.stringify(p):undefined});let d;try{d=await r.json();}catch{throw Error('Служба временно недоступна');}if(!r.ok)throw Error(d.error||'Запрос не выполнен');return d;}
function status(p){
 if(p.is_deactivated)return 'Ⅱ Доступ отключён';
 const left=days(p);if(left!==null&&left<=0)return '× Срок истёк';
 if(!state.online)return '? Нет связи с qWDTT';
 return p.active_devices?'● Подключено: '+p.active_devices:'○ Не подключён';
}
function routeText(){
 const r=state.routing;
 if(!hasCascade())return 'Каскада нет: весь трафик выходит через этот сервер';
 if(!r.cascade_enabled)return 'Каскад выключен: весь трафик выходит через этот сервер';
 return r.mode==='ru_split'?'Российские сайты напрямую, остальное через каскад':'Весь трафик через каскад';
}
function render(){
 const list=orderProfiles(state.profiles,status),p=list.find(x=>x.id===selected)||list[0];selected=p?.id||null;
 $('#new').disabled=busy||!state.online;$('#empty').hidden=list.length!==0;
 $('#count-all').textContent=list.length;$('#count-active').textContent=list.filter(x=>!x.is_deactivated).length;
 $('#count-online').textContent=state.online?list.reduce((n,x)=>n+(x.active_devices||0),0):'—';
 $('#count-soon').textContent=list.filter(x=>{const d=days(x);return d!==null&&d<=7;}).length;
 $('#updated').textContent='Проверено '+date(state.checked_at);
 $('#alerts').innerHTML=state.online?'':'<div class="fc-alert">'+esc(state.error||'Нет связи с сервером qWDTT.')+'</div>';
 const r=state.routing;$('#routing-panel').hidden=!hasCascade();
 $('#routing-status').textContent=routeText()+(r.error?'. '+r.error:'');
 if(document.activeElement!==$('#routing-mode'))$('#routing-mode').value=r.mode;
 $('#routing-save').disabled=busy;
 PanelProfiles.draw($('#users'),list.map(x=>`<button class="fc-user" data-pt-expires="${Number(x.expires_at)||0}" data-user="${x.id}" aria-pressed="${selected===x.id}"><span class="fc-user-top"><span class="fc-user-name">${esc(x.label)}</span><span class="fc-status ${state.online&&x.active_devices&&!x.is_deactivated?'':'off'}">${esc(status(x))}</span></span><span class="fc-user-sub"><span>Устройств: ${x.bound_devices} из ${x.max_devices}</span><span>↓↑ ${bytes((x.down_bytes||0)+(x.up_bytes||0))}</span></span><span class="fc-user-sub">${x.expires_at?'До '+date(x.expires_at):'Без срока'}</span><span class="rm-speed" data-rm-user="${x.id}"></span></button>`).join(''));
 $('#events').innerHTML=state.events.length?state.events.map(e=>`<div class="fc-event"><time>${date(e.time)}</time><div><strong>${esc(e.action)}</strong>${e.label?' — '+esc(e.label):''}</div></div>`).join(''):'<p class="fc-muted">Пока пусто.</p>';
 if(!p){$('#detail').innerHTML='<h3>Создай первый профиль</h3>';return;}
 const left=days(p),actions=[['key','Ссылка / QR'],['update','Изменить'],['extend','Продлить'],[p.is_deactivated?'activate':'deactivate',p.is_deactivated?'Включить':'Отключить'],...(p.bound_devices?[['unbind','Отвязать устройства']]:[]),['delete','Удалить']];
 $('#detail').innerHTML=`<div class="fc-label">QWDTT / PROFILE</div><h3>${esc(p.label)}</h3><p class="fc-status ${state.online&&p.active_devices&&!p.is_deactivated?'':'off'}">${esc(status(p))}</p><div class="rm-rate" data-rm-detail="${p.id}"></div><dl><dt>Сервер</dt><dd>${esc(state.host)}:${state.port}</dd><dt>Выход в интернет</dt><dd>${esc(routeText())}</dd><dt>Привязано устройств</dt><dd>${p.bound_devices} из ${p.max_devices}</dd><dt>Подключено сейчас</dt><dd>${state.online?(p.active_devices||0):'—'}</dd><dt>Получено ↓ / отправлено ↑</dt><dd>${bytes(p.down_bytes)} / ${bytes(p.up_bytes)}</dd><dt>Действует до</dt><dd>${p.expires_at?date(p.expires_at)+(left>0?' · осталось '+left+' дн.':''):'Без срока'}</dd><dt>VK-хеши</dt><dd>${esc(p.vk_hash).split(',').length}</dd></dl><div class="fc-actions">${actions.map(([op,label])=>`<button class="fc-button ${op==='delete'?'fc-risk':''}" data-op="${op}" ${busy?'disabled':''}>${label}</button>`).join('')}</div><p class="fc-muted">Профиль привязывается к первым устройствам, которые с ним подключатся. Если человек не может подключиться из-за лимита устройств — нажми «Отвязать устройства» и пусть подключится снова.</p>`;
}
async function action(p){if(busy||stateUnavailable)return;const ticket=motion?.begin(p,state?.profiles,state?.paused);++stateEpoch;let result,accepted=false;busy=true;if(state)render();try{const d=result=await api('action',p);accepted=true;selectNew=p.op==='create';message(d.notice||'Сохранено');close();}catch(e){message(e.message);}finally{busy=false;const fresh=await refresh();if(fresh&&accepted)motion?.finish(ticket,result,state);}}
async function showKey(p){
 try{
  const d=await api('key',{id:p.id});
  modal(`<h2>${esc(p.label)}</h2>${p.is_deactivated?'<p>Доступ сейчас отключён.</p>':''}<img alt="QR-код для импорта в AutoTurn или qWDTT" id="qr"><label>Ссылка для импорта<textarea id="link" class="hy-secret" rows="5" readonly>${esc(d.uri)}</textarea></label><button class="fc-button fc-primary" id="copy">Копировать ссылку</button><p id="copy-status" role="status"></p><p class="fc-muted">Ссылка — это ключ доступа. Передай её только владельцу профиля.</p>`);
  $('#qr').src='data:image/png;base64,'+d.qr;$('#qr').style.maxWidth='100%';motion?.qr($('#qr'));
  let copyAttempt=0;$('#copy').onclick=async(e)=>{const copy=e?.currentTarget||$('#copy'),attempt=++copyAttempt;copy.classList?.remove('pt-copy-ok');$('#copy-status').textContent='Копирование…';try{await navigator.clipboard.writeText(d.uri);if(attempt!==copyAttempt||copy.isConnected===false||!$('#dialog').open)return;$('#copy-status').textContent='Ссылка скопирована';motion?.copy(copy);}catch{if(attempt===copyAttempt&&copy.isConnected!==false&&$('#dialog').open){$('#link').focus();$('#link').select();$('#copy-status').textContent='Скопируй выделенную ссылку вручную';}}};
 }catch(error){message(error.message);}
}
const form=(id,title,fields,button,note='')=>`<h2>${title}</h2><form id="${id}">${fields}${note?'<p class="fc-muted">'+note+'</p>':''}<button class="fc-button fc-primary">${button}</button></form>`;
const hashField=v=>`<label>Ссылка на звонок VK или хеш<input name="hash" maxlength="4096" required autocomplete="off" value="${esc(v)}" placeholder="https://vk.com/call/join/…"></label>`;
async function refresh(){if(busy)return false;const stamp=++stateEpoch;try{const next=await api('state');if(stamp!==stateEpoch||busy)return false;if(selectNew){const before=new Set(state?.profiles.map(p=>p.id)||[]);selected=next.profiles.find(p=>!before.has(p.id))?.id||selected;selectNew=false;}stateUnavailable=false;state=next;render();return true;}catch(e){if(stamp!==stateEpoch||busy)return false;stateUnavailable=true;if(state){state.online=false;state.error='Нет свежих данных qWDTT.';render();}message(e.message);$('#new').disabled=true;$('#routing-save').disabled=true;return false;}}
function close(){$('#dialog').close();$('#dialogbody').replaceChildren();}
function modal(html){close();$('#dialogbody').innerHTML=html;$('#dialog').showModal();motion?.dialog($('#dialog'));}
if($('#new')){
 $('#cancel').onclick=close;
 $('#dialog').addEventListener('cancel',e=>{e.preventDefault();close();});
 $('#new').onclick=()=>{modal(form('create','Создать профиль',`<label>Имя<input name="name" maxlength="60" required autocomplete="off"></label>${hashField('')}<label>Срок, дней (1–365)<input name="days" type="number" min="1" max="365" value="30" required></label><label>Лимит устройств<input name="devices" type="number" min="1" max="100" value="1" required></label>`,'Создать','Для каждого человека — своя ссылка на звонок VK. До четырёх ссылок через запятую.'));
  $('#create').onsubmit=e=>{e.preventDefault();const f=e.target.elements;action({op:'create',name:f.name.value,hash:f.hash.value,days:f.days.value,devices:f.devices.value});};};
 $('#routing-form').onsubmit=e=>{e.preventDefault();const mode=$('#routing-mode').value;if(mode===state.routing.mode){message('Этот режим уже включён');return;}action({op:'routing',routing:mode});};
 $('#users').addEventListener('pt-filter-select',e=>{if(state?.profiles.some(x=>x.id===e.detail)&&!busy){selected=e.detail;render()}});
 $('#users').onclick=e=>{const b=e.target.closest('button[data-user]');if(b&&state){selected=b.dataset.user;render();}};
 $('#detail').onclick=async e=>{const b=e.target.closest('button[data-op]');if(!b||busy)return;const p=state.profiles.find(v=>v.id===selected);if(!p)return;const op=b.dataset.op;
  if(op==='key')return showKey(p);
  if(op==='update'){modal(form('edit','Изменить: '+esc(p.label),`<label>Имя<input name="name" maxlength="60" required autocomplete="off" value="${esc(p.label)}"></label>${hashField(p.vk_hash)}<label>Лимит устройств<input name="devices" type="number" min="1" max="100" value="${p.max_devices}" required></label>`,'Сохранить','Пароль профиля не меняется. После смены ссылки VK отправь человеку новую ссылку для импорта.'));
   $('#edit').onsubmit=e=>{e.preventDefault();const f=e.target.elements;action({op,id:p.id,name:f.name.value,hash:f.hash.value,devices:f.devices.value});};return;}
  if(op==='extend'){modal(form('extend-form','Продлить: '+esc(p.label),'<label>Добавить дней<input name="days" type="number" min="1" max="365" value="30" required></label>','Продлить','Остаток срока сохраняется. Общий срок от сегодня — не больше 365 дней.'));
   $('#extend-form').onsubmit=e=>{e.preventDefault();action({op,id:p.id,days:e.target.elements.days.value});};return;}
  if(op==='unbind'){if(confirm('Отвязать все устройства от профиля '+p.label+'? Текущие подключения оборвутся, профиль займут следующие подключившиеся устройства.'))return action({op,id:p.id});return;}
  if(op==='delete'){const name=prompt('Профиль и привязки будут удалены без возможности вернуть. Для удаления введи точное имя: '+p.label);if(name!==null)return action({op,id:p.id,confirm_name:name});return;}
  return action({op,id:p.id});
 };
 refresh();setInterval(()=>{if(!busy&&!$('#dialog').open&&!document.hidden)refresh();},10000);
}
});
