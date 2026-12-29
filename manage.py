#!/usr/bin/env python3
"""Local management. This utility never connects to an external control server."""
import contextlib
import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request

P=pathlib.Path
DATA=P('/var/lib/relay-panel')
ROOT=P('/etc/relay-panel')
BACKUPS=P('/var/backups/relay-panel')
NAMES=['relay-awg','amneziawg-server','relay-qwdtt','qwdtt-server','relay-backup','relay-hy2','hysteria-server','relay-panel','relay-helper','tproxy-server','mtproxy','relay-refresh.timer','relay-cascade','svalka-sync']

def owner_exists():
    path=DATA/'panel.sqlite3'
    if not path.exists():return False
    with contextlib.closing(sqlite3.connect(f'file:{path}?mode=ro',uri=True)) as conn:
        return bool(conn.execute('SELECT 1 FROM owner WHERE id=1').fetchone())

def show_access():
    state=json.loads((ROOT/'install.json').read_text())
    print('Панель: https://'+state['domain']+'/control/')
    if owner_exists():
        print('Владелец уже настроен. Войди со своим паролем. Ключи сохранены.')
    else:
        cfg=json.loads((DATA/'auth.json').read_text())
        if cfg['setup_expires']<time.time():print('Код первого входа истёк. Получить новый: relay-panel setup-code')
        else:
            print('Одноразовый код владельца: '+(ROOT/'setup-code').read_text().strip())
            expires=dt.datetime.fromtimestamp(cfg['setup_expires'],dt.timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
            print('Действует до '+expires+'. Задай пароль в браузере и подключи аутентификатор.')
    print('Дальше: «Выдать ключ» → «Ссылка / QR». Нужен Telegram с типом прокси WEB.')
    print('Зашифрованные копии на Google Диск включаются в панели: «Резервные копии».')
    print('\nОбновить потом: relay-panel update · меню: relay-panel menu · все команды: relay-panel help')

REPOSITORY='cveloy102/telegram-webproxy-panel'
HELP='''AutoTURN relay — команды на сервере (нужен root):

  relay-panel update       обновить панель до последней версии
  relay-panel menu         меню установщика: обновить, проверить, добавить компонент
  relay-panel add-buferturn добавить только сервер BuferTURN (без общего обновления)
  relay-panel status       состояние служб
  relay-panel setup-code   новый код первого входа (только пока владелец не создан)
  relay-panel backup       копия для отката на этом сервере (без шифрования)
  relay-panel restore      восстановить зашифрованную копию на этот сервер
  relay-panel migration status | stop | resume
                           переезд: остановить этот сервер и вернуть его в работу
  relay-panel help         эта справка

Подробнее: https://github.com/'''+REPOSITORY+'''#readme'''


def installer(arguments):
    """Download the published install.sh (the same one the README command runs) and start it here."""
    ref=os.environ.get('RELAY_PANEL_REF','main')
    if not re.fullmatch(r'[A-Za-z0-9._/-]+',ref):raise RuntimeError('Некорректная версия установщика в RELAY_PANEL_REF.')
    url='https://raw.githubusercontent.com/'+REPOSITORY+'/'+ref+'/install.sh'
    with tempfile.TemporaryDirectory(prefix='relay-panel-update-') as temp:
        script=P(temp)/'install.sh'
        request=urllib.request.Request(url,headers={'User-Agent':'RelayPanel'})
        try:
            with urllib.request.urlopen(request,timeout=60) as response:script.write_bytes(response.read(1024*1024))
        except OSError as error:raise RuntimeError('Не удалось скачать установщик с GitHub. Проверь интернет на сервере. '+str(error)) from None
        process=subprocess.Popen(['bash',str(script),*arguments])
        while True:
            # Ctrl+C reaches the installer too: it says what happened and exits on its own.
            try:return process.wait()
            except KeyboardInterrupt:continue


def installed_units(names):
    """Only units that exist here: an optional protocol that was never installed is not an error."""
    found=[]
    for name in names:
        state=subprocess.run(['systemctl','show','-p','LoadState','--value',name],capture_output=True,text=True).stdout.strip()
        if state=='loaded':found.append(name)
    return found

def backup(include_programs=False):
    BACKUPS.mkdir(parents=True,exist_ok=True);BACKUPS.chmod(0o700)
    path=BACKUPS/(dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S')+'-'+secrets.token_hex(3)+'.tar.gz')
    descriptor=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with tempfile.TemporaryDirectory(prefix='relay-backup-') as temp,os.fdopen(descriptor,'wb') as output,tarfile.open(fileobj=output,mode='w:gz') as archive:
        def no_database(item):
            if item.name.startswith('opt/svalka-sync/pb_data'):return None
            return None if P(item.name).name in ('awg.sqlite3','awg.sqlite3-wal','awg.sqlite3-shm','awg.sqlite3-journal') else (None if item.name.endswith(('panel.sqlite3','panel.sqlite3-wal','panel.sqlite3-shm','panel.sqlite3-journal','hy2.sqlite3','hy2.sqlite3-wal','hy2.sqlite3-shm','hy2.sqlite3-journal')) else item)
        paths=['/var/lib/relay-awg','/etc/systemd/system/relay-awg.service','/etc/systemd/system/amneziawg-server.service','/etc/tmpfiles.d/relay-awg.conf','/etc/sysctl.d/80-relay-awg.conf','/usr/local/bin/awg','/usr/local/bin/amneziawg-go','/etc/hysteria','/var/lib/hysteria','/var/lib/relay-hy2','/var/lib/relay-backup','/srv/relay-site','/etc/systemd/system/relay-backup.service','/etc/systemd/system/relay-hy2.service','/etc/systemd/system/hysteria-server.service','/usr/local/bin/hysteria','/etc/relay-panel','/etc/tproxy-server','/etc/mtproxy','/etc/caddy/Caddyfile','/etc/caddy/sites.d','/etc/caddy/proxy.d','/var/lib/relay-panel','/var/lib/tproxy-accounting','/var/lib/caddy','/usr/local/sbin/relay-panel']
        paths+=['/etc/relay-cascade','/etc/systemd/system/relay-cascade.service','/etc/sysctl.d/81-relay-cascade.conf']
        paths+=['/etc/systemd/system/svalka-sync.service','/opt/svalka-sync/pb_hooks','/opt/svalka-sync/pb_migrations']
        paths+=['/etc/systemd/system/relay-cascade-engine.service','/etc/systemd/system/relay-cascade.service.d/awg-transport.conf','/etc/tmpfiles.d/relay-cascade-awg.conf']
        paths += ['/etc/systemd/system/'+name+'.service.d/cascade.conf' for name in ('mtproxy','hysteria-server','amneziawg-server')]
        paths+=['/etc/modules-load.d/relay-conntrack.conf','/etc/sysctl.d/90-relay-conntrack.conf']
        paths+=['/var/lib/relay-qwdtt','/etc/systemd/system/relay-qwdtt.service','/etc/systemd/system/qwdtt-server.service','/etc/sysctl.d/82-relay-qwdtt.conf','/usr/local/bin/wdtt-server']
        if include_programs:
            paths+=['/opt/relay-panel','/opt/MTProxy','/usr/local/bin/tproxy-server','/opt/svalka-sync/pocketbase']
        from units import units
        paths += [str(P('/etc/systemd/system')/name) for name in units()]
        for source in paths:
            if P(source).exists():archive.add(source,arcname=source.lstrip('/'),filter=no_database)
        for database in (DATA/'panel.sqlite3',P('/var/lib/relay-hy2/hy2.sqlite3'),P('/var/lib/relay-awg/awg.sqlite3'),P('/opt/svalka-sync/pb_data/data.db')):
            if database.exists():
                target=P(temp)/database.name
                with contextlib.closing(sqlite3.connect(f'file:{database}?mode=ro',uri=True)) as source,contextlib.closing(sqlite3.connect(target)) as destination:source.backup(destination)
                info=archive.gettarinfo(str(target),arcname=str(database).lstrip('/'))
                import pwd,grp
                stat=database.stat();info.uid=stat.st_uid;info.gid=stat.st_gid;info.mode=0o600
                info.uname=pwd.getpwuid(stat.st_uid).pw_name;info.gname=grp.getgrgid(stat.st_gid).gr_name
                with open(target,'rb') as file:archive.addfile(info,file)
    return path

def start_each(names,attempts=4,pause=3):
    """Restart every service even when one fails, so a single unit never leaves the others down."""
    failed=[]
    for name in names:
        for attempt in range(attempts):
            subprocess.run(['systemctl','reset-failed',name],capture_output=True)
            if subprocess.run(['systemctl','restart',name],capture_output=True).returncode==0:break
            if attempt<attempts-1:time.sleep(pause)
        else:failed.append(name)
    return failed

def prune_backups(keep=5,folder=None):
    """Keep only the newest local update backups; each one holds every program and grows the disk."""
    folder=P(folder) if folder else BACKUPS
    if not folder.is_dir():return []
    # Names start with a UTC timestamp, so name order is age order.
    found=sorted((p for p in folder.glob('*.tar.gz') if p.is_file() and not p.is_symlink()),key=lambda p:p.name,reverse=True)
    for path in found[keep:]:path.unlink(missing_ok=True)
    return found[keep:]


def prune_releases(keep=3,base=None,units=None):
    """Remove old panel releases, never the current one or one still named by a systemd unit."""
    base=P(base) if base else P('/opt/relay-panel');units=P(units) if units else P('/etc/systemd/system')
    releases=base/'releases'
    if not releases.is_dir():return []
    current=(base/'current').resolve() if (base/'current').exists() else None
    referenced=''
    if units.is_dir():
        for path in units.rglob('*'):
            if path.is_file() and not path.is_symlink():
                try:referenced+=path.read_text(errors='ignore')+'\n'
                except OSError:pass
    folders=sorted((p for p in releases.iterdir() if p.is_dir() and not p.is_symlink()),key=lambda p:p.stat().st_mtime,reverse=True)
    removed=[]
    for path in folders[keep:]:
        # A whole path component only: release "0.5.0-1" must not be kept because "0.5.0-10" is named.
        if path.resolve()==current or re.search(re.escape(str(path))+r'(?![\w.-])',referenced):continue
        shutil.rmtree(path,ignore_errors=True);removed.append(path)
    return removed


def restore_internal(path):
    """Only installer-created local backups, for a failed update on the same host."""
    path=P(path)
    if path.parent.resolve()!=BACKUPS.resolve() or path.stat().st_uid!=0:raise RuntimeError('Неподходящий файл резервной копии.')
    subprocess.run(['systemctl','stop',*NAMES],check=False,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    current=P('/opt/relay-panel/current')
    if current.is_symlink():current.unlink()
    with tarfile.open(path) as archive:
        members=archive.getmembers()
        had_cascade=any(item.name=='etc/relay-cascade/state.json' for item in members)
        if not had_cascade:
            # A pre-cascade rollback must not retain dependencies on new code.
            subprocess.run(['systemctl','disable','--now','relay-cascade'],capture_output=True)
            for name in ('mtproxy','hysteria-server','amneziawg-server'):
                P('/etc/systemd/system/'+name+'.service.d/cascade.conf').unlink(missing_ok=True)
            P('/etc/systemd/system/relay-cascade.service').unlink(missing_ok=True)
            subprocess.run(['nft','delete','table','inet','relay_cascade'],capture_output=True)
        for item in members:
            if item.name.startswith('/') or '..' in P(item.name).parts:raise RuntimeError('Небезопасный путь в резервной копии.')
        binaries={'usr/local/bin/amneziawg-go','usr/local/bin/awg','usr/local/bin/hysteria','usr/local/bin/tproxy-server','opt/svalka-sync/pocketbase','usr/local/bin/wdtt-server'}
        ordinary=[]
        for item in members:
            if item.name not in binaries or not item.isfile():
                ordinary.append(item);continue
            # A different interface/client may still be using this executable.
            # Rename gives the restored service a new inode without ETXTBSY.
            target=P('/')/item.name
            with tempfile.NamedTemporaryFile(dir=target.parent,prefix=target.name+'.restore-',delete=False) as output:
                pending=P(output.name)
                try:
                    with archive.extractfile(item) as source:shutil.copyfileobj(source,output)
                    output.flush();os.fsync(output.fileno())
                    pending.chmod(item.mode & 0o777);os.chown(pending,item.uid,item.gid)
                    pending.replace(target)
                finally:pending.unlink(missing_ok=True)
        if any(item.name=='opt/svalka-sync/pb_data/data.db' for item in ordinary):
            # PocketBase uses WAL: a leftover log would be replayed over the restored snapshot.
            for suffix in ('-wal','-shm'):P('/opt/svalka-sync/pb_data/data.db'+suffix).unlink(missing_ok=True)
        archive.extractall('/',members=ordinary)
    subprocess.run(['systemctl','daemon-reload'],check=True)
    subprocess.run(['systemctl','reset-failed','mtproxy','tproxy-server','relay-helper','relay-panel'],check=True)
    sys.path.insert(0,str(P(__file__).parent/'panel'))
    from migration_state import blocked
    names=['relay-helper','relay-panel','caddy']
    if had_cascade:
        # The restored engine unit may predate the fix for its runtime folders; create them before it starts.
        for folder,mode in (('/run/relay-cascade',0o750),('/run/amneziawg',0o700)):P(folder).mkdir(mode=mode,exist_ok=True)
        names.insert(0,'relay-cascade')
    if not blocked():names+=['mtproxy','tproxy-server','relay-refresh.timer']
    failed=start_each(names)
    state=json.loads((ROOT/'install.json').read_text())
    selected=['relay-backup']
    if not blocked() and state.get('hy2_domain'):selected+=['relay-hy2','hysteria-server']
    if not blocked() and state.get('awg_domain'):selected+=['amneziawg-server','relay-awg']
    if not blocked() and state.get('qwdtt_domain'):selected+=['qwdtt-server','relay-qwdtt']
    # СВАЛКА may predate the panel (standalone install): its data is never quarantined on rollback.
    if state.get('svalka_domain') or P('/opt/svalka-sync/pb_data').exists():selected+=['svalka-sync']
    for field,services,paths in (
        ('hy2_domain',('relay-hy2','hysteria-server'),('/var/lib/relay-hy2','/etc/hysteria','/var/lib/hysteria')),
        ('awg_domain',('relay-awg','amneziawg-server'),('/var/lib/relay-awg',)),
        ('qwdtt_domain',('relay-qwdtt','qwdtt-server'),('/var/lib/relay-qwdtt',))):
        if state.get(field):continue
        subprocess.run(['systemctl','disable',*services],capture_output=True)
        for name in services:P('/etc/systemd/system/'+name+'.service').unlink(missing_ok=True)
        if field=='awg_domain':
            previous=P('/var/lib/relay-awg/previous-forwarding')
            if previous.exists() and previous.read_text().strip() in ('0','1'):
                subprocess.run(['sysctl','-w','net.ipv4.ip_forward='+previous.read_text().strip()],check=True,capture_output=True)
            for name in ('/etc/sysctl.d/80-relay-awg.conf','/etc/tmpfiles.d/relay-awg.conf'):P(name).unlink(missing_ok=True)
        if field=='qwdtt_domain':
            subprocess.run(['systemctl','stop',*services],capture_output=True)
            for table in ('relay_qwdtt','relay_qwdtt_routing'):subprocess.run(['nft','delete','table','inet',table],capture_output=True)
            P('/etc/sysctl.d/82-relay-qwdtt.conf').unlink(missing_ok=True)
        # Retain failed-addition secrets privately, outside the portable backup
        # inventory. Neither reboot nor later recovery may re-enable that protocol.
        present=[P(path) for path in paths if P(path).exists()]
        if present:
            quarantine=BACKUPS/('incomplete-'+field+'-'+secrets.token_hex(6));quarantine.mkdir(mode=0o700)
            for index,path in enumerate(present):shutil.move(str(path),str(quarantine/(str(index)+'-'+path.name)))
    subprocess.run(['systemctl','daemon-reload'],check=True)
    optional=[name for name in selected if P('/etc/systemd/system/'+name+'.service').exists()]
    if optional:
        subprocess.run(['systemctl','reset-failed',*optional],check=False)
        failed+=start_each(optional)
    # Type=simple reports started before the control socket and tunnel are ready.
    # Finish rollback only after the restored protocols actually accept requests.
    if not blocked():
        for field,module in (('awg_domain','awg_routes'),('hy2_domain','hy2_routes')):
            if not state.get(field):continue
            helper=__import__(module,fromlist=['helper']).helper
            for attempt in range(60):
                try:helper({'op':'migration_ready'});break
                except (OSError,ValueError):time.sleep(1)
            else:failed.append(field)
    if failed:raise RuntimeError('После отката не запустились: '+', '.join(failed)+'. Проверь: systemctl --failed')

def refresh():
    sys.path.insert(0,str(P(__file__).parent/'panel'))
    from migration_state import mutation
    with mutation():return refresh_active()


def refresh_active():
    # Download once and replace only after format checks; preserve the last good config on failure.
    path=P('/etc/mtproxy/proxy-multi.conf');temp=path.with_name('proxy-multi.conf.new')
    try:
        from panel.cascade_fetch import fetch_telegram
        content=fetch_telegram('https://core.telegram.org/getProxyConfig')
        if len(content)<100 or b'default ' not in content or b'proxy_for ' not in content:raise RuntimeError('Неожиданный формат Telegram config.')
        if content==path.read_bytes():return
        temp.write_bytes(content);shutil.chown(temp,'root','mtproxy');temp.chmod(0o640);temp.replace(path)
        subprocess.run(['systemctl','restart','mtproxy'],check=True)
    finally:temp.unlink(missing_ok=True)

def main():
    command=sys.argv[1] if len(sys.argv)>1 else 'status'
    if command in ('help','-h','--help'):print(HELP);return
    if os.geteuid()!=0:raise RuntimeError('Нужен root: sudo relay-panel '+(' '.join(sys.argv[1:])))
    if command=='add-buferturn':
        if len(sys.argv)!=2:raise ValueError('Команда не принимает адреса или ключи как аргументы: relay-panel add-buferturn')
        launcher=P(__file__).resolve().with_name('installer.py')
        os.execv('/usr/bin/python3',['/usr/bin/python3',str(launcher),'--add-buferturn'])
    if command=='update' and (ROOT/'install.json').exists() and 'RELAY_PANEL_REF' not in os.environ:
        from panel.updater import console
        sys.exit(console())
    if command in ('update','menu'):
        code=installer(['--update'] if command=='update' else [])
        if code:sys.exit(code)
        return
    sys.path.insert(0,str(P(__file__).parent/'panel'))
    if command=='migration':
        from backup_routes import helper
        action=sys.argv[2] if len(sys.argv)>2 else 'status'
        if action not in ('status','stop','resume'):raise ValueError('Команды: migration status, migration stop, migration resume')
        payload={'op':'migration_'+action}
        if action!='status':payload['confirm']=input('Введи домен этого сервера для подтверждения '+action+': ').strip()
        print(json.dumps(helper(payload),ensure_ascii=False,indent=2));return
    if command=='status':
        state=json.loads((ROOT/'install.json').read_text())
        print('AutoTURN relay '+state.get('version','· установка не завершена')+'\nhttps://'+state['domain']+'/control/')
        subprocess.run(['systemctl','--no-pager','--full','status',*installed_units(NAMES+['caddy'])],check=False)
    elif command=='backup':
        from installer import BACKUP_NOTE
        print('Копия для отката сохранена: '+str(backup()))
        print(BACKUP_NOTE)
    elif command=='restore':
        from restore import main as restore
        restore(sys.argv[2:])
    elif command=='setup-code':
        if owner_exists():raise RuntimeError('Владелец уже создан. Этот пункт не сбрасывает пароль или 2FA.')
        from installer import json_write,write
        cfg=json.loads((DATA/'auth.json').read_text());code=secrets.token_urlsafe(24)
        cfg.update(setup_hash=hashlib.sha256(code.encode()).hexdigest(),setup_expires=int(time.time())+86400)
        json_write(DATA/'auth.json',cfg,mode=0o600,user='relayadmin',group='relayadmin');write(ROOT/'setup-code',code+'\n',mode=0o600)
        subprocess.run(['systemctl','restart','relay-panel'],check=True);show_access()
    elif command=='refresh':refresh()
    else:raise RuntimeError('Неизвестная команда «'+command+'». Список команд: relay-panel help')

if __name__=='__main__':
    try:main()
    except (RuntimeError,OSError,ValueError) as error:print('Ошибка: '+str(error),file=sys.stderr);sys.exit(1)
    except KeyboardInterrupt:print('\nПрервано.',file=sys.stderr);sys.exit(130)
