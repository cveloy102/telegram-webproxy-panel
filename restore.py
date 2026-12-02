"""Explicit, portable disaster recovery into an already installed fresh VPS."""
import argparse
import contextlib
import json
import os
import re
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

def merge_redirects(config,redirects,target,existing=''):
    """`existing` is the text of /etc/caddy/sites.d: a host already defined there (the installer moves the
    owner's own sites and redirects into that folder) is left alone instead of being defined twice."""
    from installer import domain_name
    from caddy_sites import items,hosts
    target=domain_name(target)
    defined=set()
    for kind,head,_ in items(existing):
        if kind=='block':defined|=hosts(head)
    if not isinstance(redirects,list) or len(redirects)>20:raise ValueError('Некорректные перенаправления в копии.')
    for entry in redirects:
        host=domain_name(entry['host']);code=entry['code']
        if host==target or code not in ('permanent','temporary','301','302','307','308'):raise ValueError('Некорректное перенаправление.')
        if host in defined:continue
        block=host+' {\n redir https://'+target+'{uri} '+code+'\n}\n'
        pattern=r'(?m)^'+re.escape(host)+r'\s*\{\s*redir\s+https://'+re.escape(target)+r'\{uri\}\s+(?:permanent|temporary|301|302|307|308)\s*\}\s*'
        if re.search(pattern,config):config=re.sub(pattern,lambda m:block,config)
        elif re.search(r'(?m)^'+re.escape(host)+r'\s*\{',config):raise ValueError('Домен перенаправления уже используется другой настройкой Caddy: '+host)
        else:config+='\n'+block
    return config

def restore_files(files,paths):
    """Only logical data files are copied, never programs or executable config."""
    cascade=files/'cascade'
    if cascade.exists():
        from cascade_network import validate_state,public_key,run
        from cascade_network import validate_transport
        if (cascade/'transport.json').exists(): validate_transport(json.loads((cascade/'transport.json').read_text()))
        value=validate_state(json.loads((cascade/'state.json').read_text()))
        if value.get('host'):
            private=public_key((cascade/'private.key').read_text().strip())
            public=public_key((cascade/'public.key').read_text().strip())
            if run('wg','pubkey',input=private+'\n').stdout.strip()!=public:
                raise ValueError('Ключи каскада в резервной копии не совпадают.')
    mappings=[('telegram/users.json',paths['users'],'root','root',0o600),('telegram/usage.json',paths['usage'],'tproxy','relayadmin',0o640),('owner/auth.json',paths['owner']/'auth.json','relayadmin','relayadmin',0o600),('owner/panel.sqlite3',paths['owner']/'panel.sqlite3','relayadmin','relayadmin',0o600),('hysteria/hy2.sqlite3',paths['hy2']/'hy2.sqlite3','root','root',0o600)]
    if paths.get('awg'):mappings.append(('amnezia/awg.sqlite3',paths['awg']/'awg.sqlite3','root','root',0o600))
    if paths.get('svalka') and paths['svalka'].exists():mappings.append(('svalka/data.db',paths['svalka']/'data.db','svalka','svalka',0o600))
    if paths.get('cascade'):
        for name in ('state.json','private.key','public.key','transport.json'):
            mappings.append(('cascade/'+name,paths['cascade']/name,'root','root',0o600))
    if paths.get('qwdtt') and (files/'qwdtt/settings.json').exists():
        from backup_archive import QWDTT_FILES
        for name in QWDTT_FILES:mappings.append(('qwdtt/'+name,paths['qwdtt']/name,'root','root',0o600))
    for name,target,user,group,mode in mappings:
        source=files/name
        if not source.exists():continue
        target.parent.mkdir(parents=True,exist_ok=True)
        if name.startswith(('cascade/','qwdtt/')):target.parent.chmod(0o700)
        for suffix in ('-wal','-shm','-journal'):
            if target.name.endswith(('.sqlite3','.db')):Path(str(target)+suffix).unlink(missing_ok=True)
        pending=target.with_name(target.name+'.restore');shutil.copyfile(source,pending);shutil.chown(pending,user,group);pending.chmod(mode);pending.replace(target)
    for name,target in [('site',paths['site']),('hysteria/cover',paths['hy2cover'])]:
        source=files/name
        if source.exists():
            if target.exists():shutil.rmtree(target)
            shutil.copytree(source,target)
            for p in [target,*target.rglob('*')]:
                p.chmod(0o755 if p.is_dir() else 0o644)
                if name.startswith('hysteria'):shutil.chown(p,'hysteria','hysteria')


def validate_target(manifest,current):
    if current['domain']!=manifest['telegram_domain']:
        raise ValueError('Установи панель с прежним доменом из копии. Новый IP допустим.')
    for name,flag,field in (('Hysteria','hysteria','hy2_domain'),('AmneziaWG','amnezia','awg_domain')):
        archived=bool(manifest.get(flag));installed=bool(current.get(field))
        if archived!=installed:
            raise ValueError('Набор протоколов не совпадает: '+name+'. Используй установку с тем же набором протоколов, что в копии.')
        archived_domain=manifest.get('hysteria_domain' if flag=='hysteria' else 'amnezia_domain')
        if archived and current[field]!=archived_domain:
            raise ValueError('Сначала установи '+name+' с прежним доменом из копии.')

def validate_svalka(manifest,current):
    # A copy without СВАЛКА may go onto a server with it (it simply starts empty), not the other way round.
    if manifest.get('svalka') and not current.get('svalka_domain'):
        raise ValueError('В копии есть сервер СВАЛКИ. Сначала установи панель с СВАЛКОЙ на прежнем домене: '+str(manifest.get('svalka_domain')))
    if manifest.get('svalka') and manifest.get('svalka_domain') and current['svalka_domain']!=manifest['svalka_domain']:
        raise ValueError('Сначала установи СВАЛКУ с прежним доменом из копии: '+manifest['svalka_domain']+'. Иначе приложения её не найдут.')

def validate_qwdtt(manifest,current):
    # Like СВАЛКА: a copy without qWDTT may go onto a server with it (it starts empty), not the other way round.
    if manifest.get('qwdtt') and current.get('qwdtt_domain')!=manifest.get('qwdtt_domain'):
        raise ValueError('В копии есть qWDTT. Сначала установи панель с qWDTT на прежнем домене: '+str(manifest.get('qwdtt_domain'))+'. Иначе ссылки подключения не заработают.')

def restore_qwdtt_units():
    """The restored port may differ from this install's answer: services follow the copy, like Hysteria."""
    import installer,qwdtt_install
    settings=json.loads((qwdtt_install.ROOT/'settings.json').read_text())
    installer.write(qwdtt_install.ROOT/'guard.nft',qwdtt_install.guard(settings['port']),mode=0o600)
    for name,body in qwdtt_install.units(settings['port']).items():installer.write('/etc/systemd/system/'+name,body)
    subprocess.run(['systemctl','daemon-reload'],check=True)
    return settings['port']

def new_svalka_instance(database):
    """Apps compare all their records with the server once, so edits newer than this copy come back."""
    import secrets
    with contextlib.closing(sqlite3.connect(database)) as c,c:
        if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='svalka_settings'").fetchone():
            c.execute("UPDATE svalka_settings SET value=? WHERE key='instance'",(secrets.token_hex(8),))

def restore_main(argv=None, *, confirmed=False):
    if os.geteuid()!=0:raise ValueError('Восстановление запускается от root.')
    parser=argparse.ArgumentParser(description='Восстановить зашифрованную копию Relay Panel')
    parser.add_argument('archive',type=Path);parser.add_argument('--identity',type=Path,required=True);parser.add_argument('--inspect',action='store_true')
    parser.add_argument('--standby',action='store_true',help='Восстановить данные без запуска клиентских подключений и автокопий')
    args=parser.parse_args(argv)
    sys.path.insert(0,str(Path(__file__).parent/'panel'))
    from backup_archive import decrypt,layout
    from installer import domain_name
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix='relay-restore-',dir='/run') as tmp:
        temp=Path(tmp);manifest=decrypt(args.archive,args.identity.read_text(),temp)
        domain=domain_name(manifest['telegram_domain']);hy2=domain_name(manifest['hysteria_domain']) if manifest['hysteria'] else None
        awg=domain_name(manifest['amnezia_domain']) if manifest.get('amnezia') else None
        redirects=manifest.get('redirects',[])
        print('Дата копии (Unix):',manifest['created']);print('Telegram:',domain);print('Hysteria:',hy2 or 'нет')
        print('AmneziaWG:',awg or 'нет')
        print('СВАЛКА:',manifest.get('svalka_domain') or ('есть' if manifest.get('svalka') else 'нет'))
        print('qWDTT:',manifest.get('qwdtt_domain') or 'нет')
        if args.inspect:print('Копия расшифрована, манифест и базы проверены. Данные сервера не изменены.');return
        current=json.loads(Path('/etc/relay-panel/install.json').read_text())
        validate_target(manifest,current)
        validate_svalka(manifest,current)
        validate_qwdtt(manifest,current)
        qwdtt=bool(manifest.get('qwdtt'))
        svalka=bool(manifest.get('svalka'))
        caddy=Path('/etc/caddy/Caddyfile')
        sites='\n'.join(p.read_text() for p in sorted((caddy.parent/'sites.d').glob('*.caddy')))
        restored_caddy=merge_redirects(caddy.read_text(),redirects,domain,sites)
        if not confirmed and input('Будут заменены все ключи, история и вход владельца. Введи ВОССТАНОВИТЬ: ').strip()!='ВОССТАНОВИТЬ':print('Отменено.');return
        import manage
        services=['relay-backup','relay-panel','relay-helper','relay-hy2','hysteria-server','relay-awg','amneziawg-server','relay-qwdtt','qwdtt-server','tproxy-server','mtproxy','relay-cascade','svalka-sync']
        subprocess.run(['systemctl','stop',*services],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        before=manage.backup(include_programs=True);print('Копия состояния до восстановления:',before)
        from backup_control import Controller as Backup
        from migration_control import Migration
        migration=Migration(Backup())
        try:
            migration.standby()
            for name in ('relay-refresh.timer','relay-refresh.service'):
                subprocess.run(['systemctl','stop',name],check=True,capture_output=True)
            paths=layout();restore_files(temp/'files',paths)
            if svalka:new_svalka_instance(paths['svalka']/'data.db')
            if (temp/'files/cascade/state.json').exists():
                from cascade_network import install_transport_runtime
                install_transport_runtime()
                subprocess.run(['systemctl','restart','relay-cascade'],check=True)
            if redirects:
                pending=caddy.with_suffix('.restore');pending.write_text(restored_caddy);pending.chmod(0o644)
                try:
                    subprocess.run(['caddy','validate','--adapter','caddyfile','--config',str(pending)],check=True,capture_output=True)
                    pending.replace(caddy);subprocess.run(['systemctl','reload','caddy'],check=True)
                finally:pending.unlink(missing_ok=True)
            from helper import Controller
            controller=Controller();controller.apply(controller.read(),start=False)
            if hy2:
                from hy2_control import Controller as Hysteria
                controller=Hysteria()
                with controller.db() as c:
                    c.execute('DELETE FROM samples');c.execute("UPDATE settings SET v=? WHERE k='epoch'",(json.dumps(''),))
                    settings=controller.settings(c)
                controller.apply_settings(settings,start=False)
                current['hy2_port']=settings['port']
                Path('/etc/relay-panel/install.json').write_text(json.dumps(current))
            if awg:
                from awg_control import Controller as Amnezia
                with Amnezia().db() as c:c.execute('DELETE FROM samples')
                current.update(awg_domain=awg,awg_port=manifest['amnezia_port'])
                Path('/etc/relay-panel/install.json').write_text(json.dumps(current))
            if qwdtt:
                current['qwdtt_port']=restore_qwdtt_units()
                Path('/etc/relay-panel/install.json').write_text(json.dumps(current))
            backup_source=temp/'files/backup';target=Path('/var/lib/relay-backup')
            target.mkdir(mode=0o700,exist_ok=True)
            for name in ('config.json','rclone.conf'):
                source=backup_source/name
                if source.exists():shutil.copyfile(source,target/name);(target/name).chmod(0o600)
            # State is fresh: force an off-site snapshot of the restored data after restart.
            (target/'state.json').unlink(missing_ok=True)
            if not args.standby:
                migration.data.update(phase='running',error='',step='Восстановление завершено')
                migration.data.pop('previous',None);migration.save()
                (migration.root/'blocked').unlink(missing_ok=True)
                subprocess.run(['systemctl','restart','mtproxy','tproxy-server','relay-refresh.timer'],check=True)
            subprocess.run(['systemctl','restart','relay-helper','relay-panel','relay-backup'],check=True)
            if hy2 and not args.standby:subprocess.run(['systemctl','restart','relay-hy2','hysteria-server'],check=True)
            if awg and not args.standby:subprocess.run(['systemctl','restart','amneziawg-server','relay-awg'],check=True)
            if current.get('qwdtt_domain') and not args.standby:subprocess.run(['systemctl','restart','qwdtt-server','relay-qwdtt'],check=True)
            if current.get('svalka_domain'):
                # The restored database holds the old panel account; give it this server's password again.
                import installer,svalka_install
                if args.standby:
                    # Kept stopped by the migration gate until "migration resume"; the CLI works offline.
                    svalka_install.upsert_panel_account(installer)
                else:
                    subprocess.run(['systemctl','restart','svalka-sync'],check=True)
                    svalka_install.wait_ready();svalka_install.upsert_panel_account(installer);svalka_install.secure_settings()
            from installer import health
            if not args.standby:health(current['domain'],public=False)
            from backup_routes import helper as backup_ready
            from hy2_routes import helper as hy2_ready
            for attempt in range(30):
                try:
                    backup_ready({'op':'status'})
                    if hy2 and not args.standby:hy2_ready({'op':'status'});controller.stats_api('online')
                    if awg and not args.standby:
                        from awg_routes import helper as awg_ready
                        awg_ready({'op':'migration_ready'})
                    break
                except (OSError,ValueError):time.sleep(1)
            else:raise ValueError('Службы управления не стали готовы после восстановления.')
            if args.standby:print('Данные восстановлены в режиме ожидания. Проверь DNS, сертификаты и порты. Для включения: relay-panel migration resume')
            else:
                print('Готово. Используй прежние пароль, 2FA и ключи. Проверь DNS всех доменов.')
                for protocol,field in (('Hysteria','hy2_port'),('AmneziaWG','awg_port')):
                    if field in current:print(protocol+': открой UDP '+str(current[field]))
                if current.get('qwdtt_port'):print('qWDTT: открой UDP и TCP '+str(current['qwdtt_port']))
        except Exception:
            if args.standby:
                migration.standby()
            else:
                migration.data.update(phase='running',error='',step='Восстановление отменено')
                migration.data.pop('previous',None);migration.save();(migration.root/'blocked').unlink(missing_ok=True)
            manage.restore_internal(before)
            raise ValueError('Восстановление не завершено. Предыдущее состояние возвращено; проверь службы через relay-panel status.') from None

def main(argv=None):
    sys.path.insert(0,str(Path(__file__).parent/'panel'))
    if '--inspect' in (argv if argv is not None else sys.argv[1:]):return restore_main(argv)
    from migration_state import exclusive
    with exclusive():return restore_main(argv)


if __name__=='__main__':
    try:main()
    except (ValueError,OSError) as error:print('Ошибка:',error,file=sys.stderr);sys.exit(1)
