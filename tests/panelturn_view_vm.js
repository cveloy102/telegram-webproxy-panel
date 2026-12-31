'use strict';
const fs=require('node:fs'),vm=require('node:vm');
module.exports=function mountViewSource(file,ctx){
 let factory;
 vm.runInContext(fs.readFileSync(require('node:path').join(__dirname,'../panel/static/profile-order.js'),'utf8'),ctx);
 ctx.PanelView={define(name,fn){factory=fn}};
 ctx.motion??=null;ctx.navigationGuard??=()=>{};ctx.onDispose??=()=>{};ctx.hold??=()=>()=>{};ctx.alive??=()=>true;
 ctx.onWindow??=(...args)=>ctx.window?.addEventListener(...args);
 vm.runInContext(fs.readFileSync(file,'utf8'),ctx);
 if(!factory)throw Error('Missing view factory in '+file);
 const code=factory.toString(),start=code.indexOf('){')+2,end=code.lastIndexOf('}');
 if(start<2||end<start)throw Error('Invalid view factory in '+file);
 vm.runInContext("'use strict';"+code.slice(start,end),ctx);
};
