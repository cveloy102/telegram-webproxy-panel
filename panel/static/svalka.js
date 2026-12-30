'use strict';
PanelView.define('svalka',function({document,fetch,setTimeout,setInterval,navigationGuard,onDispose,hold}){
const statusLine=document.querySelector('#svalka-status'),errorLine=document.querySelector('#svalka-error'),signup=document.querySelector('#svalka-signup'),list=document.querySelector('#svalka-users'),form=document.querySelector('#svalka-create');
let current=null, busy=false;
async function api(payload){
  // Never hang on "Подключаюсь…": give up after 20 s and say what came back.
  const stop=new AbortController(),timer=setTimeout(()=>stop.abort(),20000);
  try{
    const r=await fetch('/control/api/svalka/'+(payload?'action':'state'),{signal:stop.signal,credentials:'same-origin',...(payload?{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':document.querySelector('meta[name="csrf"]').content},body:JSON.stringify(payload)}:{})});
    let d;try{d=await r.json();}catch(e){throw Error('Панель ответила без данных (HTTP '+r.status+'). Обнови страницу или войди заново.');}
    if(!r.ok){const err=Error(d.error||'Не удалось выполнить запрос (HTTP '+r.status+')');err.status=r.status;throw err;}
    return d;
  }catch(e){if(e.name==='AbortError')throw Error('Сервер СВАЛКИ не ответил за 20 секунд.');throw e;}
  finally{clearTimeout(timer);}
}
function button(text,handler){const b=document.createElement('button');b.type='button';b.className='fc-button';b.textContent=text;b.onclick=handler;return b;}
function render(d){current=d;statusLine.textContent='Сервер работает.';statusLine.className='ok';document.querySelector('#svalka-address').textContent=d.domain?'https://'+d.domain:'—';signup.disabled=false;signup.textContent=d.signup?'Открыта — закрыть':'Закрыта — открыть';document.querySelector('#svalka-count').textContent=d.users.length;list.replaceChildren(...d.users.map(u=>{const li=document.createElement('li'),name=document.createElement('span'),actions=document.createElement('div');name.textContent=u.email;actions.append(button('Сменить пароль',()=>{const p=prompt('Новый пароль для '+u.email+' (от 8 символов):');if(p)run({op:'password',id:u.id,password:p},'Пароль изменён. На устройствах войди с новым паролем.');}),button('Удалить',()=>{if(confirm('Удалить аккаунт '+u.email+' и его записи на сервере? На устройствах записи останутся.'))run({op:'delete',id:u.id},'Аккаунт удалён.');}));li.append(name,actions);return li;}));if(!d.users.length){const li=document.createElement('li');li.className='empty';li.textContent='Аккаунтов пока нет.';list.replaceChildren(li);}}
function lock(locked){
  signup.disabled=locked;form.querySelector('button').disabled=locked;
  for(const button of list.querySelectorAll('button'))button.disabled=locked;
}
async function run(payload,done){
  if(busy||(payload&&!current))return false;
  const release=payload?hold():()=>{};busy=true;lock(true);errorLine.textContent='';
  try{render(await api(payload));if(done)statusLine.textContent=done;return true;}
  catch(e){
    errorLine.textContent=e.message;
    if(!payload||!e.status||e.status>=500||e.status===403||e.status===401){
      current=null;statusLine.textContent='Нет свежих данных СВАЛКИ. Проверим связь ещё раз.';statusLine.className='';
    }else{statusLine.textContent='Операция не выполнена.';statusLine.className='';}
    return false;
  }finally{busy=false;release();lock(!current);}
}
if(form){
  navigationGuard(()=>form.email.value.trim()||form.password.value ? 'Есть несохранённые данные аккаунта. Покинуть раздел и отбросить их?' : '');
  onDispose(()=>form.reset());
  signup.onclick=()=>run({op:'signup',open:!current.signup},current&&!current.signup?'Регистрация открыта. Не забудь закрыть.':'Регистрация закрыта.');
  form.addEventListener('submit',async e=>{e.preventDefault();if(await run({op:'create',email:form.email.value.trim(),password:form.password.value},'Аккаунт создан. Войди им в приложениях.'))form.reset();});
  run();setInterval(()=>{if(!current&&!document.hidden)run();},15000);
}

});
