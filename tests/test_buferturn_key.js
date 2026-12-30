'use strict';
// Drive the actual deferred panel script with synthetic keys and a strict admission stub.
const assert = require('node:assert/strict');
const {createHash, webcrypto} = require('node:crypto');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const {setImmediate: settled} = require('node:timers/promises');
const room = [
  {id:'9'.repeat(12)+'40008000'+'9'.repeat(12),name:'Моя'},
  {id:'3'.repeat(12)+'40008000'+'3'.repeat(12),name:'Друга'}
];
const one = Buffer.alloc(32, 11), two = Buffer.alloc(32, 23);
const fixture = seed => ['ct2', seed.toString('base64url'), Buffer.alloc(32, 31).toString('base64url')].join('.');
const space = seed => createHash('sha256').update('clipturn/space/v2:').update(seed).digest('hex');
const expectedSpace = new Map([[room[0].id,space(one)],[room[1].id,space(two)]]);

class Node {
  constructor() { this.listeners = {}; this.attributes = {}; this.value = ''; this.textContent = ''; }
  addEventListener(type, fn) { this.listeners[type] = fn; }
  setAttribute(key, value) { this.attributes[key] = value; }
  focus() { this.focused = true; }
  replaceChildren(...choices) { this.value = choices[0]?.value || ''; }
  fire(type, props = {}) {
    const event = {isTrusted:true, preventDefault(){ this.prevented = true; }, ...props};
    return {done:this.listeners[type]?.(event), event};
  }
}
const nodes = new Map(), requests = [], accepted = [];
const b = key => {
  if (!nodes.has(key)) nodes.set(key, new Node());
  return nodes.get(key);
};
const document = {hidden:false, querySelector:() => ({content:'synthetic-csrf'}),
  getElementById:id => b(id.slice(3)), addEventListener:(...args) => b('@document').addEventListener(...args)};
const window = b('@window'), frame = {};
b('feed').value = room[0].id;
b('issue-mode').value = b('create-mode').value = 'here';
let read = async () => fixture(one), reads = 0, rejectInvite = false;
const response = (body, status = 200) => ({
  ok:status < 400, status, headers:{get:()=> 'application/json'}, json:async () => body,
});
const ctx = vm.createContext({document, window, location:{protocol:'https:'}, self:frame, top:frame,
  isSecureContext:true, crypto:webcrypto, TextEncoder, URL, atob, btoa, AbortController,
  Option:class {constructor(text, value) { this.text = text; this.value = value; }},
  navigator:{clipboard:{readText:async () => { reads++; return read(); }}},
  setTimeout:()=> 1, clearTimeout:()=> {},
  fetch:async (endpoint, options) => {
    const data = options.body ? JSON.parse(options.body) : undefined;
    requests.push({endpoint, data});
    if (endpoint.endsWith('/state')) return response({address:'https://bufer.example.test', feeds:room});
    assert.equal(endpoint, '/control/api/buferturn/invitations');
    assert.deepEqual(Object.keys(data).sort(), ['id','invite','space']);
    assert.match(data.space, /^[a-f0-9]{64}$/u);
    assert.match(data.invite, /^[a-f0-9]{64}$/u);
    if (data.space !== expectedSpace.get(data.id)) return response({
      error:'conflict', message:'Ключ не от этой ленты.'
    }, 409);
    if(rejectInvite)return response({message:'Temporary outage'},503);
    accepted.push(data.id);
    return response({expiresAt:Date.now() + 3600000}, 201);
  }
});
ctx.navigationGuard=()=>{};ctx.hold=()=>()=>{};ctx.onWindow=(...args)=>window.addEventListener(...args);
let dispose;ctx.onDispose=fn=>{dispose=fn};
ctx.PanelView={define(name,fn){assert.equal(name,'buferturn');fn(ctx)}};
vm.runInContext(fs.readFileSync(path.resolve(__dirname,'../panel/static/buferturn.js'),'utf8'),ctx);
const click = (id, props) => b(id).fire('click',props).done;
const submit = () => b('issue').fire('submit').done;
const change = (id, value) => { b(id).value = value; b(id).fire('change'); };
const paste = (text, isTrusted = true) => b('manual-entry').fire('paste', {
  isTrusted, clipboardData:{getData:type => {assert.equal(type,'text/plain'); return text;}}
});
const keyMissing = () => {
  assert.equal(b('issue-button').disabled, true);
  assert.equal(b('manual-entry').value, '');
  assert.doesNotMatch(b('local-key').textContent,/Ключ принят/u);
};
const keyAccepted = () => {
  assert.equal(b('issue-button').disabled, false);
  assert.equal(b('manual-entry').value, '');
  assert.equal(b('manual').hidden, true);
  assert.match(b('local-key').textContent,/Ключ принят/u);
};
(async () => {
  await settled();
  assert.equal(reads, 0, 'no clipboard startup probe');
  assert.equal(b('paste-key').disabled, false);
  assert.deepEqual(requests.map(value => value.endpoint), ['/control/api/buferturn/state']);
  await click('paste-key', {isTrusted:false});
  assert.equal(reads, 0, 'synthetic click cannot read');
  keyMissing();
  read = async () => 'not a key';
  await click('paste-key');
  keyMissing();
  assert.match(b('error').textContent,/действительный код/u);
  read = async () => ' \n' + fixture(one) + '\n';
  await click('paste-key');
  keyAccepted();
  assert.equal(requests.length, 1, 'pasting does not call the API');
  assert.equal(b('issue-button').focused, true);
  await submit();
  assert.deepEqual(accepted, [room[0].id]);
  assert.equal(b('code').textContent, '', 'no display without reveal');
  click('reveal');
  assert.match(b('code').textContent, /^ct2\./u);
  assert.notEqual(b('code').textContent, fixture(one), 'admission is a fresh code');
  document.hidden = true; b('@document').fire('visibilitychange');
  assert.equal(b('code').textContent, '');
  assert.equal(b('result').hidden, true);
  keyMissing();
  document.hidden = false; b('@document').fire('visibilitychange');

  // A valid code for another room is syntactically accepted but cannot issue to this room.
  read = async () => fixture(two);
  await click('paste-key');
  keyAccepted();
  await submit();
  keyMissing();
  assert.deepEqual(accepted, [room[0].id]);
  assert.equal(b('result').hidden, true);
  assert.match(b('error').textContent, /не от этой ленты/u);
  assert.equal(requests.at(-1).data.id, room[0].id);

  change('feed', room[1].id);
  read = async () => { throw new Error('synthetic clipboard denial'); };
  await click('paste-key');
  assert.equal(b('manual').hidden, false);
  assert.equal(b('manual-entry').focused, true);
  b('manual-entry').value = fixture(two);
  b('manual-entry').fire('input');
  keyMissing();
  assert.equal(b('manual-entry').fire('beforeinput').event.prevented, true);
  assert.equal(b('manual-entry').fire('drop').event.prevented, true);
  assert.equal(paste(fixture(two),false).event.prevented, true);
  keyMissing();
  assert.equal(paste('bad').event.prevented, true);
  keyMissing();
  assert.equal(b('manual').hidden, false);
  assert.equal(paste(fixture(two)).event.prevented, true);
  keyAccepted();
  await submit();
  assert.deepEqual(accepted, [room[0].id,room[1].id]);

  click('reveal');
  assert.match(b('code').textContent, /^ct2\./u);
  click('drop-key');
  keyMissing();
  assert.equal(b('result').hidden, true);
  assert.equal(b('code').textContent, '', 'forget clears the result that contains the same key');
  click('paste-manual');
  assert.equal(b('manual').hidden, false);
  assert.equal(b('manual').fire('keydown',{key:'Escape'}).event.prevented, true);
  assert.equal(b('manual').hidden, true);
  assert.equal(b('paste-manual').focused, true);
  click('paste-manual');
  click('cancel-paste');
  assert.equal(b('manual').hidden, true);

  const cancelEvents = [
    () => { change('feed',room[0].id); change('feed',room[1].id); },
    () => { change('issue-mode','offline'); change('issue-mode','here'); },
    () => { document.hidden = true; b('@document').fire('visibilitychange');
      document.hidden = false; b('@document').fire('visibilitychange'); },
    () => click('forget'),
    () => b('@window').fire('pagehide'),
    () => click('refresh'),
  ];
  for (const cancel of cancelEvents) {
    let release;
    read = () => new Promise(resolve => { release = resolve; });
    const delayed = click('paste-key');
    await cancel();
    release(fixture(two));
    await delayed;
    keyMissing();
    assert.equal(b('manual').hidden, true);
  }
  change('issue-mode','offline');
  assert.equal(b('issue-here').hidden, true);
  assert.equal(b('issue-button').disabled, false);
  b('issue-space').value = space(two);
  b('issue-invite').value = 'a'.repeat(64);
  await submit();
  assert.deepEqual(accepted, [room[0].id,room[1].id,room[1].id]);
  assert.equal(b('reveal').hidden, true, 'offline flow does not manufacture a secret');
  rejectInvite=true;
  await submit();
  assert.equal(b('retry').hidden,false);
  // A refresh or a programmatic selection change must not send the pending invite for an old feed.
  const beforeRetry=requests.length;
  b('feed').value=room[0].id;
  await click('retry');
  assert.equal(requests.length,beforeRetry);
  assert.equal(b('retry').hidden,true);
  change('feed',room[1].id);
  await submit();
  assert.equal(b('retry').hidden,false);
  rejectInvite=false;
  await click('retry');
  assert.equal(b('retry').hidden,true);
  assert.deepEqual(requests.at(-2).data,requests.at(-1).data,'same feed and exact pending invite are retried');
  const wire = JSON.stringify(requests);
  for (const seed of [one,two]) assert.ok(!wire.includes(seed.toString('base64url')));
  assert.ok(!wire.includes('ct2.'));
  console.log('PASS: explicit clipboard, paste-only fallback, stale reads, wrong feed, visibility and digest-only issue');
})().catch(error => { console.error(error); process.exitCode = 1; });
