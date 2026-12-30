'use strict';
// Exercise selection and telemetry failure without a browser or VPN service.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const elements=new Map();
const element=selector=>{
  if(selector==='#dialogbody select[name="routing"]')return null;
  if(!elements.has(selector))elements.set(selector,{content:'csrf',innerHTML:'',textContent:'',disabled:false,open:false,isConnected:true,style:{},removeAttribute(name){delete this[name];},addEventListener(){},replaceChildren(){
    if(selector==='#dialogbody' && elements.has('#export-format')){
      elements.get('#export-format').isConnected=false;
      elements.delete('#export-format');
    }
  },close(){this.open=false;},showModal(){this.open=true;}});
  return elements.get(selector);
};
const user=(id,name,online)=>({id,name,online,enabled:true,allowed:true,grp:'Семья',address:'10.77.0.2',today:100,month:200,up:50,down:150,created:1,last:1,expires:0,quota:0,enforce:false,history:[],routing:id==='one'?'ru_split':'cascade'});
let response={host:'vpn.example.com',port:51820,paused:false,updated:1,telemetry_ok:true,routing:{ready:true,count:12987,fetched:1,checked:1,cascade_enabled:true,cascade_configured:true,can_rollback:true},users:[user('one','Первый',true),user('two','Второй <тест>',false)]};
let exitName='Нидерланды';let fail=false;let copied='';let promptValue=null;const actionPosts=[];const keyResponse={conf:'native config',vpn:'vpn://synthetic',filename:'Drug.vpn',enabled:true,qr:'fake-qr'};
const context=vm.createContext({document:{querySelector:element},AbortSignal,Intl,Date,Number,String,Set,Blob,URL,JSON,Error,console,navigator:{clipboard:{writeText:async text=>{copied=text;}}},setInterval(){},prompt:()=>promptValue,fetch:async(url,options)=>{if(fail)throw Error('Нет связи');
if(url.endsWith('/action')){
  const payload=JSON.parse(options.body);actionPosts.push(payload);
  if(payload.op==='delete')response={...response,users:response.users.filter(u=>u.id!==payload.id)};
  return {ok:true,json:async()=>({ok:true})};
}
if(url.endsWith('/key') && JSON.parse(options.body).format==='ru_beta'){
  return {ok:true,json:async()=>({filename:'Drug-RU-Beta.conf',enabled:true,conf:'beta config'})};
}
if(url.endsWith('/cascade/state'))return {ok:true,json:async()=>({name:exitName})};return {ok:true,json:async()=>url.endsWith('/key')?{...keyResponse,filename:JSON.parse(options.body).format==='amnezia'?'Drug.vpn':'Drug.conf'}:response};}});
require('./panelturn_view_vm.js')(require('node:path').join(__dirname,'../panel/static/amnezia.js'),context);
(async()=>{
  await vm.runInContext('refresh()',context);
  assert.match(element('#detail').innerHTML,/Первый/);
  assert.match(element('#detail').innerHTML,/Российские IP через RU/);
  assert.match(element('#users').innerHTML,/awg-route-split[^>]*>RU \+ EU<\/span>/);
  assert.match(element('#users').innerHTML,/awg-route-eu[^>]*>EU<\/span>/);
  assert.match(element('#routing-status').textContent,/RU-сетей/);
  assert.equal(element('#geo-rollback').disabled,false);
  element('#new').onclick();
  assert.match(element('#dialogbody').innerHTML,/value="ru_split" selected/);
  assert.match(element('#dialogbody').innerHTML,/RU \+ Нидерланды/);
  vm.runInContext('close()',context);
  assert.match(element('#users').innerHTML,/● Онлайн/);
  element('#users').onclick({target:{closest:()=>({dataset:{user:'two'}})}});
  assert.match(element('#detail').innerHTML,/Второй &lt;тест&gt;/);
  assert.match(element('#detail').innerHTML,/Всё через Нидерланды/);
  await element('#detail').onclick({target:{closest:()=>({dataset:{op:'rename',id:'two'}})}});
  assert.match(element('#dialogbody').innerHTML,/value="Второй &lt;тест&gt;"/);
  vm.runInContext('globalThis.savedAction=action;action=async p=>{globalThis.renamePayload=p;}',context);
  element('#rename-form').onsubmit({preventDefault(){},target:{elements:{name:{value:'Новое имя'}}}});
  assert.equal(context.renamePayload.op,'rename');assert.equal(context.renamePayload.id,'two');
  assert.equal(context.renamePayload.name,'Новое имя');
  vm.runInContext('action=savedAction;close()',context);
  exitName='Узел <тест> & 2';
  vm.runInContext('nextNameUpdate=0',context);
  await vm.runInContext('refresh()',context);
  assert.match(element('#detail').innerHTML,/Узел &lt;тест&gt; &amp; 2/);
  element('#new').onclick();
  assert.match(element('#dialogbody').innerHTML,/Узел &lt;тест&gt; &amp; 2/);
  vm.runInContext('close();nextNameUpdate=0',context);
  exitName='';
  await vm.runInContext('refresh()',context);
  assert.match(element('#detail').innerHTML,/Всё через каскад/);
  response.routing.cascade_enabled=false;
  await vm.runInContext('refresh()',context);
  assert.match(element('#users').innerHTML,/awg-route-direct[^>]*>RU<\/span>/);
  assert.doesNotMatch(element('#users').innerHTML,/>EU<\/span>/);
  response.routing.cascade_enabled=true;
  await vm.runInContext('refresh()',context);
  element('#detail').onclick({target:{closest:()=>({dataset:{op:'routing',id:'two'}})}});
  assert.match(element('#dialogbody').innerHTML,/value="cascade" selected/);
  vm.runInContext('close()',context);
  assert.match(element('#detail').innerHTML,/○ Офлайн/);
  await vm.runInContext('refresh()',context);
  assert.match(element('#detail').innerHTML,/Второй &lt;тест&gt;/);
  await element('#detail').onclick({target:{closest:()=>({dataset:{op:'key',id:'two'}})}});
  assert.match(element('#dialogbody').innerHTML,/AmneziaWG/);
  assert.match(element('#dialogbody').innerHTML,/AmneziaVPN/);
  assert.equal(element('#download').download,'Drug.conf');
  const switchExport=async value=>{
    const target=element('#export-format');
    target.value=value;
    await target.onchange({target});
  };
  const oldDownload=element('#download').href;
  await switchExport('amnezia');
  assert.equal(element('#download').download,'Drug.vpn');
  assert.notEqual(element('#download').href,oldDownload);
  assert.match(element('#dialogbody').innerHTML,/vpn:\/\/synthetic/);
  await element('#copy-vpn').onclick();
  assert.equal(copied,'vpn://synthetic');
  await switchExport('ru_beta');
  const html=element('#dialogbody').innerHTML;
  assert.match(html,/RU-Beta для iOS/);
  assert.match(html,/AutoTurn/);
  assert.match(html,/Claude Code/);
  assert.match(html,/утечка IP/);
  assert.doesNotMatch(html,/id="qr"|id="vpn-key"|id="copy-vpn"/);
  assert.equal(element('#download').download,'Drug-RU-Beta.conf');
  assert.equal(await (await fetch(element('#download').href)).text(),'beta config');
  await switchExport('awg');
  assert.equal(element('#download').download,'Drug.conf');
  assert.match(element('#dialogbody').innerHTML,/id="qr"/);
  const oldURL=element('#download').href;
  const select=element('#export-format');
  fail=true;
  await switchExport('ru_beta');
  fail=false;
  assert.equal(select.value,'awg');
  assert.equal(element('#download').href,oldURL);
  assert.equal(element('#export-error').textContent,'Нет связи');
  vm.runInContext('close()',context);
  response.routing.cascade_configured=false;response.routing.cascade_enabled=false;
  await vm.runInContext('refresh()',context);
  assert.equal(element('#routing-panel').hidden,true);
  assert.match(element('#detail').innerHTML,/Прямой выход через сервер/);
  assert.doesNotMatch(element('#detail').innerHTML,/Норвег|data-op="routing"|data-op="route_check"/);
  assert.match(element('#users').innerHTML,/>DIRECT<\/span>/);
  element('#new').onclick();
  assert.doesNotMatch(element('#dialogbody').innerHTML,/name="routing"|Норвег/);
  vm.runInContext('close()',context);
  response.routing.cascade_configured=true;
  await vm.runInContext('refresh()',context);
  assert.equal(element('#routing-panel').hidden,false);
  element('#new').onclick();
  assert.match(element('#dialogbody').innerHTML,/name="routing"/);
  vm.runInContext('close()',context);
  // Cancel and an inexact name are handled before the authenticated POST.
  // Case, surrounding spaces and literal symbols must match the stored name.
  const deleteClick=()=>element('#detail').onclick({target:{closest:()=>({dataset:{op:'delete',id:'two'}})}});
  promptValue=null;
  await deleteClick();
  assert.equal(actionPosts.length,0);
  for(const wrong of ['Второй','второй <тест>','Второй <тест> ']){
    promptValue=wrong;await deleteClick();
    assert.equal(actionPosts.length,0);
    assert.match(element('#message').textContent,/Введи точное имя профиля.*Удаление отменено/);
    assert.equal(response.users.length,2);
  }
  promptValue='Второй <тест>';
  await deleteClick();
  assert.deepEqual(actionPosts,[{op:'delete',id:'two',confirm_name:'Второй <тест>'}]);
  assert.equal(response.users.length,1);
  assert.match(element('#detail').innerHTML,/Первый/);
  fail=true;
  await vm.runInContext('refresh()',context);
  assert.match(element('#detail').innerHTML,/Нет свежих данных/);
  assert.doesNotMatch(element('#users').innerHTML,/● Онлайн/);
  assert.equal(element('#new').disabled,true);
  assert.equal(element('#geo-update').disabled,true);
  fail=false;response={...response,telemetry_ok:true,users:[user('one','Первый',true)]};
  await vm.runInContext('refresh()',context);
  assert.match(element('#detail').innerHTML,/Первый/);
  response={...response,users:[]};
  await vm.runInContext('refresh()',context);
  assert.match(element('#detail').innerHTML,/Выдай первый ключ/);
  console.log('PASS: AWG details selection, escaped names, offline/stale telemetry and deleted selection, exact delete confirmation/no invalid POST');
})().catch(error=>{console.error(error);process.exitCode=1;});
