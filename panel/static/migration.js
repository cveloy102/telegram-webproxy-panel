'use strict';
PanelView.define('migration',function({document,fetch,setInterval,navigationGuard,onDispose,hold}){
const form=document.querySelector('#migration-form'),stopButton=document.querySelector('#migration-stop'),resumeButton=document.querySelector('#migration-resume');
const labels={running:'Сервер работает',freezing:'Подготовка переноса',stopped:'Сервер остановлен для переноса',standby:'Новый сервер ожидает включения',resuming:'Возобновление работы',error:'Перенос не завершён'};
let sending=false,actionError='',issued=0,applied=0,generation=0;
navigationGuard(()=>form.confirm.value.trim() ? 'Подтверждение переноса не отправлено. Покинуть раздел?' : '');
onDispose(()=>form.confirm.value='');
async function api(payload){const response=await fetch('/control/api/migration/'+(payload?'action':'state'),payload?{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':document.querySelector('meta[name="csrf"]').content},body:JSON.stringify(payload)}:{});const data=await response.json();if(!response.ok)throw Error(data.error||'Не удалось выполнить запрос');return data;}
function render(data){document.querySelector('#migration-state').textContent=(labels[data.phase]||data.phase)+'. '+(data.step||'');document.querySelector('#migration-error').textContent=[actionError,data.error,data.warning].filter(Boolean).join(' ');document.querySelector('#migration-services').textContent=data.services.join(', ');const saved=data.file?{file:data.file,uploaded:data.uploaded}:data.backup;document.querySelector('#migration-backup').textContent=saved.uploaded?'Подтверждённая копия: '+saved.file+' · '+new Date(saved.uploaded*1000).toLocaleString():'Подтверждённых копий пока нет.';const busy=sending||data.busy||['freezing','resuming'].includes(data.phase);stopButton.disabled=busy||['stopped','standby'].includes(data.phase);resumeButton.disabled=busy||data.phase==='running';}
async function refresh(){
  if(sending)return;
  const seq=++issued,gen=generation;
  function accept(){if(gen!==generation||seq<applied)return false;applied=seq;return true;}
  try{const state=await api();if(accept())render(state);}
  catch(error){if(!accept())return;document.querySelector('#migration-error').textContent=error.message;stopButton.disabled=true;resumeButton.disabled=true;}
}
async function act(op){if(sending||(op==='stop'?stopButton:resumeButton).disabled||!form.reportValidity())return;const message=op==='stop'?'Остановить подключения пользователей и создать финальную копию?':'Подтверждаешь, что другой узел остановлен, а DNS указывает на этот сервер? Возобновить работу здесь?';if(!confirm(message))return;const release=hold();sending=true;++generation;actionError='';stopButton.disabled=true;resumeButton.disabled=true;try{render(await api({op,confirm:form.confirm.value.trim()}));form.confirm.value='';}catch(error){actionError=error.message;}finally{sending=false;release();await refresh();}}
form.addEventListener('submit',event=>{event.preventDefault();act('stop');});resumeButton.addEventListener('click',()=>act('resume'));refresh();setInterval(refresh,3000);

});
