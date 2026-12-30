'use strict';
PanelView.define('backups',function({document,fetch,setInterval,setTimeout,navigationGuard,onDispose,hold,alive}){
const form=document.querySelector('#backup-settings'),status=document.querySelector('#backup-status'),error=document.querySelector('#backup-error');
let first=true, latest=null, writing=false, awaitingManual=false, generation=0, issued=0, applied=0;
const values=()=>[form.folder.value,form.recipient.value,form.automatic.checked];
const initial=values(), touched=new Set();
let saved=JSON.stringify(initial);
form.addEventListener('input',e=>{if(first)touched.add(e.target.name);});
const tokenForm=document.querySelector('#backup-connect');
navigationGuard(()=>JSON.stringify(values())!==saved||tokenForm.token.value.trim() ? 'Есть несохранённые настройки копирования или токен. Покинуть раздел и отбросить их?' : '');
const urls=new Set();
onDispose(()=>{tokenForm.token.value='';for(const url of urls)URL.revokeObjectURL(url);urls.clear();});
async function api(payload){const r=await fetch('/control/api/backup/'+(payload?'action':'state'),payload?{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':document.querySelector('meta[name="csrf"]').content},body:JSON.stringify(payload)}:{});const d=await r.json();if(!r.ok)throw Error(d.error||'Не удалось выполнить запрос');return d;}
const now=document.querySelector('#backup-now'),saveButton=document.querySelector('#backup-settings button[type=submit]'),connectButton=document.querySelector('#backup-connect button');
function buttons(){
  now.disabled=!latest||writing||awaitingManual||!!latest.running||!latest.connected||!latest.recipient||!latest.folder;
  saveButton.disabled=connectButton.disabled=!latest||writing;
}
buttons();
function render(d){
  latest=d;
  if(d.error||(!d.running&&!d.pending))awaitingManual=false;
  if(first){
    const baseline=[d.folder,d.recipient,d.automatic],draft=values();
    ['folder','recipient','automatic'].forEach((name,i)=>{
      if(!touched.has(name)&&draft[i]===initial[i])form[name][i===2?'checked':'value']=baseline[i];
    });
    first=false;saved=JSON.stringify(baseline);
  }
  status.textContent=(d.running?'Создаю и отправляю копию…':d.pending?'Изменения ожидают копирования.':(d.uploaded?'Изменений в очереди нет.':'Подтверждённой копии пока нет.'))+' '+(d.uploaded?'Последняя подтверждённая загрузка: '+new Date(d.uploaded*1000).toLocaleString()+'.':'Успешных загрузок пока нет.')+' Google Диск: '+(d.connected?'подключён.':'не подключён.');error.textContent=d.error;buttons();
}
async function run(payload){
  if(writing||(payload&&!latest)||(payload?.op==='manual'&&now.disabled))return;
  const release=payload?hold():()=>{};
  if(payload){writing=true;++generation;buttons();}
  const gen=generation,seq=++issued;
  function accept(){if(gen!==generation||seq<applied)return false;applied=seq;return true;}
  try{
    const d=await api(payload);
    if(!accept())return;
    if(payload?.op==='manual')awaitingManual=true;
    render(d);
    if(payload?.op==='configure'){
      saved=JSON.stringify([d.folder,d.recipient,d.automatic]);
      document.querySelector('#backup-settings-feedback').textContent=d.connected?'Настройки сохранены. Теперь нажми «Создать копию» или дождись автоматической загрузки.':'Настройки сохранены. Теперь подключи Google Диск ниже.';
    }
    return d;
  }catch(e){
    if(!accept())return;
    latest=null;error.textContent=e.message;status.textContent='Нет свежего подтверждения от службы резервных копий.';
    if(payload?.op==='configure')document.querySelector('#backup-settings-feedback').textContent=e.message;
    if(payload?.op==='connect')document.querySelector('#backup-connect-feedback').textContent=e.message;
  }finally{if(payload)writing=false;buttons();release();}
}
form.addEventListener('submit',e=>{e.preventDefault();run({op:'configure',folder:form.folder.value.trim(),recipient:form.recipient.value.trim(),automatic:form.automatic.checked});});
now.onclick=()=>run({op:'manual'});
tokenForm.addEventListener('submit',async e=>{
  e.preventDefault();if(writing||!latest)return;
  const input=e.target.token,feedback=document.querySelector('#backup-connect-feedback'),token=input.value.trim();
  feedback.textContent='Сохраняю токен…';
  const d=await run({op:'connect',token});if(!d)return;
  if(input.value.trim()===token)input.value='';
  const missing=[];if(!d.folder)missing.push('ссылку на папку Google Диска');if(!d.recipient)missing.push('публичный ключ восстановления age1…');
  feedback.textContent='Токен сохранён на сервере. '+(missing.length?'Выше укажи '+missing.join(' и ')+' и нажми «Сохранить настройки».':'Настройки готовы. Нажми «Создать копию», чтобы проверить загрузку на Диск.');
});
// age's standard Bech32 encoding, using an X25519 identity generated entirely in this browser.
function bech32(hrp,bytes,upper=false){const chars='qpzry9x8gf2tvdw0s3jn54khce6mua7l',gen=[0x3b6a57b2,0x26508e6d,0x1ea119fa,0x3d4233dd,0x2a1462b3];let words=[],acc=0,bits=0;for(const b of bytes){acc=(acc<<8)|b;bits+=8;while(bits>=5){bits-=5;words.push((acc>>>bits)&31);}}if(bits)words.push((acc<<(5-bits))&31);const expand=[...hrp].map(c=>c.charCodeAt(0)>>>5).concat([0],[...hrp].map(c=>c.charCodeAt(0)&31));let chk=1;for(const v of expand.concat(words,[0,0,0,0,0,0])){const top=chk>>>25;chk=((chk&0x1ffffff)<<5)^v;for(let i=0;i<5;i++)if((top>>>i)&1)chk^=gen[i];}chk^=1;const check=Array.from({length:6},(_,i)=>(chk>>>(5*(5-i)))&31);const value=hrp+'1'+words.concat(check).map(w=>chars[w]).join('');return upper?value.toUpperCase():value;}
document.querySelector('#backup-key').onclick=async()=>{const release=hold();try{if(form.recipient.value&&!confirm('Создать новый ключ? Старые копии откроются только старым ключом.'))return;const pair=await crypto.subtle.generateKey({name:'X25519'},true,['deriveBits']);const raw=new Uint8Array(await crypto.subtle.exportKey('raw',pair.publicKey));const jwk=await crypto.subtle.exportKey('jwk',pair.privateKey);const binary=atob(jwk.d.replace(/-/g,'+').replace(/_/g,'/'));const secret=bech32('age-secret-key-',Uint8Array.from(binary,c=>c.charCodeAt(0)),true);const recipient=bech32('age',raw);const blob=new Blob(['# Relay recovery key — KEEP PRIVATE\n# public key: '+recipient+'\n'+secret+'\n'],{type:'text/plain'});if(!alive())return;const a=document.createElement('a');a.href=URL.createObjectURL(blob);urls.add(a.href);a.download='relay-recovery-key.txt';a.click();setTimeout(()=>{URL.revokeObjectURL(a.href);urls.delete(a.href)},10000);form.recipient.value=recipient;error.textContent='Сохрани файл восстановления отдельно. Затем сохрани настройки.';}catch(e){error.textContent='Браузер не смог создать X25519-ключ: '+e.message;}finally{release();}};
run();setInterval(()=>run(),5000);

});
