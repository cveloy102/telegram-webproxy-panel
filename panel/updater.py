"""Signed stable updates. Only root services can change the queue or release cache."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request

ROOT = Path('/var/lib/relay-updates')
STATE = Path('/etc/relay-panel/install.json')
KEY = Path(__file__).resolve().with_name('release.pub')
REPO = 'cveloy102/telegram-webproxy-panel'
TAG = re.compile(r'v(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})', re.ASCII)
ACTIVE = ('queued', 'running')
SERVICE = 'relay-updater.service'


def version(tag):
    match = TAG.fullmatch(tag)
    if not match:
        raise ValueError('Некорректная версия.')
    return tuple(map(int, match.groups()))


def read(name):
    try:
        return json.loads((ROOT / name).read_bytes())
    except FileNotFoundError:
        return {}


def save(name, value):
    out = tempfile.NamedTemporaryFile(dir=ROOT, delete=False)
    path = Path(out.name)
    try:
        with out:
            out.write(json.dumps(value).encode())
            out.flush()
            os.fsync(out.fileno())
        path.replace(ROOT / name)
    finally:
        path.unlink(missing_ok=True)


@contextlib.contextmanager
def locked():
    import fcntl
    ROOT.mkdir(mode=0o700, exist_ok=True)
    with (ROOT / 'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def download(url, limit):
    request = urllib.request.Request(url, headers={'User-Agent': 'RelayPanelUpdater'})
    with urllib.request.urlopen(request, timeout=25) as response:
        if not response.url.startswith('https://'):
            raise ValueError('Требуется HTTPS.')
        data = response.read(limit + 1)
        if len(data) > limit:
            raise ValueError('Превышен размер файла.')
        return data


def latest(releases):
    # This repository also publishes desktop-v* releases.
    items = [r for r in releases if not r['draft'] and not r['prerelease']
             and TAG.fullmatch(r['tag_name'])]
    release = max(items, key=lambda r: version(r['tag_name']))
    assets = {a['name'] for a in release['assets'] if a['state'] == 'uploaded'}
    return dict(tag=release['tag_name'], notes=(release.get('body') or '')[:6000],
                packaged={'relay.tar.gz', 'relay.json', 'relay.sig'} <= assets)


def refresh():
    with locked():
        cache = read('cache')
        if time.time() - max(cache.get('checked', 0), cache.get('checking', 0)) < 60:
            return
        save('cache', dict(cache, checking=int(time.time())))
    try:
        cache = latest(json.loads(download(
            f'https://api.github.com/repos/{REPO}/releases?per_page=100', 8 << 20)))
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        cache['error'] = 'Не удалось проверить релизы. Повтори позже.'
    with locked():
        save('cache', dict(cache, checked=int(time.time()), checking=0))


def installed():
    return json.loads(STATE.read_bytes())


def status():
    state = installed()
    cache = read('cache')
    tag = cache.get('tag', '')
    current = 'v' + state['version']
    available = bool(tag and version(tag) > version(current))
    job = read('job')
    if job.get('status') in ACTIVE and time.time() - job['started'] > 30:
        # A reboot or a killed worker must not leave the UI spinning forever.
        if subprocess.run(['systemctl', 'is-active', '--quiet', SERVICE], timeout=5).returncode:
            job = dict(job, status='interrupted')
    return dict(current=current, available=available, key=KEY.is_file(),
                job=job, history=read('history').get('items', []), **cache)


def control(action, tag=None):
    if action == 'updates.status':
        return status()
    if action == 'updates.check':
        unit = 'relay-update-check.service'
    elif action == 'updates.start':
        unit = SERVICE
    else:
        raise ValueError('Неизвестная операция.')
    with locked():
        data = status()
        if data['job'].get('status') in ACTIVE:
            raise ValueError('Обновление уже выполняется.')
        if unit == SERVICE:
            if not (data['available'] and tag == data['tag'] and data['key']
                    and data['packaged'] and not data.get('error')):
                raise ValueError('Версия недоступна. Проверь обновления ещё раз.')
            save('job', dict(status='queued', started=int(time.time()), target=tag,
                             previous=data['current'], step=0))
        else:
            if time.time() - data.get('checked', 0) < 60:
                raise ValueError('Повторная проверка доступна через минуту.')
        try:
            subprocess.run(['systemctl', 'start', '--no-block', unit], check=True, timeout=10)
        except (OSError, subprocess.SubprocessError) as error:
            if unit == SERVICE:
                finish('failed')
            raise ValueError('Не удалось запустить службу обновления.') from error
    return status()


def progress(step):
    # A full filesystem must never prevent restoration of the snapshot.
    with contextlib.suppress(OSError):
        save('job', dict(read('job'), status='running', step=step))


def finish(result):
    item = dict(read('job'), status=result, finished=int(time.time()))
    save('job', item)
    save('history', {'items': [item] + read('history').get('items', [])[:9]})


def verified_archive(tag, folder):
    version(tag)
    url = f'https://github.com/{REPO}/releases/download/{tag}/relay.'
    manifest = folder / 'relay.json'
    signature = folder / 'relay.sig'
    manifest.write_bytes(download(url+'json', 2048))
    signature.write_bytes(download(url+'sig', 256))
    subprocess.run(['openssl', 'pkeyutl', '-verify', '-pubin', '-inkey', str(KEY),
                    '-rawin', '-in', str(manifest), '-sigfile', str(signature)], check=True)
    meta = json.loads(manifest.read_bytes())
    if meta['tag'] != tag or meta['repository'] != REPO or not re.fullmatch('[a-f0-9]{40}', meta['revision']):
        raise ValueError('Не совпадает версия релиза.')
    data = download(url+'tar.gz', 64 << 20)
    if hashlib.sha256(data).hexdigest() != meta['sha256']:
        raise ValueError('Не совпадает контрольная сумма.')
    archive = folder / 'relay.tar.gz'
    archive.write_bytes(data)
    return archive, meta['revision']


def unpack(tag, folder):
    archive, revision = verified_archive(tag, folder)
    source = folder / 'source'
    with tarfile.open(archive, 'r:gz') as tar:
        for member in tar:
            if not (member.isfile() or member.isdir()):
                raise ValueError('Недопустимый файл в архиве.')
        tar.extractall(source, filter='data')
    if (source/'panel/release.pub').read_bytes().splitlines() != KEY.read_bytes().splitlines():
        raise ValueError('Ключ релиза изменился.')
    return source, revision


def run():
    with locked():
        job = read('job')
        if job.get('status') != 'queued' or time.time() - job['started'] > 30:
            return
        save('job', dict(job, status='running', step=1))
    result = 'failed'
    try:
        tag = job['target']
        if version(tag) <= version('v' + installed()['version']):
            return
        if shutil.disk_usage('/').free < 2 * 1024**3:
            result = 'space'
            return
        with tempfile.TemporaryDirectory(dir='/var/tmp') as temp:
            result = 'verification'
            source, revision = unpack(tag, Path(temp))
            result = 'failed'
            progress(2)
            subprocess.run(['/usr/bin/python3', str(source/'installer.py'), '--update',
                            '--signed-target', tag, '--revision', revision],
                           stdin=subprocess.DEVNULL, check=True)
            state = installed()
            if state['revision'] == revision and state['phase'] == 'complete' and 'v'+state['version'] == tag:
                result = 'success'
    except (OSError, ValueError, KeyError, tarfile.TarError, subprocess.CalledProcessError):
        step = read('job')['step']
        result = {8:'https', 9:'rollback_failed', 10:'rollback'}.get(step, result)
        raise
    finally:
        finish(result)


def console():
    refresh()
    data = status()
    if data.get('error'):
        raise RuntimeError(data['error'])
    if not data['available']:
        print('Установлена версия '+data['current']+'. Новых стабильных версий нет.')
        return 0
    if not data['key'] or not data['packaged']:
        raise RuntimeError('Для обновления нужен ключ проверки и подписанный пакет.')
    print(data['current']+' → '+data['tag']+'. Возможен перерыв связи. Будет создана копия для отката.')
    if input('Начать? да / нет: ').strip().lower() != 'да':
        return 0
    job = control('updates.start', data['tag'])['job']
    last = None
    while job['status'] in ACTIVE:
        if job['step'] != last:
            last = job['step']
            print(('Ожидание запуска', 'Проверка релиза', 'Проверка сервера', 'Пакеты',
                   'Сборка', 'Резервная копия', 'Установка', 'Перезапуск служб',
                   'Проверка HTTPS', 'Откат', 'Предыдущая версия восстановлена')[last], flush=True)
        time.sleep(2)
        job = status()['job']
    print('Результат:', job['status'])
    return 0 if job['status']=='success' else 1


if __name__ == '__main__':
    os.umask(0o077)
    {'check': refresh, 'run': run}[sys.argv[1]]()
