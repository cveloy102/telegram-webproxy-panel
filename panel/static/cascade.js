'use strict';
const $=id=>document.getElementById(id);
let busy=false,current=null,loaded=false,refreshId=0;
async function api(payload){
  const response=await fetch('/control/api/cascade/'+(payload?'action':'state'),payload?{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':document.querySelector('meta[name="csrf"]').content},body:JSON.stringify(payload)}:{signal:AbortSignal.timeout(8000)});
  const result=await response.json();if(!response.ok)throw Error(result.error||'Запрос не выполнен');return result;
}
function renderDNS(state){
  const dns=state.dns_filter||{enabled:false,status:'unavailable'};
  const button=$('cascade-dns-toggle');
  const connected=state.enabled&&dns.status!=='unavailable';
  button.disabled=busy||(!dns.enabled&&!connected);
  button.textContent=dns.enabled?'Выключить фильтр':'Включить фильтр';
  button.setAttribute('aria-pressed',String(dns.enabled));
  let label;
  if(!state.enabled)label='Каскад выключен. Фильтрация не применяется.';
  else if(!connected)label=dns.enabled?'Нет связи с модулем. Фильтрация не подтверждена.':'На выходе нет связи с модулем DNS.';
  else if(dns.status==='cleanup')label='Переключение DNS не завершено. Старые соединения могут идти по прежнему пути. Повторяю автоматически.';
  else if(!dns.enabled)label=dns.status==='active'?'Выключаю фильтр…':'Фильтр выключен.';
  else if(dns.status==='active')label='Фильтр работает.';
  else if(dns.status==='degraded')label='Временно без фильтра. Запросы через выход могут идти без шифрования. Повторная проверка автоматическая.';
  else label='Проверяю фильтр перед включением…';
  if(connected){
    const provider=dns.provider==='unfiltered'?'AdGuard DNS без блокировки':'AdGuard DNS';
    const list=dns.blocklist==='none'?'':' + HaGeZi '+(dns.blocklist==='pro-plus'?'Pro++':dns.blocklist);
    label+=' '+provider+list+'.';
    if(dns.reported_at)label+=' Отчёт получен в '+new Date(dns.reported_at*1000).toLocaleTimeString()+'.';
  }
  $('cascade-dns-status').textContent=label;
}
function render(state){
  current=state;
  renderDNS(state);
  $('cascade-health').textContent=state.error||'';
  $('cascade-state').textContent=state.enabled?'Каскад включён. Выход клиентов разрешён только через зарубежный узел.':state.configured?'Узел подключён, каскад выключен. Клиенты выходят через RU.':'Каскад не настроен. Клиенты выходят через RU.';
  $('cascade-pairing').value=state.pairing?JSON.stringify(state.pairing):'Сначала сохрани адрес выходного сервера.';
  const check=state.last_check;
  $('cascade-check').textContent=check?'Последняя проверка: '+new Date(check.time*1000).toLocaleString()+' — '+(check.ok?'успешно, IP '+check.ip:'выход не подтверждён'):(state.handshake?'Последнее соединение: '+new Date(state.handshake*1000).toLocaleString()+'. Выполни проверку выхода.':'Выход через туннель ещё не подтверждён.');
  if(!loaded){if(state.host){$('cascade-name').value=state.name;$('cascade-host').value=state.host;$('cascade-port').value=state.port;}loaded=true;}
  for(const control of $('cascade-config').elements)control.disabled=busy||state.enabled;
  for(const control of $('cascade-pair').elements)control.disabled=busy||state.enabled||!state.pairing;
  $('cascade-test').disabled=busy||!state.configured;
  $('cascade-enable').disabled=busy||!state.configured||state.enabled;
  $('cascade-disable').disabled=busy||!state.enabled;
}
async function refresh(){
  if(busy)return;
  const id=++refreshId;
  const warning=$('cascade-refresh-error');
  try{
    const state=await api();
    if(id!==refreshId)return;
    render(state);
    warning.textContent='';warning.hidden=true;
  }catch(error){
    if(id!==refreshId)return;
    current=null;
    $('cascade-dns-status').textContent='Нет связи с панелью. Состояние фильтра неизвестно.';
    warning.textContent=error.message;warning.hidden=false;
    for(const button of document.querySelectorAll('.fc-main button'))button.disabled=true;
  }
}
async function act(payload,message){
  if(busy)return;busy=true;refreshId++;if(current)render(current);$('cascade-error').textContent='';$('cascade-message').textContent='Выполняется…';
  try{render(await api(payload));$('cascade-message').textContent=message;}
  catch(error){$('cascade-message').textContent='';$('cascade-error').textContent=error.message;}
  finally{busy=false;await refresh();}
}
$('cascade-config').addEventListener('submit',event=>{event.preventDefault();act({op:'configure',name:$('cascade-name').value.trim(),host:$('cascade-host').value.trim(),port:Number($('cascade-port').value)},'Адрес сохранён. Передай данные RU в установщик выходного узла.');});
$('cascade-pair').addEventListener('submit',event=>{event.preventDefault();try{const reply=JSON.parse($('cascade-reply').value);act({op:'pair',reply},'Ответ добавлен. Проверь выход перед включением.');}catch(error){$('cascade-error').textContent='Не удалось прочитать JSON. Вставь ответ установщика целиком.';}});
$('cascade-test').addEventListener('click',()=>act({op:'check'},'Проверка выхода прошла.'));
$('cascade-enable').addEventListener('click',()=>{if(confirm('Направить весь трафик клиентов через зарубежный сервер? Текущие подключения прервутся.'))act({op:'enable'},'Каскад включён. Переподключи VPN.');});
$('cascade-disable').addEventListener('click',()=>{if(confirm('Разрешить клиентам прямой выход через российский IP? Текущие подключения прервутся.'))act({op:'disable',confirm:'DIRECT'},'Каскад выключен. Прямой выход через RU разрешён.');});
$('cascade-dns-toggle').addEventListener('click',()=>{
  if(!current||busy||$('cascade-dns-toggle').disabled)return;
  const enabled=!current.dns_filter.enabled;
  if(enabled&&!confirm('Включить фильтр обычного DNS для всего каскада? Ключи и VPN-соединения не изменятся.'))return;
  act({op:'dns_filter',enabled},'Настройка сохранена. Дождись подтверждения выходного узла.');
});
refresh();setInterval(refresh,10000);
