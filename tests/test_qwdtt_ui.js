'use strict';
// qWDTT page without a browser or a qWDTT server: rendering, routing switch, actions and failures.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const elements=new Map();
const element=selector=>{
  if(!elements.has(selector))elements.set(selector,{content:'csrf',innerHTML:'',textContent:'',value:'',disabled:false,hidden:false,open:false,style:{},addEventListener(){},replaceChildren(){},close(){this.open=false;},showModal(){this.open=true;}});
  return elements.get(selector);
};
const now=Math.floor(Date.now()/1000);
const profile=(id,label,extra={})=>({id,label,vk_hash:'AbCdEfGh12345678',max_devices:1,expires_at:now+30*86400,is_deactivated:false,down_bytes:1024,up_bytes:2048,active_devices:0,bound_devices:0,...extra});
let response={host:'qwdtt.example.com',port:56000,online:true,error:'',checked_at:now,events:[{time:now,action:'Создан профиль',label:'Папа <script>'}],
  routing:{mode:'cascade',cascade_configured:true,cascade_enabled:true,error:''},
  profiles:[profile('one','Папа',{active_devices:1,bound_devices:1}),profile('two','Брат <b>',{expires_at:now+3*86400})]};
let fail=false,posted=[],copied='';
const settle=()=>new Promise(r=>setTimeout(r,10));
const context=vm.createContext({document:{querySelector:element},Intl,Date,Math,Number,String,Set,JSON,Error,console,
  navigator:{clipboard:{writeText:async text=>{copied=text;}}},confirm:()=>true,prompt:()=>'Папа',setInterval(){},
  fetch:async(url,options)=>{
    if(fail)throw Error('Сеть недоступна');
    if(options.method==='POST'){posted.push([url,JSON.parse(options.body)]);if(url.endsWith('/key'))return {ok:true,json:async()=>({uri:'qwdtt://config?pass=secret',qr:'fake-qr'})};return {ok:true,json:async()=>({})};}
    return {ok:true,json:async()=>JSON.parse(JSON.stringify(response))};
  }});
vm.runInContext(fs.readFileSync(require('node:path').join(__dirname,'../panel/static/qwdtt.js'),'utf8'),context);
(async()=>{
  await vm.runInContext('refresh()',context);
  assert.equal(element('#count-all').textContent,2);
  assert.equal(element('#count-online').textContent,1);
  assert.equal(element('#count-soon').textContent,1);
  assert.match(element('#users').innerHTML,/Брат &lt;b&gt;/);
  assert.doesNotMatch(element('#events').innerHTML,/<script>/);
  assert.match(element('#detail').innerHTML,/Папа/);
  assert.match(element("#detail").innerHTML,/data-op="unbind"/);
  assert.match(element('#detail').innerHTML,/Весь трафик через каскад/);
  assert.equal(element('#routing-panel').hidden,false);
  assert.equal(element('#routing-mode').value,'cascade');
  // The second profile has no bound device: no unbind button there.
  element('#users').onclick({target:{closest:()=>({dataset:{user:'two'}})}});
  assert.doesNotMatch(element("#detail").innerHTML,/data-op="unbind"/);
  // Routing switch posts the new mode for all profiles.
  element('#routing-mode').value='ru_split';
  element('#routing-form').onsubmit({preventDefault(){}});await settle();
  assert.deepEqual(posted.at(-1),['/control/api/qwdtt/action',{op:'routing',routing:'ru_split'}]);
  // Unbind and delete send the right operation for the selected profile.
  element('#users').onclick({target:{closest:()=>({dataset:{user:'one'}})}});
  await element('#detail').onclick({target:{closest:()=>({dataset:{op:'unbind'}})}});await settle();
  assert.deepEqual(posted.at(-1)[1],{op:'unbind',id:'one'});
  await element('#detail').onclick({target:{closest:()=>({dataset:{op:'delete'}})}});await settle();
  assert.deepEqual(posted.at(-1)[1],{op:'delete',id:'one',confirm_name:'Папа'});
  // Import link and QR.
  await element('#detail').onclick({target:{closest:()=>({dataset:{op:'key'}})}});
  assert.match(element('#dialogbody').innerHTML,/qwdtt:\/\/config\?pass=secret/);
  assert.equal(element('#qr').src,'data:image/png;base64,fake-qr');
  await element('#copy').onclick();assert.equal(copied,'qwdtt://config?pass=secret');
  vm.runInContext('close()',context);
  // Create form sends every field.
  element('#new').onclick();
  element('#create').onsubmit({preventDefault(){},target:{elements:{name:{value:'Мой'},hash:{value:'https://vk.com/call/join/AbCdEfGh12345678'},days:{value:'30'},devices:{value:'1'}}}});
  await settle();
  assert.deepEqual(posted.at(-1)[1],{op:'create',name:'Мой',hash:'https://vk.com/call/join/AbCdEfGh12345678',days:'30',devices:'1'});
  // Without a cascade the routing panel hides and the profile says it leaves through this server.
  response.routing.cascade_configured=false;
  await vm.runInContext('refresh()',context);
  assert.equal(element('#routing-panel').hidden,true);
  assert.match(element('#detail').innerHTML,/выходит через этот сервер/);
  // qWDTT unreachable: a warning, no online count, creating disabled.
  response.online=false;response.error='Нет ответа от qWDTT.';
  await vm.runInContext('refresh()',context);
  assert.match(element('#alerts').innerHTML,/Нет ответа от qWDTT/);
  assert.equal(element('#count-online').textContent,'—');
  assert.equal(element('#new').disabled,true);
  fail=true;await vm.runInContext('refresh()',context);
  assert.match(element('#message').textContent,/Сеть недоступна/);
  console.log('PASS: qWDTT UI rendering, routing switch, unbind, delete, export and failures');
})().catch(error=>{console.error(error);process.exit(1);});
