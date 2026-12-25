"""Portable, allowlisted logical archive. No programs or executable configuration."""
import contextlib
import hashlib
import io
import json
import os
import re
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
import time

MAX_EXPANDED=512*1024*1024
# qWDTT keeps profiles, device keys and its local admin credentials in these files; nothing else is copied.
QWDTT_FILES=('settings.json','id.key','events.json','wdtt/passwords.json','wdtt/wg-keys.dat','wdtt/owner-password',
             'wdtt/admin-token','wdtt/admin.crt','wdtt/admin.key')

def layout(prefix='relay',panel_dir=None):
    return {
      'users':Path('/etc/'+prefix+'-panel/users.json'),
      'owner':Path('/var/lib/'+prefix+'-panel'),
      'hy2':Path('/var/lib/'+prefix+'-hy2'),
      'awg':Path('/var/lib/'+prefix+'-awg'),
      'cascade':Path('/etc/'+prefix+'-cascade'),
      'qwdtt':Path('/var/lib/'+prefix+'-qwdtt'),
      'usage':Path('/var/lib/tproxy-accounting/usage.json'),
      'site':Path(os.getenv('RELAY_BACKUP_SITE','/srv/relay-site')),
      'hy2config':Path('/etc/hysteria/config.yaml'),
      'hy2cover':Path('/var/lib/hysteria/cover'),
      'caddy':Path('/etc/caddy/Caddyfile'),
      'svalka':Path(os.getenv('RELAY_BACKUP_SVALKA','/opt/svalka-sync/pb_data')),
      'panel_dir':Path(panel_dir or '/opt/relay-panel/current/panel'),
    }

def sqlite_snapshot(source,target):
    with contextlib.closing(sqlite3.connect(f'file:{source}?mode=ro',uri=True)) as a,contextlib.closing(sqlite3.connect(target)) as b:a.backup(b)
    target.chmod(0o600)

def svalka_domain():
    try:return json.loads(Path('/etc/relay-panel/install.json').read_text()).get('svalka_domain') or ''
    except (OSError,ValueError):return ''

def build_tar(output,paths,backup_dir=None):
    """Create a consistent SQLite snapshot and stream the compressed plaintext only to age."""
    base=Path(os.getenv('RELAY_BACKUP_TMP','/run')) if os.name=='posix' and Path('/run').is_dir() else None
    with tempfile.TemporaryDirectory(prefix='relay-snapshot-',dir=base) as tmp:
        temp=Path(tmp);files={}
        for logical,path in [('telegram/users.json',paths['users']),('telegram/usage.json',paths['usage']),('owner/auth.json',paths['owner']/'auth.json')]:
            if path.exists():
                dest=temp/(logical.replace('/','_'));dest.write_bytes(path.read_bytes());dest.chmod(0o600);files[logical]=dest
        for logical,path in [('owner/panel.sqlite3',paths['owner']/'panel.sqlite3'),('hysteria/hy2.sqlite3',paths['hy2']/'hy2.sqlite3')]:
            if path.exists():
                dest=temp/logical.replace('/','_');sqlite_snapshot(path,dest);files[logical]=dest
        if paths.get('awg') and (paths['awg']/'awg.sqlite3').exists():
            dest=temp/'awg.sqlite3';sqlite_snapshot(paths['awg']/'awg.sqlite3',dest);files['amnezia/awg.sqlite3']=dest
        # Only a СВАЛКА the panel manages (install.json has its domain) is restorable; a leftover or
        # rolled-back database without a domain would make the whole copy impossible to restore.
        if paths.get('svalka') and (paths['svalka']/'data.db').exists() and svalka_domain():
            # СВАЛКА accounts and records; PocketBase's log database is not needed.
            dest=temp/'svalka_data.db';sqlite_snapshot(paths['svalka']/'data.db',dest);files['svalka/data.db']=dest
        if paths.get('cascade'):
            for name in ('state.json','private.key','public.key','transport.json'):
                path=paths['cascade']/name
                if path.is_file():
                    dest=temp/('cascade_'+name);dest.write_bytes(path.read_bytes());dest.chmod(0o600)
                    files['cascade/'+name]=dest
        if paths.get('qwdtt') and (paths['qwdtt']/'settings.json').is_file():
            for name in QWDTT_FILES:
                path=paths['qwdtt']/name
                if path.is_file() and not path.is_symlink():
                    dest=temp/('qwdtt_'+name.replace('/','_'));dest.write_bytes(path.read_bytes());dest.chmod(0o600)
                    files['qwdtt/'+name]=dest
        for logical,folder in [('site',paths['site']),('hysteria/cover',paths['hy2cover'])]:
            if folder.exists():
                for path in folder.rglob('*'):
                    if path.is_file() and not path.is_symlink():files[logical+'/'+path.relative_to(folder).as_posix()]=path
        if backup_dir:
            for name in ('config.json','rclone.conf'):
                path=Path(backup_dir)/name
                if path.exists():files['backup/'+name]=path
        if len(files)+1>2000:raise ValueError('В копии слишком много файлов (не больше 2000 вместе с манифестом).')
        users=json.loads(files['telegram/users.json'].read_text())
        redirects=[]
        if paths.get('caddy') and paths['caddy'].exists():
            pattern=r'(?m)^([A-Za-z0-9., -]+)\s*\{\s*redir\s+https://'+re.escape(users['host'])+r'\{uri\}\s+(permanent|temporary|301|302|307|308)\s*\}'
            # Redirect blocks may also live in sites.d, where the installer keeps the owner's own sites.
            config=paths['caddy'].read_text()+''.join('\n'+p.read_text() for p in sorted((paths['caddy'].parent/'sites.d').glob('*.caddy')))
            for match in re.finditer(pattern,config):
                for host in re.split(r'[,\s]+',match[1].strip()):
                    if host:redirects.append({'host':host,'code':match[2]})
        metadata={'schema':1,'created':int(time.time()),'telegram_domain':users['host'],'hysteria':False,'redirects':redirects,'files':{}}
        if 'hysteria/hy2.sqlite3' in files:
            with contextlib.closing(sqlite3.connect(files['hysteria/hy2.sqlite3'])) as c:
                settings={k:json.loads(v) for k,v in c.execute('SELECT k,v FROM settings WHERE k IN (?,?)',('host','port'))}
            metadata.update(hysteria=True,hysteria_domain=settings['host'],hysteria_port=settings['port'])
        if 'amnezia/awg.sqlite3' in files:
            with contextlib.closing(sqlite3.connect(files['amnezia/awg.sqlite3'])) as c:
                settings={k:json.loads(v) for k,v in c.execute("SELECT k,v FROM settings WHERE k IN ('host','port')")}
            metadata.update(amnezia=True,amnezia_domain=settings['host'],amnezia_port=settings['port'])
        if 'svalka/data.db' in files:
            metadata.update(svalka=True,svalka_domain=svalka_domain())
        if 'qwdtt/settings.json' in files:
            settings=json.loads(files['qwdtt/settings.json'].read_text())
            metadata.update(qwdtt=True,qwdtt_domain=settings['host'],qwdtt_port=settings['port'])
        total=0
        with tarfile.open(fileobj=output,mode='w|gz') as archive:
            for name,path in files.items():
                # Snapshot mutable files again before hashing/streaming; no payload content is logged.
                body=path.read_bytes();total+=len(body)
                if total>MAX_EXPANDED:raise ValueError('Копия слишком велика для этой версии (512 МБ).')
                metadata['files'][name]={'size':len(body),'sha256':hashlib.sha256(body).hexdigest()}
                item=tarfile.TarInfo(name);item.size=len(body);item.mode=0o600;archive.addfile(item,io.BytesIO(body))
            body=json.dumps(metadata,ensure_ascii=False).encode()
            item=tarfile.TarInfo('manifest.json');item.size=len(body);item.mode=0o600;archive.addfile(item,io.BytesIO(body))
        return metadata

def encrypt(path,recipient,paths,backup_dir=None):
    path=Path(path);pending=path.with_name(path.name+'.pending')
    pending.unlink(missing_ok=True)
    try:
        process=subprocess.Popen(['age','--encrypt','--recipient',recipient,'--output',str(pending)],stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        try:metadata=build_tar(process.stdin,paths,backup_dir)
        except Exception:
            process.stdin.close();process.kill();process.wait();raise
        process.stdin.close();error=process.stderr.read();process.stderr.close();status=process.wait(timeout=120)
        if status:raise ValueError('Не удалось зашифровать копию. Проверь публичный ключ age.')
        pending.chmod(0o600);pending.replace(path);return metadata
    finally:pending.unlink(missing_ok=True)

def inspect_tar(path,destination):
    """Validate everything before creating target files; reject links, duplicates and traversal."""
    destination=Path(destination)
    with tarfile.open(path,'r:gz') as archive:
        members=[];names=set();total=0
        for item in archive:
            name=item.name
            if not item.isfile() or name.startswith('/') or '..' in Path(name).parts or '\\' in name or name in names:raise ValueError('Небезопасная структура архива.')
            if name!='manifest.json' and name not in ('telegram/users.json','telegram/usage.json','owner/auth.json','owner/panel.sqlite3','hysteria/hy2.sqlite3','amnezia/awg.sqlite3','backup/config.json','backup/rclone.conf','cascade/state.json','cascade/private.key','cascade/public.key','cascade/transport.json','svalka/data.db')+tuple('qwdtt/'+x for x in QWDTT_FILES) and not name.startswith(('site/','hysteria/cover/')):raise ValueError('Неизвестный файл в архиве.')
            names.add(name);total+=item.size
            if total>MAX_EXPANDED or len(names)>2000:raise ValueError('Архив превышает допустимый размер.')
            members.append(item)
        if 'manifest.json' not in names:raise ValueError('Нет манифеста резервной копии.')
        manifest=json.load(archive.extractfile('manifest.json'))
        if not isinstance(manifest,dict) or manifest.get('schema')!=1 or not isinstance(manifest.get('files'),dict) or set(manifest['files'])!=names-{'manifest.json'}:raise ValueError('Неподдерживаемая или повреждённая копия.')
        if not {'telegram/users.json','owner/auth.json','owner/panel.sqlite3'}<=names:raise ValueError('В копии нет обязательных данных.')
        if type(manifest.get('hysteria')) is not bool or manifest['hysteria']!=('hysteria/hy2.sqlite3' in names):raise ValueError('Неполная копия Hysteria.')
        for item in members:
            body=archive.extractfile(item).read()
            if item.name!='manifest.json':
                expected=manifest['files'][item.name]
                if not isinstance(expected,dict) or expected.get('size')!=len(body) or expected.get('sha256')!=hashlib.sha256(body).hexdigest():raise ValueError('Проверка целостности копии не пройдена.')
            target=destination/item.name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(body);target.chmod(0o600)
    transport=destination/'cascade/transport.json'
    if transport.exists():
        from cascade_network import validate_transport
        validate_transport(json.loads(transport.read_text()))
        if not (destination/'cascade/state.json').exists():raise ValueError('Транспорт без состояния каскада.')
    if bool(manifest.get('svalka'))!=(destination/'svalka/data.db').exists():raise ValueError('Неполная копия СВАЛКИ.')
    validate_qwdtt(destination/'qwdtt',manifest)
    for name in ('owner/panel.sqlite3','hysteria/hy2.sqlite3','amnezia/awg.sqlite3','svalka/data.db'):
        p=destination/name
        if p.exists():
            with contextlib.closing(sqlite3.connect(f'file:{p}?mode=ro',uri=True)) as db:
                if db.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise ValueError('Повреждена база данных в копии.')
    users=json.loads((destination/'telegram/users.json').read_text())
    if not isinstance(users,dict) or users.get('host')!=manifest.get('telegram_domain') or not isinstance(users.get('users'),list) or len(users['users'])>100:raise ValueError('Некорректные профили в копии.')
    for user in users['users']:
        if not isinstance(user,dict) or not isinstance(user.get('secret'),str) or not isinstance(user.get('id'),str) or not re.fullmatch(r'[0-9a-f]{32}',user['secret']) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',user['id']) or type(user.get('enabled')) is not bool:raise ValueError('Некорректный ключ в копии.')
    awg=destination/'amnezia/awg.sqlite3'
    if bool(manifest.get('amnezia'))!=awg.exists():raise ValueError('Неполная копия AmneziaWG')
    if awg.exists():
        from awg_control import validate_settings,valid_key
        with contextlib.closing(sqlite3.connect(awg)) as c:
            c.row_factory=sqlite3.Row
            settings={r['k']:json.loads(r['v']) for r in c.execute('SELECT * FROM settings')}
            validate_settings(settings)
            from awg_routing import validate_geo,policy
            for key in ('routing_geo','routing_previous'):
                if key in settings:validate_geo(settings[key])
            if settings['host']!=manifest.get('amnezia_domain') or settings['port']!=manifest.get('amnezia_port'):raise ValueError('Настройки AmneziaWG не совпадают с манифестом')
            peers=c.execute('SELECT * FROM users').fetchall()
            if len(peers)>100:raise ValueError('Слишком много пользователей AmneziaWG')
            addresses=set();publics=set()
            for u in peers:
                if 'routing' in u.keys():policy(u['routing'])
                for field in ('limit_down','limit_up'):
                    if field in u.keys():
                        from awg_speed import validate
                        validate(u[field])
                if not re.fullmatch(r'u_[0-9a-f]{12}',u['id']) or not all(valid_key(u[k]) for k in ('private','public','psk')) or type(u['address']) is not int or not 2<=u['address']<=254 or u['address'] in addresses or u['public'] in publics:raise ValueError('Некорректный профиль AmneziaWG')
                addresses.add(u['address']);publics.add(u['public'])
            if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='routing_pending'").fetchone():
                for row in c.execute('SELECT address FROM routing_pending'):
                    if type(row[0]) is not int or not 2<=row[0]<=254:raise ValueError('Некорректное состояние маршрутизации AWG')
    return manifest

def validate_qwdtt(folder,manifest):
    """All or nothing: settings, keys and the profile database must be present and consistent."""
    if bool(manifest.get('qwdtt'))!=(folder/'settings.json').exists():raise ValueError('Неполная копия qWDTT.')
    if not manifest.get('qwdtt'):return
    from qwdtt_control import validate_settings
    for name in QWDTT_FILES:
        if name!='events.json' and not (folder/name).is_file():raise ValueError('Неполная копия qWDTT.')
    settings=validate_settings(json.loads((folder/'settings.json').read_text()))
    if settings['host']!=manifest.get('qwdtt_domain') or settings['port']!=manifest.get('qwdtt_port'):raise ValueError('Настройки qWDTT не совпадают с манифестом.')
    database=json.loads((folder/'wdtt/passwords.json').read_text())
    if not isinstance(database,dict) or not isinstance(database.get('passwords'),dict) or not isinstance(database.get('devices',{}),dict) or len(database['passwords'])>1000:
        raise ValueError('Некорректная база профилей qWDTT.')
    if not re.fullmatch(r'[0-9a-f]{64}',(folder/'id.key').read_text().strip()):raise ValueError('Некорректный ключ qWDTT.')
    if len((folder/'wdtt/wg-keys.dat').read_text().split())<4:raise ValueError('Некорректные ключи qWDTT.')

def decrypt(ciphertext,identity,destination):
    """The private identity lives in a tmpfs file only for this operation."""
    destination=Path(destination);destination.mkdir(parents=True,exist_ok=True)
    key=destination/'identity.txt';plain=destination/'archive.tar.gz'
    try:
        key.write_text(identity);key.chmod(0o600)
        result=subprocess.run(['age','--decrypt','--identity',str(key),'--output',str(plain),str(ciphertext)],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=120)
        if result.returncode:raise ValueError('Ключ восстановления не подходит или архив повреждён.')
        return inspect_tar(plain,destination/'files')
    finally:
        key.unlink(missing_ok=True);plain.unlink(missing_ok=True)
