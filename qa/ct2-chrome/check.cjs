'use strict';
const f = require('node:fs');

const paths = require('node:path');
const shell = require('node:child_process');
let pw;
try { pw = require('playwright-core'); } catch { pw = require('playwright'); }
const dir = process.env.QA_TEMP;
const origin = 'https://localhost:' + process.env.QA_PORT;
const mode = process.argv[2];
let current = 'start', count = 0, nativeVault = false, vaultProvisionedForReplace = false;
const controls = JSON.parse(f.readFileSync(dir + '/controls.json'));
const code = (a,b) => 'ct2.' + Buffer.alloc(32,a).toString('base64url') + '.' + Buffer.alloc(32,b).toString('base64url');
const known = [code(65, 73),code(66, 74),code(67,75)];
const seen = new Set(known);
const step = name => { current = name; };
const confirm = (fact, name) => { if (!fact) { const why=new Error(name); why.name='CheckFailure'; throw why; } count++; console.log('PASS: '+name); };
const capture = () => shell.execFileSync('import', ['-silent','-window','root','png:-'], {maxBuffer:10e6});
function screen(fine=false) {
  const image=capture();
  const rendered=fine ? shell.execFileSync('convert', ['png:-','-crop','620x640+790+150','+repage','-resize','200%','-colorspace','gray','-contrast-stretch','1%x1%','png:-'], {input:image,maxBuffer:10e6}) : image;
  const lines = shell.execFileSync('tesseract', ['stdin','stdout','--psm',fine?'6':'11','tsv'], {input:rendered,maxBuffer:1e6,stdio:['pipe','pipe','ignore']}).toString();
  const scale=fine?2:1,dx=fine?790:0,dy=fine?150:0;
  return lines.split('\n').slice(1).map(r => r.split('\t')).filter(r => r.length === 12)
    .map(r => ({word:r[11].trim().toLowerCase().replace(/[^a-z]/gu,''), x:+r[6]/scale+dx, y:+r[7]/scale+dy, w:+r[8]/scale, h:+r[9]/scale}));
}
const words = rows => rows.map(r=>r.word).filter(Boolean).join(' ');
const hasPrompt = rows => /\b(?:save|update|replace|change)(?: (?!(?:password|passcode)\b)[a-z]+){0,3} (?:password|passcode)\b|\bnever\b.*\bsave\b/u.test(words(rows));
function classifyNative(rows) {
  const terms=new Set(rows.map(r=>r.word));
  const paired=(verbs,nouns)=>rows.some(left=>verbs.includes(left.word) && rows.some(right=>
    nouns.includes(right.word) && Math.abs(left.y-right.y)<12 && right.x>left.x &&
    right.x-left.x<270 && left.y<650 && left.x>500));
  const save=paired(['save'],['password','passcode']);
  const update=paired(['update','replace','change'],['password','passcode']);
  const clipboard=terms.has('clipboard') && (terms.has('allow') || terms.has('block') || terms.has('permission'));
  const broad=hasPrompt(rows);
  return {type:update?'update-or-replace':save?'save':clipboard?'clipboard-permission':broad?'unclassified-ocr':'none',
    sameLineSave:save,sameLineUpdate:update,clipboardWords:clipboard,broadPasswordMatch:broad,
    neverLabel:terms.has('never'),allowLabel:terms.has('allow'),blockLabel:terms.has('block')};
}
const delay = ms => new Promise(r => setTimeout(r,ms));
const safeError = err => [err.code ?? err.name, err.status ?? '', String(err.stderr ?? '').match(/(?:SyntaxError|OperationalError|XTEST|Can't open display|unknown command|command not found)/ig)?.join(',') ?? ''].join(' ');
const nativeKey = (...key) => shell.execFileSync('xdotool', ['key', '--clearmodifiers', ...key], {stdio:'ignore'});
const scanForCt2 = (base, markers) => {
  let n=0;
  for (const e of f.readdirSync(base,{withFileTypes:true})) {
    const local=paths.join(base,e.name);
    if (e.isSymbolicLink()) continue;
    if (e.isDirectory()) { n+=scanForCt2(local,markers); continue; }
    if (!e.isFile() || f.statSync(local).size>64*1024*1024) continue;
    const b=f.readFileSync(local);
    if (markers.some(mark=>b.includes(Buffer.from(mark)))) n++;
  }
  return n;
};
(async () => {
  const cdp = f.readFileSync(dir + '/profile/DevToolsActivePort','utf8').split('\n')[0];
  const browser = await pw.chromium.connectOverCDP('http://127.0.0.1:' + cdp);
  const ctx = browser.contexts()[0];
  await ctx.grantPermissions(['clipboard-read','clipboard-write'], {origin});
  const p = ctx.pages()[0], L = id => p.locator('#bt-' + id);
  p.setDefaultTimeout(4500);
  const internals = await ctx.newPage();
  await internals.goto('chrome://password-manager-internals/');
  confirm((await internals.title()).toLowerCase().includes('password'), 'real Chrome Password Manager internals page');
  let internalLogBase = '';
  const manager = mode==='headed' ? await ctx.newPage() : null;
  if (manager) await manager.goto('chrome://password-manager/passwords');
  const loginRows = async () => {
    if (!manager) return 0;
    try {
      return await Promise.race([manager.evaluate(expectedOrigin=>new Promise(resolve=>{
        if (!chrome?.passwordsPrivate?.getSavedPasswordList) return resolve(-1);
        chrome.passwordsPrivate.getSavedPasswordList(entries=>{
          if (!Array.isArray(entries)) return resolve(-1);
          // Never obtain usernames or password plaintext; just count the test origin's entries.
          resolve(entries.filter(entry=>[entry.urls?.signonRealm,entry.urls?.link,...(entry.affiliatedDomains??[]).flatMap(domain=>[domain.url,domain.signonRealm])].some(u=>{
            try { return new URL(u).origin===expectedOrigin; } catch { return false; }
          })).length);
        });
      }),origin),delay(1200).then(()=>-1)]);
    } catch { return -1; }
  };
  if (manager) confirm(await loginRows()===0, 'disposable Chrome vault starts empty for the test origin');
  const stableRows = async () => { for(let i=0;i<3;i++) {const n=await loginRows(); if(n>=0) return n; await delay(110);} return -1; };
  const phaseStart=Date.now();
  const observeManual = async label => {
    if(mode!=='headed') return null;
    const tMs=Date.now()-phaseStart;
    const native=classifyNative(screen());
    const controls=await p.evaluate(()=>{
      const el=document.querySelector('#bt-manual-entry'), focused=document.activeElement?.id;
      return {passwordFields:document.querySelectorAll('input[type=password]').length, textareaHasValue:Boolean(el?.value),
        hasPlaceholder:Boolean(el?.hasAttribute('placeholder')), hasFormOwner:Boolean(el?.form), hasName:Boolean(el?.name),
        manualHidden:Boolean(document.querySelector('#bt-manual')?.hidden),
        focus: ['bt-manual-entry','bt-issue-button','bt-paste-manual','bt-reveal','bt-clear-result'].includes(focused) ? focused :'other',
        secure:isSecureContext, visible:!document.hidden};
    });
    const vaultRows=await stableRows();
    console.log('QA evidence '+JSON.stringify({label,tMs,native,vaultRows,controls}));
    return {native,vaultRows,controls};
  };
  const manualSeen=[];
  const manualEvidence = async label => {const sample=await observeManual(label); if(sample) manualSeen.push(sample); return sample;};

  const issues = [];
  let ct2Leaks=0;
  p.on('request', req => {
    const body = req.postData() ?? '';
    if (req.url().includes('ct2.') || body.includes('ct2.') || known.some(k=>req.url().includes(k) || body.includes(k))) ct2Leaks++;
    if (new URL(req.url()).pathname === '/control/api/buferturn/invitations') {
      try { issues.push(JSON.parse(body)); } catch { issues.push(null); }
    }
  });
  await p.bringToFront();
  step('owner login');
  const home = await p.goto(origin + '/control/');
  confirm(home?.ok() && new URL(p.url()).origin === origin && (await home.securityDetails()).issuer.includes('BuferChromeQa'), 'trusted HTTPS to a loopback-only fixture');
  await p.locator('input[name=password]').pressSequentially(controls.password);
  await p.locator('input[name=otp]').pressSequentially(controls.recovery);
  await p.locator('button[type=submit], form[action="/control/login"] button').click();
  await p.waitForFunction(()=>!document.querySelector('form[action="/control/login"]'));
  confirm(true, 'actual panel owner authentication with a dummy password and one-time recovery code');
  await delay(800);
  if (mode === 'headed') {
    step('native positive control');
    let rows=[]; let save; let header;
    for (let i=0;i<6;i++) {
      rows = screen();
      if (hasPrompt(rows)) { header = rows.find(r=>r.word==='save' && rows.some(x=>x.word==='password' && Math.abs(x.y-r.y)<14 && x.x>r.x)); break; }
      await delay(250);
    }
    confirm(Boolean(header) && classifyNative(rows).type==='save', 'owner login visibly opens native Chrome Save password UI (diagnostic calibration)');
    const fine=screen(true), labels=[...rows,...fine];
    save=labels.filter(r=>/^save$/u.test(r.word) && r.y>header.y+25 && r.y<700 && r.x>header.x-100).sort((a,b)=>b.y-a.y)[0];
    const safeLabels = labels.filter(r => ['save','password','never','update','not','now','cancel','username','manage','device','account'].includes(r.word)).map(r => r.word+'@'+r.x+','+r.y).join(' ');
    console.log('Native cues (positions only): '+safeLabels);
    if (save) {
      try {
        shell.execFileSync('xdotool', ['mousemove',String(Math.round(save.x+save.w/2)),String(Math.round(save.y+save.h/2))],{stdio:['ignore','pipe','pipe']});
        shell.execFileSync('xdotool', ['click','1'],{stdio:['ignore','pipe','pipe']});
        console.log('Native Save button clicked.');
      } catch (error) { console.log('Native click harness diagnostic: '+safeError(error)); }
      // The credential is visible to the manager before the native dismissal animation ends.
      for (let i=0;i<10;i++) {
        if ((await loginRows())===1 && !hasPrompt(screen())) { nativeVault=true; break; }
        await delay(220);
      }
      if (!nativeVault) console.log('Native diagnostic: '+(await loginRows())+' rows reflected by Chrome, popup visible: '+hasPrompt(screen()));
    }
    if (nativeVault) {
      confirm(true, 'native Save creates exactly one dummy Chrome vault entry and dismisses the owner password prompt');
    } else {
      console.log('LIMIT: native save UI seen, but vault write not confirmed. Continue the paste checks; replacement with an existing vault entry is NOT established.');
      try { nativeKey('Escape'); } catch (err) { console.log('Native Escape harness diagnostic: '+safeError(err)); }
      step('independent synthetic credential in actual Chrome');
      const added = await manager.evaluate(async ({url,password})=>{
        try {
          await chrome.passwordsPrivate.addPassword({url,username:'fixture-owner',password,note:'',useAccountStore:false});
          return true;
        } catch { return false; }
      },{url:origin+'/control/', password:controls.password});
      for (let i=0; i<10 && (await loginRows()) < 1; i++) await delay(200);
      vaultProvisionedForReplace = added && (await loginRows())===1;
      if (vaultProvisionedForReplace) confirm(true,'one existing synthetic credential created through Chrome Password Manager before both CT2 flows');
      else console.log('LIMIT: Chrome fixture could not establish an existing credential for a separate Replace test.');
      await p.bringToFront();
    }
  } else {
    console.log('LIMIT: headless run does NOT establish native Chrome password-save prompt or vault behavior.');
  }
  internalLogBase = await internals.locator('body').innerText();
  step('ready/no credential controls');
  await p.goto(origin+'/control/buferturn');
  await p.waitForFunction(()=>document.querySelector('#bt-feed')?.options.length===2 &&
    !document.querySelector('#bt-paste-key').disabled);
  confirm(await p.locator('input[type=password]').count()===0, 'no password inputs on invitation page');
  confirm(await L('manual-entry').evaluate(e=>e.tagName==='TEXTAREA' && !e.form && !e.name && !e.closest('form')), 'manual paste sink has no form owner or serialization name');
  confirm(await L('manual').isHidden() && await L('issue-button').isDisabled(), 'safe initial UI, no key and no pending invite');
  const writeClip = key => p.evaluate(text=>navigator.clipboard.writeText(text),key);
  const clear = async () => {
    if (await L('result').isVisible()) await L('clear-result').click();
    if (await L('drop-key').isVisible()) await L('drop-key').click();
  };
  const assertAccepted = () => p.waitForFunction(()=>document.querySelector('#bt-local-key')?.textContent.startsWith('Ключ принят.') &&
    !document.querySelector('#bt-issue-button')?.disabled);
  const assertNotAccepted = async () => (await L('issue-button').isDisabled()) && (await L('drop-key').isHidden()) && ((await L('manual-entry').inputValue()) === '');
  step('normal paste gesture and grant');
  await writeClip(known[0]);
  await L('paste-key').press('Enter');
  await assertAccepted();
  confirm(await L('issue-button').evaluate(e=>document.activeElement===e), 'intentional keyboard paste focuses the issue action');
  confirm(await L('manual-entry').inputValue()==='' && await L('manual').isHidden(), 'clipboard is accepted in memory, never populated in the fallback input');
  await L('issue-button').press('Enter');
  await L('result').waitFor({state:'visible'});
  confirm(await L('code').isHidden() && await L('code').textContent()==='', 'issued invitation is not revealed in DOM by default');
  await L('reveal').click();
  const issued = await L('code').textContent();
  confirm(issued.startsWith(known[0].split('.').slice(0,2).join('.')+'.') && !known.includes(issued), 'revealed code keeps the intended seed and uses a fresh invitation part');
  seen.add(issued);
  await delay(350);
  if (mode==='headed') confirm(!hasPrompt(screen()) && (!(nativeVault || vaultProvisionedForReplace) || (await loginRows())===1),'no native Save/Update prompt after the primary CT2 flow');
  await L('drop-key').click();
  confirm(await assertNotAccepted() && await L('result').isHidden() && await L('code').textContent()==='','forget wipes both imported key and displayed invitation');
  await writeClip('synthetic-invalid-key');
  await L('paste-key').click();
  await p.waitForFunction(()=>Boolean(document.querySelector('#bt-error')?.textContent));
  confirm(await assertNotAccepted(),'malformed clipboard data cannot enable issue');
  step('native manual fallback and focus');
  const beforeManual=await manualEvidence('before-opening-manual');
  await L('paste-manual').press('Enter');
  await manualEvidence('after-focusing-empty-manual-entry');
  confirm(await L('manual-entry').evaluate(e=>document.activeElement===e),'manual fallback opens with keyboard focus');
  await L('manual-entry').press('x');
  confirm(await L('manual-entry').inputValue()==='', 'typing cannot populate the paste-only field');
  await L('manual-entry').press('Escape');
  confirm(await L('manual').isHidden() && await L('paste-manual').evaluate(e=>document.activeElement===e), 'Escape closes fallback and restores trigger focus');
  await writeClip(known[0]);
  await L('paste-manual').click();
  await manualEvidence('immediately-before-native-paste');
  if (mode==='headed') {
    try { nativeKey('ctrl+v'); }
    catch (err) { console.log('Physical-key helper unavailable in fixture: '+safeError(err)); await L('manual-entry').press('Control+v'); }
  } else await L('manual-entry').press('Control+v');
  await manualEvidence('immediately-after-native-paste');
  await assertAccepted();
  await manualEvidence('after-key-accepted-and-focus-moved');
  await L('issue-button').click();
  await manualEvidence('immediately-after-clicking-issue');
  await L('result').waitFor({state:'visible'});
  await delay(300);
  await manualEvidence('after-issue-result');
  await delay(400);
  const afterManual=await manualEvidence('after-native-ui-settled');
  confirm(await L('manual-entry').inputValue()==='' && await L('manual').isHidden(),'real Ctrl+V is consumed before any textarea value or password form');
  if (mode==='headed') {
    const popupTypes=manualSeen.map(s=>s.native.type).filter(t=>t!=='none');
    const popupClear=popupTypes.length===0;
    const vaultStable=(nativeVault || vaultProvisionedForReplace) && beforeManual?.vaultRows===1 &&
      afterManual?.vaultRows===1 && !manualSeen.some(s=>s.vaultRows>1);
    console.log('QA manual decision '+JSON.stringify({popupClear,popupTypes,vaultStable,before:beforeManual?.vaultRows,after:afterManual?.vaultRows}));
    if (popupClear) confirm(true,'no native Save, Update, clipboard permission or ambiguous prompt around manual CT2');
    if (vaultStable) confirm(true,'a single existing dummy vault entry persists after manual CT2');
    if (!popupClear || !vaultStable) throw new Error('manual native prompt or vault check failed independently; see safe marker lines');
  }
  await clear();
  step('explicit no-clipboard fallback');
  await p.evaluate(()=>{ window.restoreQaClipboard=()=>delete navigator.clipboard.readText;
    navigator.clipboard.readText=()=>Promise.reject(new DOMException('test fixture','NotAllowedError'));
  });
  await L('paste-key').click();
  await L('manual').waitFor({state:'visible'});
  confirm(await L('manual-entry').evaluate(e=>document.activeElement===e) && (await L('error').textContent()).includes('Вставь ключ вручную'), 'clipboard denial opens the keyboard fallback with explanatory status');
  await p.evaluate(()=>window.restoreQaClipboard());
  await L('manual-entry').press('Escape');
  step('wrong selected feed');
  await L('feed').selectOption({label:'Fixture B'});
  await writeClip(known[0]);
  await L('paste-key').click();
  await assertAccepted();
  await L('issue-button').click();
  await p.waitForFunction(()=>document.querySelector('#bt-error')?.textContent.includes('Ключ не от этой ленты'));
  confirm(await assertNotAccepted() && await L('result').isHidden(),'key of the other feed admitted nothing, clears the stale local key');
  step('delayed paste targeting another feed');
  await p.evaluate(k=>{
    navigator.clipboard.readText=()=>new Promise(resolve=>{window.resolveQaClipboard=()=>resolve(k);});
  },known[1]);
  await L('paste-key').click();
  await p.waitForFunction(()=>typeof window.resolveQaClipboard==='function');
  await L('feed').selectOption({label:'Fixture A'});
  await p.evaluate(()=>{ window.resolveQaClipboard(); delete window.resolveQaClipboard; delete navigator.clipboard.readText; });
  await delay(200);
  confirm(await assertNotAccepted(),'delayed Chrome clipboard result ignored when selected feed changed');
  step('hiding: start a second deferred read');
  if (mode==='headed') {
    await p.evaluate(k=>{ navigator.clipboard.readText=()=>new Promise(resolve=>{window.resolveQaClipboard=()=>resolve(k);}); },known[0]);
    await L('paste-key').click();
    await p.waitForFunction(()=>typeof window.resolveQaClipboard==='function');
    step('hiding: switch tabs via native keyboard and detect real document state');
    let observedHidden=false;
    try { nativeKey('ctrl+Tab'); } catch (err) { console.log('Native tab switch limited: '+safeError(err)); }
    for (let i=0;i<8 && !observedHidden;i++) {
      observedHidden=await p.evaluate(()=>document.hidden);
      if (!observedHidden) await delay(100);
    }
    if (observedHidden) {
      await p.evaluate(()=>{ window.resolveQaClipboard?.(); delete window.resolveQaClipboard; delete navigator.clipboard.readText; });
      await p.bringToFront();
      confirm(await assertNotAccepted(),'real backgrounding invalidates a pending clipboard read and clears DOM');
    } else {
      await p.bringToFront();
      console.log('LIMIT: the Xvfb browser controller kept the page visible; verify the visibility handler with a synthetic event instead.');
      await p.evaluate(()=>{
        Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});
        document.dispatchEvent(new Event('visibilitychange'));
        window.resolveQaClipboard?.();
        delete window.resolveQaClipboard;
        delete navigator.clipboard.readText;
        delete document.hidden;
        document.dispatchEvent(new Event('visibilitychange'));
      });
      await delay(100);
      confirm(await assertNotAccepted(),'synthetic visibilitychange invalidates a pending clipboard read and clears DOM');
    }
  }
  step('no secret persistence and honest protocol');
  const expected = JSON.parse(f.readFileSync(dir+'/counts.json'));
  confirm(issues.length===3 && issues.every(x=>x && Object.keys(x).sort().join()==='id,invite,space' &&
    /^[a-f0-9]{64}$/u.test(x.space) && /^[a-f0-9]{64}$/u.test(x.invite)) &&
    issues[0].space===issues[1].space && issues[2].space===issues[0].space && issues[2].id!==issues[0].id &&
    expected.good===2 && expected.wrong===1 && expected.rejected_raw===0 && ct2Leaks===0,
    'actual Flask routes received only expected fingerprints: two successful grants and one denied cross-feed grant');
  confirm(await p.evaluate(()=>localStorage.length===0 && sessionStorage.length===0), 'page did not persist keys in web storage');
  const afterLog = await internals.locator('body').innerText();
  confirm([...seen].every(k=>!afterLog.includes(k)) && !internalLogBase.includes(known[0]), 'Chrome diagnostics do not contain the raw fixture key or code');
  if (mode==='headed') {
    await writeClip('');
    await internals.close();
    await manager?.close();
    if (nativeVault || vaultProvisionedForReplace) confirm((await loginRows())===1, 'one separately created dummy credential remains in the Chrome vault');
  }
  // Signatures searched only in our disposable profile and fixture service logs, not the test source.
  confirm(scanForCt2(dir+'/profile',[...seen])===0 && [...seen].every(k=>!f.readFileSync(dir+'/server.log').includes(k)),
    'no full raw CT2 values in disposable Chrome profile files or service logs');
  console.log('PASS '+count+' checks in '+mode+' mode');
  process.exit(mode==='headed' && !(nativeVault || vaultProvisionedForReplace) ? 1 : 0);
})().catch(error => { console.error('FAILED: '+current+' ('+error.name+(error.name==='CheckFailure'?': '+error.message:'')+')'); process.exit(1); });

