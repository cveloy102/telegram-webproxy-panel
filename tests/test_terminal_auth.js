'use strict';
// A single document may have several API requests receive 401 simultaneously.
const assert=require('node:assert/strict'), vm=require('node:vm'), fs=require('node:fs'), path=require('node:path');
const redirects=[], saved=[];
const context={
 document:{documentElement:{dataset:{}}},
 localStorage:{getItem(){return null},setItem(){}},
 sessionStorage:{setItem(key,value){saved.push([key,value])}},
 location:{pathname:'/control/telegram',replace(url){redirects.push(url)}},
 PanelView:{define(){}},
 window:{fetch:async input=>({status:input==='ok'?200:401})}
};
vm.createContext(context);
vm.runInContext(fs.readFileSync(path.join(__dirname,'../panel/static/terminal.js'),'utf8'),context);
(async()=>{
 const calls=await Promise.allSettled(Array.from({length:8},(_,i)=>context.window.fetch('/api/fixture-'+i)));
 assert.equal(calls.filter(r=>r.status==='rejected').length,8);
 assert.deepEqual(redirects,['/control/?next=%2Fcontrol%2Ftelegram']);
 assert.deepEqual(saved,[['pt-expired','1']]);
 assert.equal((await context.window.fetch('ok')).status,200);
 console.log('PASS: all concurrent 401 responses end locally; exactly one safe deep-link login redirect');
})().catch(err=>{console.error(err);process.exitCode=1});
