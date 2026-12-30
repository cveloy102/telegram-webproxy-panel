'use strict';
PanelView.define('buferturn',function({document,fetch,setTimeout,onWindow,onDispose,navigationGuard,hold}){
  const b = id => document.getElementById('bt-' + id);
  if (!b('issue')) return;

  const digest = /^[a-f0-9]{64}$/u;
  const secretLike = /(?:ct1|ct2|dt2)\./iu;
  const invalidSavedCode = 'Вставь полный действительный код ct2. этой ленты.';
  const pastePrompt = 'Скопируй резервный код или старое использованное приглашение выбранной ленты.';
  const codePattern = /^ct2\.([A-Za-z0-9_-]{43})\.([A-Za-z0-9_-]{43})$/u;
  const readyCrypto = location.protocol === 'https:' && self === top && isSecureContext && Boolean(globalThis.crypto?.subtle);
  const encoder = new TextEncoder();
  const csrf = document.querySelector('meta[name="csrf"]').content;
  let feeds = [], ready = false, busy = false, generation = 0;
  let draft = null, local = null, pending = null, result = null, expiryTimer, draftTimer;
  let keyTurn = 0, manualOpen = false;
  const nodes = Object.fromEntries([
    'status', 'error', 'refresh', 'address', 'issue', 'feed', 'issue-mode', 'local-key',
    'key-actions', 'paste-key', 'paste-manual', 'manual', 'manual-entry', 'cancel-paste', 'drop-key',
    'issue-here', 'issue-offline', 'issue-space', 'issue-invite', 'issue-button', 'retry',
    'result', 'expiry', 'result-hint', 'reveal', 'code', 'clear-result', 'create', 'name',
    'create-mode', 'create-offline', 'create-space', 'recovery', 'recovery-code', 'recovery-reveal',
    'recovery-saved', 'discard', 'create-button', 'forget'
  ].map(id => [id, b(id)]));

  navigationGuard(()=>draft||local||pending||result||manualOpen||['name','create-space','issue-space','issue-invite'].some(id=>nodes[id].value.trim()) ? 'В BuferTURN есть несохранённые данные или код в памяти. Покинуть раздел и очистить их?' : '');
  onDispose(()=>{clearSecrets();clearTimeout(draftTimer);clearTimeout(expiryTimer);for(const field of ['name','create-space','issue-space','issue-invite','manual-entry'])nodes[field].value='';});
  class Retryable extends Error {}
  class ApiError extends Error {
    constructor(message, code) { super(message); this.code = code; }
  }
  const hint = text => { nodes.status.textContent = text; };
  const error = text => { nodes.error.textContent = text; };
  const notTrusted = 'Генерация возможна только на доверенной HTTPS-странице. Используй локальный генератор и отпечатки.';
  const noResponse = 'Служба не ответила. Обнови список или повтори запрос.';
  const encoded = bytes => btoa(String.fromCharCode(...bytes)).replaceAll('+', '-').replaceAll('/', '_').replace(/=+$/u, '');
  const hex = bytes => Array.from(bytes, n => n.toString(16).padStart(2, '0')).join('');

  function decodePart(part) {
    const input = Uint8Array.from(atob(part.replaceAll('-', '+').replaceAll('_', '/') + '='), c => c.charCodeAt(0));
    if (input.length !== 32 || encoded(input) !== part) {
      input.fill(0);
      throw new Error(invalidSavedCode);
    }
    return input;
  }

  function seedFrom(code) {
    const match = typeof code === 'string' && code.length <= 4096 && codePattern.exec(code.trim());
    if (!match || match[1] === match[2]) throw new Error(invalidSavedCode);
    const proof = decodePart(match[2]);
    proof.fill(0);
    return decodePart(match[1]);
  }

  async function sha(input) {
    return new Uint8Array(await crypto.subtle.digest('SHA-256', input));
  }

  async function derive(label, source) {
    const prefix = encoder.encode(label), input = new Uint8Array(prefix.length + source.length);
    input.set(prefix);
    input.set(source, prefix.length);
    try { return await sha(input); }
    finally { input.fill(0); }
  }

  async function fingerprints(seed, makeInvite) {
    const space = hex(await derive('clipturn/space/v2:', seed));
    if (!makeInvite) return {space};
    const tmp = crypto.getRandomValues(new Uint8Array(32));
    let token;
    try {
      if (encoded(seed) === encoded(tmp)) throw new Error('Не удалось создать независимый код. Попробуй ещё раз.');
      token = await derive('clipturn/pair/v2:', tmp);
      const invite = hex(await sha(encoder.encode(encoded(token))));
      return {space, invite, code:'ct2.' + encoded(seed) + '.' + encoded(tmp)};
    } finally { tmp.fill(0); token?.fill(0); }
  }

  async function api(endpoint, payload) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 9500);
    try {
      const response = await fetch('/control/api/buferturn/' + endpoint, {
        credentials:'same-origin', cache:'no-store', redirect:'error', signal:controller.signal,
        ...(payload ? {method:'POST', headers:{'Content-Type':'application/json', 'X-CSRF-Token':csrf}, body:JSON.stringify(payload)} : {})
      });
      const type = response.headers.get('Content-Type') || '';
      const body = type.includes('application/json') ? await response.json() : {};
      if (!response.ok) {
        if (response.status === 401 || response.status === 403) throw new Error('Войди в панель заново.');
        if (response.status === 503) throw new Retryable(body.message || noResponse);
        throw new ApiError(body.message || body.error || 'Запрос не выполнен (HTTP ' + response.status + ').', body.error);
      }
      return body;
    } catch (reason) {
      if (reason.name === 'AbortError' || reason instanceof TypeError || reason instanceof SyntaxError) {
        throw new Retryable(noResponse);
      }
      throw reason;
    } finally { clearTimeout(timer); }
  }

  function render() {
    const issueOffline = nodes['issue-mode'].value === 'offline';
    const createOffline = nodes['create-mode'].value === 'offline';
    const currentKey = haveLocalKey();
    const haveFeed = feeds.length > 0;
    for (const id of ['name','create-mode','create-space']) nodes[id].disabled = !ready || busy || (Boolean(draft) && id !== 'name');
    for (const id of ['feed','issue-mode','issue-space','issue-invite']) nodes[id].disabled = !ready || busy || !haveFeed;
    const canPaste = Boolean(keyTarget());
    nodes['key-actions'].hidden = currentKey;
    nodes['paste-key'].disabled = !canPaste;
    nodes['paste-manual'].disabled = !canPaste;
    nodes['paste-manual'].setAttribute('aria-expanded', String(manualOpen && canPaste));
    nodes.manual.hidden = !manualOpen || !canPaste;
    nodes['drop-key'].hidden = !currentKey;
    nodes['drop-key'].disabled = busy;
    nodes['issue-here'].hidden = issueOffline;
    nodes['issue-offline'].hidden = !issueOffline;
    nodes['create-offline'].hidden = !createOffline;
    nodes['recovery'].hidden = !draft;
    const showDraft = draft?.shown && !document.hidden;
    nodes['recovery-code'].textContent = showDraft ? draft.code : '';
    nodes['recovery-code'].hidden = !showDraft;
    nodes['recovery-reveal'].textContent = showDraft ? 'Скрыть код восстановления' : 'Показать код восстановления';
    nodes['recovery-reveal'].setAttribute('aria-expanded', String(Boolean(showDraft)));
    nodes['recovery-saved'].disabled = busy;
    nodes.discard.disabled = busy;
    const keyStatus = currentKey ?
      'Ключ принят. Соответствие выбранной ленте проверится при выдаче.' :
      readyCrypto ? pastePrompt : notTrusted;
    if (nodes['local-key'].textContent !== keyStatus) nodes['local-key'].textContent = keyStatus;
    nodes['issue-button'].disabled = !ready || busy || !haveFeed || (!issueOffline && (!readyCrypto || !currentKey)) || Boolean(pending);
    nodes['create-button'].disabled = !ready || busy || (!createOffline && !readyCrypto) || Boolean(draft && !nodes['recovery-saved'].checked);
    nodes['create-button'].textContent = createOffline || draft ? 'Создать ленту' : 'Подготовить ключ';
    nodes.refresh.disabled = busy;
    nodes.retry.hidden = !pending;
    nodes.retry.disabled = busy || !ready || !pending || pending.id !== nodes.feed.value ||
      (pending.code ? !currentKey || issueOffline : !issueOffline);
  }

  function hideCode() {
    nodes.code.hidden = true;
    nodes.code.textContent = '';
    nodes.reveal.textContent = 'Показать код';
    nodes.reveal.setAttribute('aria-expanded', 'false');
  }

  function clearResult() {
    clearTimeout(expiryTimer);
    hideCode();
    nodes.result.hidden = true;
    nodes.expiry.textContent = '';
    nodes['result-hint'].textContent = '';
    result = null;
  }

  function discardDraft() {
    clearTimeout(draftTimer);
    draft?.seed.fill(0);
    draft = null;
    nodes['recovery-saved'].checked = false;
    nodes['recovery-code'].textContent = '';
  }

  function haveLocalKey() {
    return Boolean(local && local.id === nodes.feed.value);
  }

  function keyTarget() {
    return readyCrypto && ready && !busy && !pending && !document.hidden &&
      nodes['issue-mode'].value === 'here' && !haveLocalKey() ? nodes.feed.value : '';
  }

  function cancelKeyInput() {
    keyTurn++;
    manualOpen = false;
    nodes['manual-entry'].value = '';
  }

  function clearLocalKey() {
    cancelKeyInput();
    local?.seed.fill(0);
    local = null;
  }

  function acceptPastedKey(raw, id, turn) {
    if (turn !== keyTurn || keyTarget() !== id) return;
    error('');
    let seed;
    try { seed = seedFrom(raw); }
    catch { error(invalidSavedCode); return; }
    clearLocalKey();
    local = {id, seed};
    render();
    nodes['issue-button'].focus();
  }

  function openManualPaste() {
    if (!keyTarget()) return;
    cancelKeyInput();
    manualOpen = true;
    render();
    nodes['manual-entry'].focus();
  }

  function clearSecrets(keepDraft = false) {
    generation++;
    clearLocalKey();
    if (keepDraft && draft) {
      draft.shown = false;
      draft.hiddenAt = Date.now();
      clearTimeout(draftTimer);
      draftTimer = setTimeout(() => { discardDraft(); render(); }, 120000);
    } else discardDraft();
    pending = null;
    for (const id of ['name','create-space','issue-space','issue-invite']) {
      if (secretLike.test(nodes[id].value)) nodes[id].value = '';
    }
    clearResult();
    render();
  }

  function roster(next, prefer = nodes.feed.value) {
    feeds = next;
    if (feeds.length) nodes.feed.replaceChildren(...feeds.map(feed => new Option(feed.name, feed.id)));
    else nodes.feed.replaceChildren(new Option('Сначала создай ленту', ''));
    if (feeds.some(feed => feed.id === prefer)) nodes.feed.value = prefer;
    if (local && local.id !== nodes.feed.value) clearLocalKey();
    if (pending && pending.id !== nodes.feed.value) { pending=null; clearResult(); }
  }

  async function refresh() {
    if (busy) return;
    cancelKeyInput();
    busy = true;
    error('');
    render();
    try {
      const data = await api('state');
      if (!Array.isArray(data.feeds) || typeof data.address !== 'string') throw new Error(noResponse);
      nodes.address.textContent = data.address;
      roster(data.feeds);
      ready = true;
      hint(readyCrypto ? 'Служба работает.' : notTrusted);
    } catch (reason) {
      ready = false;
      hint('Связь со службой недоступна.');
      error(reason.message);
    } finally { busy = false; render(); }
  }

  function asDigest(value) {
    const text = value.trim();
    if (!digest.test(text)) throw new Error('Нужен отпечаток: ровно 64 строчные шестнадцатеричные цифры, не код ct2.');
    return text;
  }

  nodes.create.addEventListener('submit', async event => {
    event.preventDefault();
    if (!ready || busy) return;
    const rawName = nodes.name.value;
    const name = rawName.trim().normalize('NFC');
    if (!name || [...name].length > 64 || secretLike.test(name) || /\p{C}/u.test(rawName)) {
      error('Проверь название ленты. Не вставляй туда секретный код.');
      return;
    }
    cancelKeyInput();
    busy = true;
    error('');
    clearResult();
    const turn = generation;
    render();
    let seed;
    const release=hold();
    try {
      const offline = nodes['create-mode'].value === 'offline';
      if (!offline && !readyCrypto) throw new Error(notTrusted);
      if (!offline && !draft) {
        seed = crypto.getRandomValues(new Uint8Array(32));
        const values = await fingerprints(seed, true);
        if (turn !== generation) return;
        draft = {seed, space:values.space, code:values.code, shown:true, hiddenAt:null};
        seed = null;
        hint('Сохрани код восстановления, затем создай ленту.');
        render();
        nodes['recovery-code'].focus();
        return;
      }
      if (!offline && !nodes['recovery-saved'].checked) return;
      const space = offline ? asDigest(nodes['create-space'].value) : draft.space;
      const submitted = draft;
      const feed = await api('feeds', {name,space});
      roster([...feeds.filter(row => row.id !== feed.id),feed], feed.id);
      if (turn === generation) {
        clearLocalKey();
        local = offline ? null : {id:feed.id, seed:submitted.seed.slice()};
      }
      if (draft === submitted) discardDraft();
      nodes.name.value = '';
      nodes['create-space'].value = '';
      nodes['issue-mode'].value = offline ? 'offline' : 'here';
      pending = null;
      hint('Лента создана. Теперь можно выдать приглашение.');
    } catch (reason) { error(reason.message); }
    finally { seed?.fill(0); busy = false; release(); render(); }
  });

  function showResult(issued, expiresAt) {
    result = {code:issued, expiresAt};
    nodes.result.hidden = false;
    nodes.reveal.hidden = !issued;
    nodes.expiry.textContent = 'Действует до ' + new Intl.DateTimeFormat('ru', {
      dateStyle:'medium', timeStyle:'short'
    }).format(new Date(expiresAt)) + ' по времени этого устройства.';
    nodes['result-hint'].textContent = issued ?
      'Покажи код только человеку, чьё устройство подключаешь. Сохрани использованный код для следующей выдачи.' :
      'Приглашение разрешено. На новом устройстве используй исходный код из локального генератора.';
    const node = issued ? nodes.reveal : nodes['clear-result'];
    node.focus();
    expiryTimer = setTimeout(clearResult, Math.max(0, Math.min(24 * 60 * 60 * 1000, expiresAt - Date.now())));
  }

  async function submitInvite(entry, turn) {
    try {
      // Deliberately reconstruct the wire body. Never serialize the entry, which includes the local code.
      const reply = await api('invitations', {id:entry.id, space:entry.space, invite:entry.invite});
      if (turn !== generation) return;
      if (!Number.isSafeInteger(reply.expiresAt)) throw new Retryable(noResponse);
      pending = null;
      showResult(entry.code, reply.expiresAt);
      hint('Приглашение выдано.');
    } catch (reason) {
      if (turn !== generation) return;
      if (reason instanceof Retryable) pending = entry;
      else pending = null;
      if (entry.code && reason.code === 'conflict') clearLocalKey();
      error(reason.message);
    }
  }

  nodes.issue.addEventListener('submit', async event => {
    event.preventDefault();
    if (!ready || busy || !nodes.feed.value || pending) return;
    const id = nodes.feed.value, turn = generation;
    busy = true;
    error('');
    clearResult();
    render();
    let seed;
    const release=hold();
    try {
      let entry;
      if (nodes['issue-mode'].value === 'offline') {
        entry = {id, space:asDigest(nodes['issue-space'].value), invite:asDigest(nodes['issue-invite'].value)};
      } else {
        if (!readyCrypto) throw new Error(notTrusted);
        if (!haveLocalKey()) throw new Error('Сначала вставь ключ выбранной ленты.');
        seed = local.seed.slice();
        entry = {id, ...await fingerprints(seed, true)};
      }
      if (turn === generation) await submitInvite(entry, turn);
    } catch (reason) { if (turn === generation) error(reason.message); }
    finally { seed?.fill(0); busy = false; release(); render(); }
  });

  nodes.retry.addEventListener('click', async () => {
    if (!ready || busy || !pending) return;
    if (pending.id !== nodes.feed.value ||
        (pending.code ? (!haveLocalKey() || nodes['issue-mode'].value !== 'here') : nodes['issue-mode'].value !== 'offline')) {
      pending = null;
      error('Лента или доступ изменились. Проверьте ключ и повторите выдачу.');
      render();
      return;
    }
    const entry = pending, turn = generation, release=hold();
    busy = true;
    error('');
    render();
    try { await submitInvite(entry, turn); }
    finally { busy = false; release(); render(); }
  });

  nodes['paste-key'].addEventListener('click', async event => {
    const id = keyTarget();
    if (!event.isTrusted || !id) return;
    cancelKeyInput();
    error('');
    render();
    const turn = keyTurn;
    let raw;
    try { raw = await navigator.clipboard.readText(); }
    catch {
      if (turn !== keyTurn || keyTarget() !== id) return;
      error('Браузер не дал прочитать буфер. Вставь ключ вручную.');
      openManualPaste();
      return;
    }
    acceptPastedKey(raw, id, turn);
  });

  nodes['paste-manual'].addEventListener('click', () => { error(''); openManualPaste(); });
  const closeManual = () => { cancelKeyInput(); render(); nodes['paste-manual'].focus(); };
  nodes['cancel-paste'].addEventListener('click', closeManual);
  nodes.manual.addEventListener('keydown', event => {
    if (event.key === 'Escape') { event.preventDefault(); closeManual(); }
  });
  const manualEntry = nodes['manual-entry'];
  // Paste sink only: consume plain text before it can enter any form or DOM value.
  // Clear unexpected composition/autofill input too. It is never a credential field.
  manualEntry.addEventListener('beforeinput', event => event.preventDefault());
  manualEntry.addEventListener('drop', event => event.preventDefault());
  manualEntry.addEventListener('input', () => { manualEntry.value = ''; });
  manualEntry.addEventListener('paste', event => {
    event.preventDefault();
    manualEntry.value = '';
    const id = keyTarget();
    if (!event.isTrusted || !id || !manualOpen) return;
    acceptPastedKey(event.clipboardData?.getData('text/plain'), id, ++keyTurn);
  });
  const resetIssue = () => {
    clearLocalKey();
    pending = null;
    clearResult();
    error('');
    render();
  };
  nodes['drop-key'].addEventListener('click', () => { resetIssue(); nodes['paste-key'].focus(); });
  nodes.feed.addEventListener('change', resetIssue);
  nodes['issue-mode'].addEventListener('change', resetIssue);
  nodes['create-mode'].addEventListener('change', () => { discardDraft(); render(); });
  nodes['recovery-saved'].addEventListener('change', render);
  nodes['recovery-reveal'].addEventListener('click', () => {
    if (!draft) return;
    draft.shown = !draft.shown;
    render();
    if (draft.shown) nodes['recovery-code'].focus();
  });
  nodes.discard.addEventListener('click', () => { discardDraft(); render(); nodes['create-button'].focus(); });
  nodes.reveal.addEventListener('click', () => {
    if (!result?.code || !nodes.code.hidden) return hideCode();
    if (result.expiresAt <= Date.now()) return clearResult();
    nodes.code.textContent = result.code;
    nodes.code.hidden = false;
    nodes.reveal.textContent = 'Скрыть код';
    nodes.reveal.setAttribute('aria-expanded', 'true');
    nodes.code.focus();
  });
  nodes['clear-result'].addEventListener('click', () => { clearResult(); nodes['issue-button'].focus(); });
  nodes.forget.addEventListener('click', () => { clearSecrets(); hint('Коды убраны из вкладки. Выданные приглашения не отозваны.'); });
  nodes.refresh.addEventListener('click', refresh);
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) return clearSecrets(true);
    if (draft?.hiddenAt !== null && draft?.hiddenAt !== undefined) {
      if (Date.now() - draft.hiddenAt >= 120000) discardDraft();
      else {
        clearTimeout(draftTimer);
        draft.hiddenAt = null;
      }
    }
    render();
  });
  onWindow('pagehide', () => clearSecrets());
  onWindow('pageshow', event => { if (event.persisted) { clearSecrets(); refresh(); } });
  refresh();
});
