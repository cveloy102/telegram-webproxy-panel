'use strict';
PanelView.define('updates',function({document,fetch,setTimeout,hold}){

  const el = name => document.getElementById('up-' + name);
  const page = el('page');
  const stages = ['Ожидание запуска', 'Скачивание и проверка подписи', 'Проверка сервера',
    'Установка пакетов', 'Сборка и тестирование прокси', 'Создание копии для отката',
    'Установка файлов', 'Перезапуск и проверка служб', 'Проверка HTTPS',
    'Восстановление предыдущей версии', 'Проверка отката'];
  const results = {
    success: 'Обновление установлено. Проверки пройдены.',
    failed: 'Установка не завершена. Проверь журнал службы relay-updater.',
    space: 'Для сборки нужно минимум 2 ГБ свободного места.',
    verification: 'Проверка релиза не пройдена. Установка отменена.',
    rollback: 'Обновление не удалось. Предыдущая версия восстановлена.',
    rollback_failed: 'Не удалось завершить откат. Проверь сервер через SSH.',
    interrupted: 'Обновление прервано. Проверь состояние служб через SSH.',
    https: 'Версия установлена, но проверка HTTPS не пройдена. Проверь домен и порты 80 и 443.'
  };
  const date = seconds => new Date(seconds * 1000).toLocaleString('ru-RU');
  let timer, busy = false, target, checking = 0, lastCheck, disconnected = 0;
  const schedule = delay => {clearTimeout(timer); timer = setTimeout(() => load(), delay);};
  function notice(data) {
    const link = el('link'), box = el('notice');
    link.toggleAttribute('data-new', data.available);
    if (page || !data.available) return;
    try {if (localStorage.getItem('relay-dismiss') === data.tag) return;} catch {}
    box.querySelector('a').textContent = 'Доступна версия ' + data.tag + ' · Что нового →';
    box.hidden = false;
    box.querySelector('button').onclick = () => {
      box.hidden = true;
      try {localStorage.setItem('relay-dismiss', data.tag);} catch {}
    };
  }
  function show(data) {
    notice(data);
    if (!page) return;
    const job = data.job, running = ['queued', 'running'].includes(job.status);
    if (lastCheck !== data.checked) checking = 0;
    lastCheck = data.checked;
    const wait = checking > Date.now() || data.checking * 1000 + 60000 > Date.now();
    el('check').disabled = !!(running || wait);
    el('check').textContent = wait ? 'Проверяю…' : 'Проверить обновления';
    el('version').textContent = data.current;
    el('time').textContent = data.checked ? 'Последняя попытка проверки · ' + date(data.checked) : '';
    el('state').textContent = running ? 'Обновление до ' + job.target :
      data.available ? 'Доступна версия ' + data.tag :
      data.error || !data.tag ? 'Нет свежих данных о релизах' : 'Новых версий нет';
    el('open').hidden = !!(running || !data.available || !data.key || !data.packaged || data.error || wait);
    el('open').textContent = 'Обновить до ' + data.tag;
    el('open').onclick = () => {
      target = data.tag;
      el('title').textContent = data.current + ' → ' + target;
      el('invalid').textContent = '';
      el('dialog').showModal();
    };
    el('error').textContent = data.error || (data.available && !data.key ? 'Ключ проверки релизов не установлен.' :
      data.available && !data.packaged ? 'Для этого релиза пока нет подписанного пакета.' : '');
    el('job').hidden = !job.status;
    el('stage').textContent = running ? stages[job.step] + '…' : results[job.status] || '';
    const bar = el('job').querySelector('progress');
    bar.hidden = !running;
    bar.value = Math.min(job.step || 0, 8);
    el('hint').textContent = running ? 'Страницу можно закрыть. При перезапуске связь временно прервётся.' : '';
    el('release').hidden = !data.available;
    if (data.available) {
      el('release').querySelector('h3').textContent = 'Что нового в ' + data.tag;
      el('notes').textContent = data.notes;
      el('release').querySelector('a').href =
        'https://github.com/cveloy102/telegram-webproxy-panel/releases/tag/' + data.tag;
    }
    if (data.history.length) el('history').replaceChildren(...data.history.map(item => {
      const row = document.createElement('div');
      row.textContent = date(item.finished) + ' · ' + item.previous + ' → ' + item.target + ' · ' + results[item.status];
      return row;
    }));
    if (running || wait || !data.checked) schedule(running ? 2000 : 3000);
  }
  async function load(body) {
    if (busy) return;
    const release=body?hold():()=>{};
    busy = true;
    clearTimeout(timer);
    try {
      const opts = typeof AbortSignal.timeout === 'function' ? {signal: AbortSignal.timeout(12000)} : {};
      if (body) Object.assign(opts, {method: 'POST', body: JSON.stringify(body),
        headers: {'Content-Type':'application/json','X-CSRF-Token':document.querySelector('meta[name=csrf]').content}});
      const response = await fetch('/control/api/updates', opts);
      if (response.status === 401) throw Error('Сессия истекла');
      if (response.status >= 500) throw new Error();
      const data = await response.json();
      disconnected = 0;
      if (!response.ok) {
        checking = 0;
        el(el('dialog').open ? 'invalid' : 'error').textContent = data.error;
        el('check').disabled = false;
        el('check').textContent = 'Проверить обновления';
        return;
      }
      if (body?.op === 'start') el('dialog').close();
      show(data);
    } catch {
      if (!page) return;
      if (el('dialog').open) el('dialog').close();
      disconnected ||= Date.now();
      el('state').textContent = 'Связь прервана. Ожидаю подключения…';
      if (!el('job').hidden) {
        el('stage').textContent = 'При перезапуске служб страница подключится автоматически.';
        el('job').querySelector('progress').removeAttribute('value');
      }
      el('open').hidden = true;
      if (Date.now() - disconnected > 300000)
        el('error').textContent = 'Сервер долго не отвечает. Проверь relay-panel status через SSH.';
      schedule(3000);
    } finally {busy = false;release();}
  }
  if (page) {
    el('check').onclick = () => {
      if (busy) return;
      checking = Date.now() + 60000;
      el('check').disabled = true;
      load({op:'check'});
    };
    el('cancel').onclick = () => el('dialog').close();
    el('dialog').onclose = () => el('form').reset();
    el('form').onsubmit = async event => {
      event.preventDefault();
      if (busy) return;
      const form = event.target;
      const body = {op:'start', tag:target, ...Object.fromEntries(new FormData(form))};
      form.reset();
      event.submitter.disabled = true;
      await load(body);
      event.submitter.disabled = false;
    };
  }
  load();
});
