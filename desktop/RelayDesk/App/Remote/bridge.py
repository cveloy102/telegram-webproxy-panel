"""Short-lived Python bridge, delivered over pinned SSH. No SSH credentials in requests."""
import contextlib
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request

RUN = Path('/run/autoturn-relay')
BUILD_TMP = Path('/var/tmp')
CAS = Path('/etc/relay-cascade')
STATE = Path('/etc/relay-panel/install.json')
ROOT = Path('/opt/relay-panel/current')
REPO = 'cveloy102/telegram-webproxy-panel'
UNIT = 'autoturn-relay-task'
PARTS = ('hy2', 'awg', 'qwdtt', 'svalka', 'buferturn')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text()) if path.is_file() else {}


def active(name):
    return subprocess.run(['systemctl', 'is-active', '--quiet', name], capture_output=True, timeout=10).returncode == 0


def status():
    result = read(RUN / 'status')
    if result.get('running') and not active(UNIT):
        result.update(running=False, error='Задача прервана. Заново проверьте состояние сервера.')
    return result


def inspect_host():
    require(os.geteuid() == 0, 'Нужны root или sudo без пароля.')
    osinfo = platform.freedesktop_os_release()
    require(osinfo['ID'] == 'ubuntu' and osinfo['VERSION_ID'] == '24.04' and platform.machine() == 'x86_64',
            'Нужен VPS с Ubuntu 24.04 LTS x86_64.')
    require(Path('/run/systemd/system').exists() and shutil.which('systemd-run'), 'Требуется systemd.')
    require(shutil.which('curl'), 'На VPS нет curl. Установите curl и ca-certificates.')
    panel, entry, end = read(STATE), read(CAS / 'state.json'), read(CAS / 'exit.json')
    require(not (CAS.exists() and not (entry or end)), 'Неполная конфигурация каскада. Проверьте /etc/relay-cascade.')
    require(not (end and (entry or panel)), 'Конфликт ролей входа и выхода.')
    require(not (STATE.exists() and not panel.get('domain')), 'Повреждён файл install.json.')
    public = (CAS / 'public.key').read_text().strip() if (CAS / 'public.key').is_file() else ''
    if end:
        tool = '/usr/local/bin/awg' if (CAS / 'transport.json').exists() else 'wg'
        public = subprocess.run([tool, 'show', 'wg-cascade', 'public-key'], capture_output=True,
                                check=True, text=True, timeout=8).stdout.strip()
    components = [p for p in PARTS if panel.get(p + '_domain')]
    if Path('/etc/relay-panel-buferturn/installer.json').exists() and 'buferturn' not in components:
        components.append('buferturn')
    return dict(identity=hashlib.sha256(Path('/etc/machine-id').read_bytes()).hexdigest(),
                role='exit' if end else 'panel' if panel else 'new',
                version=panel.get('version',''), revision=panel.get('revision',''), phase=panel.get('phase',''),
                domain=panel.get('domain',''), ip=panel.get('ip',''), components=components,
                exitIp=entry.get('host',''), port=(end or entry).get('port',0), name=entry.get('name',''),
                publicKey=public, peer=end.get('ru_public_key',entry.get('exit_public_key','')),
                enabled=bool(entry.get('enabled')), job=status(),
                ram=int(re.search(r'MemTotal:\s+(\d+)',Path('/proc/meminfo').read_text())[1]) // 1024,
                disk=shutil.disk_usage('/').free // (1024**2))


def guard(q):
    host = inspect_host()
    for key in ('identity', 'role', 'domain', 'phase', 'revision', 'exitIp', 'port', 'publicKey', 'peer', 'enabled', 'components'):
        require(host[key] == q['expected'][key], 'Состояние сервера изменилось. Повторите подключение.')
    rec = read(Path('/var/lib/relay-recovery/state.json'))
    require(not rec or rec.get('complete'), 'Сначала завершите восстановление панели в консоли.')
    require(not Path('/var/lib/relay-migration/blocked').exists() and
            read(Path('/var/lib/relay-migration/state.json')).get('phase','running') == 'running',
            'Сервер остановлен для переноса.')
    return host


@contextlib.contextmanager
def source(q):
    rev = q['revision']
    require(re.fullmatch('[a-f0-9]{40}', rev), 'Недопустимая версия панели.')
    with tempfile.TemporaryDirectory(prefix='autoturn-') as name:
        archive = Path(name) / 'source.tar.gz'
        url = 'https://codeload.github.com/' + REPO + '/tar.gz/' + rev
        try:
            with urllib.request.urlopen(url,timeout=60) as r, archive.open('wb') as out:
                require(r.geturl().startswith('https://codeload.github.com/'), 'Неожиданный адрес архива.')
                shutil.copyfileobj(r,out)
        except OSError:
            raise ValueError('VPS не смог загрузить панель с codeload.github.com. Проверьте DNS и доступ к GitHub.') from None
        with tarfile.open(archive) as tar:
            for m in tar.getmembers():
                require((m.isfile() or m.isdir()) and not m.name.startswith('/') and '..' not in Path(m.name).parts,
                        'Небезопасный путь в архиве.')
            tar.extractall(name,filter='data')
        root = Path(name) / ('telegram-webproxy-panel-' + rev)
        require((root / 'installer.py').is_file(), 'Неизвестный формат архива панели.')
        sys.path.insert(0,str(root))
        import installer as s
        require(s.VERSION == q['version'] and tuple(i[0] for i in s.COMPONENTS) == tuple(p+'_domain' for p in PARTS),
                'Панель изменила формат установки. Обновите AutoTurn Relay.')
        yield s, root


def domains(s, options, fields, step=''):
    for field in fields:
        if options.get(field):
            try:
                s.check_dns(options[field],options['ip'])
            except RuntimeError as ex:
                raise ValueError(options[field] + ' — ' + str(ex)) from None


def fill(s, cfg, opt):
    chosen = cfg['parts']
    require(set(chosen) <= set(PARTS), 'Неизвестный компонент.')
    require(not (cfg['mode']=='add' and 'buferturn' in chosen and len(chosen)>1),
            'На работающей панели добавляйте BuferTURN отдельно.')
    added = []
    original = s.ask
    try:
        for field, name, _, module in s.COMPONENTS:
            key = field.removesuffix('_domain')
            if key not in chosen:
                continue
            require(not opt.get(field), name + ' уже установлен.')
            item = chosen[key]
            answers = [s.domain_rule(opt,field)(item['domain'])]
            if key in PARTS[:3]:
                require(item['port'] not in [opt.get(p+'_port') for p in PARTS[:3]], 'Порт уже используется другим компонентом.')
                answers.append(str(item['port']))
            def answer(prompt, default=None, validate=None):
                require(answers and validate, 'Установщик изменил параметры ' + name)
                return validate(answers.pop(0))
            s.ask = answer
            __import__(module).ask_options(s,opt)
            require(not answers and opt.get(field), 'Не удалось настроить ' + name)
            added.append(field)
    finally:
        s.ask = original
    return added


def fresh(s,cfg):
    opt = s.site_options('Свои люди','','pixel')
    require(ipaddress.IPv4Address(cfg['ip']).is_global, 'Для входа нужен публичный IPv4.')
    opt.update(domain=s.domain_name(cfg['domain']), ip=cfg['ip'], email=s.valid_email(cfg['email']), phase='preparing')
    fields = fill(s,cfg,opt)
    domains(s,opt,['domain']+fields)
    return opt


def validate(s,cfg,host,exit_node):
    role = host['role']
    if exit_node:
        require(role in ('new','exit') and cfg['exitIp'], 'Неверная роль выхода.')
        if role=='new':
            require(not CAS.exists() and cfg['mode']=='install', 'Выход уже настроен либо отсутствует.')
            s.preflight(None,clean=False)
            s.check_udp_port(cfg['port'])
        else:
            require(active('relay-cascade-exit'), 'Служба выхода не работает.')
        return
    mode = cfg['mode']
    opt = read(STATE)
    require((mode=='install' and role=='new') or (mode in ('update','add') and role=='panel'), 'Изменилась роль VPS.')
    s.preflight(opt or None)
    if mode=='install':
        fresh(s,cfg)
    elif mode=='add':
        require(host['phase']=='complete' and cfg['parts'], 'Сначала завершите установку.')
        domains(s,opt,fill(s,cfg,opt))
    if cfg['exitIp']:
        from panel.cascade_network import endpoint
        endpoint(cfg['exitIp'])
        require(1024<=cfg['port']<=65535, 'Неверный UDP-порт.')


class Prepared(Exception):
    pass


def bootstrap(s,root,cfg,task,peer):
    import cascade_install as cascade
    from cascade_network import public_key
    end = task=='exit'
    values = ([json.dumps(dict(schema=1,ru_public_key=public_key(peer),port=cfg['port'])), 'да']
              if end else [cfg['name'],cfg['exitIp'],str(cfg['port']),'да'])
    if task=='pair':
        values.append(json.dumps(dict(schema=1,exit_public_key=public_key(peer))))
    def answer(prompt,default=None,validate=None):
        if not values and task=='prepare' and prompt.startswith('Вставь ответ'):
            raise Prepared
        require(values, 'Неизвестный запрос мастера каскада.')
        value=values.pop(0)
        if validate is s.yes_no:
            require(value=='да' and prompt.startswith(('Подготовить туннель','Установить выходной узел')),
                    'Изменилось подтверждение каскада.')
        return validate(value) if validate else value
    s.ask=answer
    if end:
        cascade.install_exit(s,root)
        require(active('relay-cascade-exit') and active('relay-exit-monitor'), 'Проверьте службы выходного узла.')
    else:
        try:
            cascade.prepare_entry(s)
        except Prepared:
            require(task=='prepare' and (CAS/'public.key').is_file(), 'Не удалось подготовить вход.')
    require(not values,'Не завершено сопряжение узлов.')


def control(op):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(100)
        sock.connect('/run/relay-cascade/control.sock')
        sock.sendall(json.dumps({'op':op}).encode()+b'\n')
        response=json.loads(sock.makefile('rb').readline(32768))
        require(response.get('ok'),response.get('error','Ошибка контроллера каскада.'))
        return response['data']


@contextlib.contextmanager
def panel_go_cache():
    # The transient service may have no HOME. Older pinned installers inherit
    # their Go environment; keep the cache private and off a RAM-backed /tmp.
    with tempfile.TemporaryDirectory(prefix='autoturn-relay-go-', dir=BUILD_TMP) as folder:
        root = Path(folder)
        gopath = root / 'gopath'
        paths = {'GOPATH': gopath, 'GOMODCACHE': gopath / 'pkg' / 'mod', 'GOCACHE': root / 'cache'}
        previous = {key: os.environ.get(key) for key in paths}
        try:
            for key, path in paths.items():
                path.mkdir(mode=0o700, parents=True)
                os.environ[key] = str(path)
            yield
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


@contextlib.contextmanager
def partial_panel_stop(s, cfg, host):
    # A previous fresh install can save its plan and fail before installing
    # either panel unit. The legacy update path stops both before backup.
    if cfg['mode'] != 'update' or host['role'] != 'panel' or host['phase'] != 'preparing':
        yield
        return
    original = s.run
    prebackup = True

    def run(*args, **kwargs):
        nonlocal prebackup
        if prebackup and args == ('systemctl', 'stop', 'relay-panel', 'relay-helper') and not kwargs:
            prebackup = False
            units = []
            for unit in args[2:]:
                result = subprocess.run(['systemctl', 'show', '-p', 'LoadState', '-p', 'ActiveState', unit + '.service'],
                                        capture_output=True, text=True, timeout=10)
                error = 'Не удалось подтвердить состояние ' + unit + '. Установка остановлена.'
                require(result.returncode == 0, error)
                properties = result.stdout.splitlines()
                require(len(properties) == 2 and all('=' in line for line in properties), error)
                fields = dict(line.split('=', 1) for line in properties)
                require(set(fields) == {'LoadState', 'ActiveState'}, error)
                load, active_state = fields['LoadState'], fields['ActiveState']
                # Missing unit files do not guarantee that the service is stopped.
                if load == 'not-found' and active_state in ('inactive', 'failed'):
                    continue
                require(load == 'loaded' and active_state in (
                    'active', 'inactive', 'failed', 'activating', 'deactivating', 'reloading', 'refreshing', 'maintenance'
                ), error)
                units.append(unit)
            if not units:
                return
            args = ('systemctl', 'stop', *units)
        return original(*args, **kwargs)

    s.run = run
    try:
        yield
    finally:
        s.run = original


def install(s,root,cfg,q):
    mode=cfg['mode']
    s.fresh_menu=lambda *_: mode=='install'
    s.existing_menu=lambda *_: '4' if mode=='add' else '1'
    s.new_options=lambda: fresh(s,cfg)
    s.optional_protocols=lambda opt, **kwargs: fill(s,cfg,opt)
    s.verify_domains=lambda opt,fields,step: domains(s,opt,fields)
    def confirm(prompt,default=None,validate=None):
        require(prompt.strip() in ('Начать? да / нет','Добавить BuferTURN? да / нет') and validate is s.yes_no,
                'Неизвестное подтверждение установщика.')
        require((mode=='install') == (not STATE.exists()), 'Изменилась роль VPS.')
        return validate('да')
    s.ask=confirm
    old=s.Steps.next
    def advance(self):
        old(self)
        progress(q, self.names[self.index-1])
    s.Steps.next=advance
    sys.argv=['installer.py','--source',str(root),'--revision',q['revision'],'--revision-date',q['date']]
    if mode=='update':
        sys.argv.append('--update')
    s.main()
    host=inspect_host()
    require(host['phase']=='complete', 'Установка ещё не завершена.')
    if mode!='add' or set(cfg['parts'])!={'buferturn'}:
        require(host['revision']==q['revision'], 'Не подтверждена версия панели.')
    require(set(cfg['parts']) <= set(host['components']), 'Проверьте добавленные компоненты.')


def execute(q):
    cfg,task=q['config'],q['task']
    host=guard(q)
    if task=='validate' and q.get('resumeEntryOnly') is True and q['exitNode'] is True and cfg['mode']=='update':
        # The existing exit is only being inspected during an entry-side retry.
        # No installer code is needed for these checks; the entry still validates
        # and loads the pinned source before performing any installation.
        require(host['role']=='exit', 'Это не настроенный выходной узел.')
        require(re.fullmatch('[a-f0-9]{40}', q['revision']), 'Недопустимая версия панели.')
        validate(None,cfg,host,True)
        return 'Готово'
    if task=='enable':
        require(host['role']=='panel' and host['phase']=='complete' and host['peer'] and
                host['exitIp']==cfg['exitIp'] and host['peer']==q['peer'], 'Сначала проверьте сопряжение.')
        data=control('check' if host['enabled'] else 'enable')
        require(data.get('enabled') and data.get('last_check',{}).get('ok'), 'Каскад не включён.')
        return 'Каскад включён, IP выхода подтверждён.'
    if task=='exitHealth':
        require(host['role']=='exit' and active('relay-cascade-exit') and active('relay-exit-monitor'),
                'Проверьте службы выхода и мониторинга.')
        return 'Службы выхода активны.'
    if task in ('backup','health'):
        require(host['role']=='panel','Панель не найдена.')
        sys.path[:0]=[str(ROOT),str(ROOT/'panel')]
        import installer as s, manage, fcntl
        from migration_state import mutation
        with mutation(),s.open_install_lock() as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            if task=='backup':
                return str(manage.backup())
            s.health(host['domain'])
            opt=read(STATE)
            if opt.get('phase')=='https-pending':
                opt['phase']='complete'
                s.json_write(STATE,opt,mode=0o600)
        if host['enabled']:
            control('check')
        return 'Службы и HTTPS проверены.'
    if task!='validate':
        progress(q,'Загрузка панели с GitHub')
    with source(q) as (s,root):
        if task=='validate':
            validate(s,cfg,host,q['exitNode'])
            return 'Готово'
        if task=='monitor':
            require(host['role']=='exit', 'Это не выходной узел.')
            from cascade_install import exit_menu
            exit_menu(s,root,True)
        elif task in ('prepare','exit','pair'):
            require(host['role']=='new' and cfg['mode']=='install','Сервер уже используется.')
            progress(q,'Подготовка туннеля' if task!='exit' else 'Установка выхода')
            bootstrap(s,root,cfg,task,q['peer'])
        elif task=='panel':
            validate(s,cfg,host,False)
            with panel_go_cache(), partial_panel_stop(s,cfg,host):
                install(s,root,cfg,q)
            if cfg['mode']=='install' and cfg['exitIp']:
                # Finish the pair even if the SSH client disappeared during the build.
                progress(q,'Проверка IP и включение каскада')
                current=inspect_host()
                require(current['peer'] and current['peer']==host['peer'] and current['exitIp']==cfg['exitIp'],
                        'Сопряжение изменилось. Проверьте выход в панели.')
                if not current['enabled']:
                    require(control('enable').get('enabled'),'Включите каскад в панели.')
        else:
            raise ValueError('Неизвестная операция.')
    return 'Готово'


def progress(q,message,running=True,error=''):
    temp=RUN / (q['id']+'.tmp')
    temp.write_text(json.dumps(dict(id=q['id'],task=q['task'],running=running,message=message,error=error)))
    temp.replace(RUN/'status')


def start(q,code):
    import fcntl
    RUN.mkdir(mode=0o700,exist_ok=True)
    require(re.fullmatch('[a-f0-9]{32}',q['id']), 'Некорректный номер операции.')
    with (RUN/'lock').open('w') as f:
        fcntl.flock(f,fcntl.LOCK_EX)
        require(not active(UNIT),'На сервере уже выполняется операция.')
        guard(q)
        script=RUN/(q['id']+'.py')
        script.write_text(code+'\nworker('+repr(q)+')\n')
        progress(q,'Запуск задачи')
        result=subprocess.run(['systemd-run','--quiet','--collect','--unit='+UNIT,'--service-type=exec',
                               '--property=StandardOutput=null','--property=StandardError=null',
                               '/usr/bin/python3','-I','-B',str(script)],capture_output=True,timeout=20)
        if result.returncode:
            script.unlink(missing_ok=True)
            raise ValueError('Не удалось запустить задачу systemd. Проверьте systemctl status '+UNIT)
    return status()


def error_text(ex):
    if isinstance(ex,(RuntimeError, ValueError)) and not isinstance(ex,json.JSONDecodeError):
        return str(ex)[:650] or 'Проверьте параметры установки.'
    if isinstance(ex,BlockingIOError):
        return 'Установщик уже запущен. Дождитесь окончания.'
    if isinstance(ex,subprocess.CalledProcessError):
        return 'Ошибка системной команды. Проверьте службы и журнал установки на VPS.'
    if isinstance(ex,OSError):
        return 'Системная ошибка на VPS. Проверьте доступность служб и свободное место. Код '+str(ex.errno)
    return 'Ошибка '+type(ex).__name__+'. Проверьте /var/log/relay-panel-install.log на VPS.'


def worker(q):
    os.umask(0o077)
    Path(__file__).unlink(missing_ok=True)
    try:
        message=execute(q)
        progress(q,message,False)
    except BaseException as ex:
        progress(q,'Остановлено',False,error_text(ex))


def dispatch(q,code):
    os.umask(0o077)
    try:
        with open(os.devnull,'w') as null,contextlib.redirect_stdout(null):
            op=q['op']
            if op=='inspect':
                answer=inspect_host()
            elif op=='ready':
                require(not active(UNIT),'На сервере уже выполняется операция.')
                guard(q)
                answer={'message':'Готово'}
            elif op=='status':
                answer=status()
            elif op=='code':
                sys.path.insert(0,str(ROOT))
                import manage
                require(not manage.owner_exists(), 'Владелец уже настроен.')
                require(read(Path('/var/lib/relay-panel/auth.json')).get('setup_expires',0)>time.time(),
                        'Код истёк. На сервере выполните relay-panel setup-code.')
                answer={'code':Path('/etc/relay-panel/setup-code').read_text().strip()}
            elif op=='validate':
                require(q['task']=='validate' and not active(UNIT),'Сервер занят.')
                answer={'message':execute(q)}
            elif op=='start':
                answer=start(q,code)
            else:
                raise ValueError('Неверный запрос.')
    except BaseException as ex:
        answer={'error':error_text(ex)}
    print(json.dumps(answer),flush=True)
