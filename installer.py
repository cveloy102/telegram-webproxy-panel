#!/usr/bin/env python3
"""Interactive installer for a dedicated Ubuntu 24.04 amd64 VPS."""
import argparse
import contextlib
import datetime as dt
import hashlib
import html
import ipaddress
import json
import os
import pathlib
import platform
import re
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request

from units import units, caddyfile, FIREWALL
from panel.backend import active_users, health_url

VERSION='1.0.0'
BRAND='AutoTURN relay'
RELAY_COMMIT='c8adb8b7c6b7fc46c12ae3acb68be9070c26a8e8'
RELAY_SHA256='a78b48f536180143dd7005785ca397310c36ee0b132e19949a45d64f586ab549'
MTPROXY_COMMIT='f36d8af769ffaeac36978d38c2c0f6d1104c2137'
MTPROXY_SHA256='919795c416b870670841a21d1930ad97a24c7b84b9eb8c6f9e3de32f2fdf4655'
P=pathlib.Path
BASE=P('/opt/relay-panel')
# Files in /etc/caddy/sites.d written by this run; removed again if the update is rolled back.
PRESERVED=[]


def forget_preserved():
    while PRESERVED:PRESERVED.pop().unlink(missing_ok=True)
STATE=P('/etc/relay-panel/install.json')
LOG=P('/var/log/relay-panel-install.log')
SERVICES=['relay-panel','relay-helper','tproxy-server','mtproxy','relay-refresh.timer','relay-awg','amneziawg-server','relay-hy2','hysteria-server','relay-qwdtt','qwdtt-server','relay-backup','svalka-sync']


def open_install_lock():
    # Reopen without O_CREAT/O_TRUNC: Linux protected_regular rejects root writes
    # to somebody else's file in a sticky directory. Never follow a lock symlink.
    path='/run/lock/relay-panel-install.lock'
    flags=os.O_RDONLY|os.O_NOFOLLOW
    try:descriptor=os.open(path,flags)
    except FileNotFoundError:
        try:descriptor=os.open(path,flags|os.O_CREAT|os.O_EXCL,0o600)
        except FileExistsError:descriptor=os.open(path,flags)
    info=os.fstat(descriptor)
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=0:
        os.close(descriptor)
        raise RuntimeError('Файл блокировки установщика должен быть обычным файлом root: '+path+'. Данные сервера не изменены.')
    return os.fdopen(descriptor,'r')

def domain_name(value):
    value=value.strip().lower().rstrip('.')
    try:value=value.encode('idna').decode('ascii')
    except UnicodeError:raise ValueError('Не удалось прочитать домен.') from None
    if len(value)>253 or '.' not in value or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',p) for p in value.split('.')):
        raise ValueError('Нужен домен вроде tg.example.com, без https://, порта и пути.')
    try:ipaddress.ip_address(value)
    except ValueError:return value
    raise ValueError('Введи домен, а не IP-адрес.')

def site_options(title,contact,theme):
    title=title.strip()
    if not 1<=len(title)<=60 or any(ord(c)<32 for c in title):raise ValueError('Название: от 1 до 60 символов, без переносов строк.')
    contact=contact.strip().removeprefix('@')
    if contact and not re.fullmatch('[A-Za-z][A-Za-z0-9_]{3,31}',contact):raise ValueError('Контакт: Telegram username без ссылки, например @example_user, либо пустая строка.')
    if theme not in ('pixel','minimal'):raise ValueError('Неизвестная тема.')
    return dict(title=title,contact=contact,theme=theme)

def render_site(options):
    title=html.escape(options['title']); contact=options['contact']
    button=f'<a class="button" href="https://t.me/{html.escape(contact,quote=True)}" rel="noreferrer noopener">Написать в Telegram ↗</a>' if contact else ''
    pixel=options['theme']=='pixel'
    color='#f44b50' if pixel else '#70bbff'
    background='#101112' if pixel else '#111827'
    style='font-family:ui-monospace,monospace' if pixel else 'font-family:system-ui,sans-serif'
    return f'''<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="referrer" content="no-referrer"><title>{title}</title>
<style>*{{box-sizing:border-box}}body{{margin:0;background:{background};color:#eee;{style}}}main{{max-width:850px;margin:12vh auto;padding:32px}}.mark{{color:{color};font-size:40px;letter-spacing:6px}}small{{color:#999}}h1{{font-size:clamp(32px,7vw,64px);overflow-wrap:anywhere;font-weight:600}}p{{color:#aaa;line-height:1.7}}.button{{display:inline-block;margin-top:24px;padding:18px 24px;background:{color};color:#101112;text-decoration:none;font-weight:700}}.button:focus-visible{{outline:3px solid white;outline-offset:5px}}footer{{margin-top:80px;padding-top:20px;border-top:1px solid #333;color:#888;font-size:12px}}</style>
<main><div class="mark" aria-hidden="true">▪ ▪ ▪<br>▪ ▪ ▪</div><small>PERSONAL SPACE</small><h1>{title}</h1><p>На связи.</p>{button}<footer>Своя маленькая часть интернета.</footer></main></html>'''

@contextlib.contextmanager
def console_mode():
    """Use visible Unicode-aware line input, preserving the caller's tty mode."""
    if os.name!='posix' or not sys.stdin.isatty():
        yield;return
    import termios
    descriptor=sys.stdin.fileno()
    original=termios.tcgetattr(descriptor)
    settings=original.copy()
    settings[0]=(settings[0]|termios.ICRNL)&~(termios.IGNCR|termios.INLCR)
    # Linux IUTF8 is not exported by Python termios on Ubuntu 24.04.
    # It makes canonical Backspace erase a full character rather than one byte.
    if sys.platform.startswith('linux'):settings[0]|=0x4000
    settings[3]|=termios.ICANON|termios.ECHO|termios.ECHOE|termios.ECHOK
    termios.tcsetattr(descriptor,termios.TCSANOW,settings)
    try:yield
    finally:termios.tcsetattr(descriptor,termios.TCSANOW,original)


def ask(prompt,default=None,validate=None):
    hint=f' [Enter — {default}]' if default else (' [Enter — пропустить]' if default=='' else '')
    while True:
        try:
            start,reset=('\033['+colour_code('input')+'m','\033[0m') if painted() else ('','')
            try:
                with console_mode():value=input(prompt+hint+': '+start).strip()
            finally:
                if reset:sys.stdout.write(reset);sys.stdout.flush()
            # Some consoles use surrogateescape instead of raising on decode.
            # Reject those malformed bytes here before saving any user value.
            value.encode('utf-8')
        except EOFError:raise RuntimeError('Нужна интерактивная консоль. Открой терминал VPS и повтори команду.') from None
        except UnicodeError:
            print('  Не удалось прочитать ввод в UTF-8. Выбери кодировку UTF-8 в терминале и введи значение заново. Попробуй набрать его вручную вместо вставки.')
            continue
        if not value and default is not None:value=default
        try:return validate(value) if validate else value
        except ValueError as error:print('  '+red(str(error)))


def yes_no(value):
    value=value.lower()
    if value in ('да','yes','y'):return 'да'
    if value in ('нет','no','n'):return 'нет'
    raise ValueError('Введи да или нет (также можно yes или no). Enter выбирает ответ из подсказки.')


def menu(prompt,choices,default=None):
    def valid(value):
        if value not in choices:raise ValueError('Выбери пункт: '+', '.join(choices)+'.')
        return value
    return ask(prompt,default,valid)


def painted(stream=None):
    stream=stream or sys.stdout
    try:tty=stream.isatty()
    except (AttributeError,ValueError):tty=False
    return tty and 'NO_COLOR' not in os.environ and os.environ.get('TERM')!='dumb'


# Terminal 2.0 (the panel's design system): warm text, one red accent, soft green and amber.
# Each colour: exact RGB for truecolor terminals, then the nearest of 256, then the basic 16.
PALETTE={'accent':((240,68,62),203,'31'),'ok':((140,219,173),115,'32'),'warn':((227,176,90),179,'33'),
         'error':((240,68,62),203,'31'),'muted':((170,167,159),248,'90'),'input':((159,211,255),117,'36'),
         'text':((232,228,217),254,'37')}


def colour_code(name):
    rgb,index,basic=PALETTE[name]
    if os.environ.get('COLORTERM','').lower() in ('truecolor','24bit'):return '38;2;%d;%d;%d'%rgb
    if '256' in os.environ.get('TERM',''):return '38;5;'+str(index)
    return basic


def paint(code,text,stream=None):
    # Colour only a live terminal: logs, pipes and NO_COLOR get plain text.
    return '\033['+code+'m'+text+'\033[0m' if painted(stream) else text


def green(text):return paint(colour_code('ok'),text)
def red(text,stream=None):return paint(colour_code('error'),text,stream)
def yellow(text):return paint(colour_code('warn'),text)
def accent(text):return paint(colour_code('accent'),text)
def bold(text):return paint('1',text)
def dim(text):return paint(colour_code('muted'),text)


def heading(step,title):
    """'Шаг 1 из 3 · Адрес': the step in the accent colour, the title in bold."""
    print('\n'+accent(step)+(bold(' · '+title) if title else ''))


def choose(items,default=None,prompt='Выбор'):
    """A numbered menu, one item per line. items: (key, label) or (key, label, hint shown under it)."""
    for item in items:
        print('  '+bold(item[0])+'  '+item[1])
        if len(item)>2 and item[2]:print('     '+dim(item[2]))
    return menu(prompt,tuple(item[0] for item in items),default)


class Cancelled(Exception):
    """The person chose to leave before anything on the server was changed."""


BACKUP_NOTE='''Она лежит на этом же сервере без шифрования и содержит все ключи. Нужна, чтобы откатить этот сервер к прежнему состоянию; перед каждым обновлением такая копия делается сама.
Для переезда на другой сервер нужна зашифрованная копия .tar.gz.age: на Google Диске или здесь, в /var/lib/relay-backup/. Её делает панель («Резервные копии»), открывается она файлом relay-recovery-key.txt.'''


MONTHS=('января','февраля','марта','апреля','мая','июня','июля','августа','сентября','октября','ноября','декабря')


def human_date(value):
    """'2026-12-01T10:20:30Z' -> '1 декабря 2026'; anything else -> ''."""
    match=re.fullmatch(r'(\d{4})-(\d\d)-(\d\d)T\d\d:\d\d:\d\dZ',value or '')
    if not match or not 1<=int(match.group(2))<=12:return ''
    return str(int(match.group(3)))+' '+MONTHS[int(match.group(2))-1]+' '+match.group(1)


def version_text(version,date):
    return (version or 'версия неизвестна')+(' от '+human_date(date) if human_date(date) else '')


def suggested_domain(prefix,domain):
    labels=domain.split('.')
    return prefix+'.'+'.'.join(labels[1:] if len(labels)>2 else labels)


def flush_dns_cache():
    # systemd-resolved remembers "not found" for a while; a retry should ask the DNS servers again.
    with contextlib.suppress(OSError):subprocess.run(['resolvectl','flush-caches'],capture_output=True,timeout=10)


def valid_email(value):
    if value and not re.fullmatch(r'[A-Za-z0-9._+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}',value):
        raise ValueError('Нужен email вида name@example.com или Enter, чтобы пропустить.')
    return value


COMPONENTS=(('hy2_domain','Hysteria 2','VPN для телефона и компьютера','hysteria_install'),
            ('awg_domain','AmneziaWG 3.1','VPN, устойчивый к блокировкам','amnezia_install'),
            ('qwdtt_domain','qWDTT','VPN через звонки VK, для AutoTurn','qwdtt_install'),
            ('svalka_domain','СВАЛКА','синхронизация дел и напоминаний','svalka_install'),
            ('buferturn_domain','BuferTURN','общий буфер обмена, по желанию','buferturn_install'))
# Fields a component owns: removed together when it is left out at the check step.
OWNED={'hy2_domain':('hy2_domain','hy2_port'),'awg_domain':('awg_domain','awg_port'),'qwdtt_domain':('qwdtt_domain','qwdtt_port'),'svalka_domain':('svalka_domain',),'buferturn_domain':('buferturn_domain',)}


def domain_rule(options,field):
    """The same domain rules as the questions: Hysteria and СВАЛКА need names of their own."""
    def valid(value):
        value=domain_name(value)
        if field=='buferturn_domain':
            reserved=('domain','hy2_domain','awg_domain','qwdtt_domain','svalka_domain')
            if value in {options.get(key) for key in reserved}:
                raise ValueError('У BuferTURN должен быть отдельный HTTPS-домен.')
        elif value==options.get('buferturn_domain'):
            raise ValueError('Этот домен уже выбран для BuferTURN. Используй разные домены.')
        if field=='hy2_domain' and value in (options['domain'],options.get('svalka_domain')):
            raise ValueError('Для Hysteria нужен свой поддомен, например hy2.example.com.')
        if field=='svalka_domain' and value in (options['domain'],options.get('hy2_domain'),options.get('awg_domain')):
            raise ValueError('Для СВАЛКИ нужен свой поддомен, например sync.example.com.')
        return value
    return valid


def wrapped(text,indent='      '):
    import textwrap
    return '\n'.join(textwrap.wrap(text,width=78,initial_indent=indent,subsequent_indent=indent))


def verify_domains(options,fields,step):
    """The check step: every domain must point to this server. A failure explains itself and offers to
    check again, fix the domain or leave that component out, instead of ending the installer."""
    names={'domain':'панели и прокси'}|{field:name for field,name,hint,module in COMPONENTS}
    heading(step,'Проверка')
    while True:
        present=[field for field in fields if options.get(field)]
        if not present:return
        width=max(len(options[field]) for field in present)
        failed=[]
        for field in present:
            try:
                check_dns(options[field],options['ip'])
                print('  '+green('✓')+' '+options[field].ljust(width)+'  '+dim('указывает на этот сервер'))
            except RuntimeError as error:
                failed.append(field)
                print('  '+red('✗')+' '+options[field].ljust(width)+'  '+red('пока не готов'))
                print(wrapped(str(error)[:1].upper()+str(error)[1:]))
        if not failed:return
        optional=[field for field in failed if field!='domain']
        items=[('1','проверить снова'),('2','исправить домен')]
        if optional and len(optional)==len(failed):
            items.append(('3','ставить без '+', '.join(names[field] for field in optional)))
        items.append(('0','выйти'))
        print('\n  '+'   '.join(bold(key)+' — '+label for key,label in items))
        choice=menu('Выбор',tuple(key for key,label in items),'1')
        if choice=='0':raise Cancelled()
        if choice=='2':
            for field in failed:
                options[field]=ask('  Домен для '+names[field]+' (сейчас '+options[field]+')',options[field],domain_rule(options,field))
        elif choice=='3':
            for field in optional:
                for key in OWNED[field]:options.pop(key,None)
                print('  '+yellow(names[field]+' не будет установлена.')+' Добавить позже: relay-panel menu → «Добавить».')
        else:flush_dns_cache()
        print()


def new_options():
    heading('Шаг 1 из 3','Адрес')
    domain=ask('  Домен панели и прокси (например tg.example.com, без https://)',validate=domain_name)
    detected=public_ipv4()
    def valid_ip(value):
        try:
            if ipaddress.IPv4Address(value).is_global:return value
        except ValueError:pass
        raise ValueError('Нужен публичный IPv4 этого сервера из кабинета хостинга, например 203.0.113.10.')
    print(dim('  Ниже IP этого сервера. Сверь его с кабинетом хостинга; если совпадает, нажми Enter.'))
    address=ask('  IP этого сервера',detected or None,valid_ip)
    email=ask('  Email для HTTPS-сертификата (необязательно)','',valid_email)
    # The stub page is the same for everyone; it can be edited later in /srv/relay-site/index.html.
    options=site_options('Свои люди','','pixel')
    options.update(domain=domain,ip=address,email=email,phase='preparing')
    heading('Шаг 2 из 3','Что поставить кроме Telegram')
    optional_protocols(options)
    verify_domains(options,['domain']+[item[0] for item in COMPONENTS],'Шаг 3 из 3')
    return options


def missing_components(options):
    from buferturn_install import installed as buferturn_installed
    return [item for item in COMPONENTS if not options.get(item[0])
            and (item[0]!='buferturn_domain' or not buferturn_installed())]


def optional_protocols(options, *, separate_buferturn=False):
    """Pick the components to add from a numbered list, then ask only their details. Returns the added fields."""
    missing=missing_components(options)
    if not missing:return []
    for number,(field,name,hint,module) in enumerate(missing,1):print('  '+bold(str(number))+'  '+name.ljust(15)+dim(hint))
    def valid(value):
        numbers=value.replace(',',' ').split()
        if not all(n.isascii() and n.isdecimal() and 1<=int(n)<=len(missing) for n in numbers):
            raise ValueError('Введи номера из списка через пробел, например 1 2, или нажми Enter.')
        result=sorted({int(n) for n in numbers})
        if separate_buferturn and len(result)>1 and any(missing[n-1][0]=='buferturn_domain' for n in result):
            raise ValueError('На рабочей панели добавляй BuferTURN отдельно от остальных компонентов.')
        return result
    picked=ask('  Номера через пробел, можно добавить и позже','',valid)
    added=[]
    for number in picked:
        field,name,hint,module=missing[number-1]
        __import__(module).ask_options(sys.modules[__name__],options)
        added.append(field)
    return added


def download(url,path,checksum=None):
    error=None
    for attempt in range(3):
        try:
            if url in ('https://core.telegram.org/getProxySecret','https://core.telegram.org/getProxyConfig'):
                from panel.cascade_fetch import fetch_telegram
                P(path).write_bytes(fetch_telegram(url))
            else:
                request=urllib.request.Request(url,headers={'User-Agent':'RelayPanelInstaller/'+VERSION})
                with urllib.request.urlopen(request,timeout=40) as response,open(path,'wb') as output:shutil.copyfileobj(response,output)
            if checksum and hashlib.sha256(P(path).read_bytes()).hexdigest()!=checksum:
                raise RuntimeError('Контрольная сумма исходников не совпала. Архив не будет запущен.')
            return
        except (OSError,RuntimeError,subprocess.SubprocessError) as caught:
            error=caught
            if isinstance(caught,RuntimeError):break
            time.sleep(attempt+1)
    raise RuntimeError(f'Не удалось скачать {url.split("/")[2]}. Проверь интернет на VPS. {error}') from None

def extract(archive,destination):
    destination=P(destination);destination.mkdir(parents=True,exist_ok=True)
    with tarfile.open(archive) as source:
        for item in source.getmembers():
            parts=P(item.name).parts
            if item.name.startswith('/') or '..' in parts or not(item.isdir() or item.isfile()):raise RuntimeError('Небезопасный путь в исходниках.')
        # Only directories and regular relative files were accepted above.
        source.extractall(destination)
    directories=list(destination.iterdir())
    if len(directories)!=1 or not directories[0].is_dir():raise RuntimeError('Неожиданный формат исходников.')
    return directories[0]

def run(*args,cwd=None,env=None):
    LOG.parent.mkdir(parents=True,exist_ok=True)
    descriptor=os.open(LOG,os.O_WRONLY|os.O_APPEND|os.O_CREAT,0o600)
    with os.fdopen(descriptor,'ab') as output:
        result=subprocess.run(args,cwd=cwd,env=env,stdout=output,stderr=subprocess.STDOUT)
    if result.returncode:raise RuntimeError(f'Не выполнено: {args[0]} (код {result.returncode}). Подробности: {LOG}')

def write(path,text,mode=0o644,user='root',group='root'):
    import pwd,grp
    path=P(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name(path.name+'.new')
    with open(temp,'w',encoding='utf-8') as file:
        file.write(text);file.flush();os.fsync(file.fileno())
    os.chown(temp,pwd.getpwnam(user).pw_uid,grp.getgrnam(group).gr_gid);temp.chmod(mode);temp.replace(path)

def json_write(path,value,**kwargs):write(path,json.dumps(value,ensure_ascii=False,indent=2)+'\n',**kwargs)

def directory(path,user='root',group='root',mode=0o755):
    import pwd,grp
    path=P(path);path.mkdir(parents=True,exist_ok=True);os.chown(path,pwd.getpwnam(user).pw_uid,grp.getgrnam(group).gr_gid);path.chmod(mode)

def public_ipv4():
    for url in ('https://api.ipify.org','https://icanhazip.com'):
        try:
            with urllib.request.urlopen(url,timeout=8) as response:value=response.read(128).decode().strip()
            if ipaddress.IPv4Address(value).is_global:return value
        except (OSError,ValueError):pass
    return ''

def check_dns(domain,address):
    try:
        records=socket.getaddrinfo(domain,443,type=socket.SOCK_STREAM)
    except socket.gaierror:raise RuntimeError('домен пока не найден. Добавь у регистратора домена запись типа A со значением '+address+' и подожди: обычно это занимает от пары минут до часа.') from None
    v4={item[4][0] for item in records if item[0]==socket.AF_INET}
    v6={item[4][0] for item in records if item[0]==socket.AF_INET6}
    if v4!={address}:raise RuntimeError('домен указывает на '+(', '.join(sorted(v4)) or 'другой адрес')+', а должен только на '+address+'. Исправь запись типа A у регистратора домена. В Cloudflare выключи проксирование (серое облако, «DNS only»).')
    if v6:raise RuntimeError('у домена есть запись AAAA (IPv6). Установщик работает только через IPv4: удали AAAA у этого домена и проверь снова.')


def check_udp_port(port):
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as probe:
        try:probe.bind(('0.0.0.0',port))
        except OSError:raise ValueError('UDP-порт уже занят. Выбери другой порт.') from None


def check_tcp_port(port):
    for family,address in ((socket.AF_INET,'0.0.0.0'),(socket.AF_INET6,'::')):
        try:
            with socket.socket(family,socket.SOCK_STREAM) as sock:
                # Closed connections in TIME_WAIT are not a running service.
                sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
                if family==socket.AF_INET6:sock.setsockopt(socket.IPPROTO_IPV6,socket.IPV6_V6ONLY,1)
                sock.bind((address,port))
        except OSError as error:
            if error.errno in (97,99):continue
            raise RuntimeError(f'Порт {port} уже занят. Нужен чистый VPS; чужие службы не будут остановлены.') from None

def preflight(existing,clean=True):
    """System requirements; with clean=True a fresh server must also have no foreign configuration or busy ports."""
    if os.name!='posix' or os.geteuid()!=0:raise RuntimeError('Запусти в консоли VPS под root: сначала sudo -i, затем команду установки.')
    release=dict(line.split('=',1) for line in P('/etc/os-release').read_text().splitlines() if '=' in line)
    if release.get('ID','').strip('"')!='ubuntu' or release.get('VERSION_ID','').strip('"')!='24.04':raise RuntimeError('Эта версия поддерживает только Ubuntu 24.04 LTS. Нужен отдельный чистый VPS.')
    if platform.machine()!='x86_64':raise RuntimeError('Нужен VPS amd64/x86_64. ARM пока не поддерживается.')
    if not P('/run/systemd/system').exists():raise RuntimeError('Нужен VPS с systemd; обычный Docker-контейнер не подходит.')
    if shutil.disk_usage('/').free<2*1024**3:raise RuntimeError('Для сборки нужно хотя бы 2 ГБ свободного места.')
    total=int(re.search(r'MemTotal:\s+(\d+)',P('/proc/meminfo').read_text()).group(1))
    if total<900000:raise RuntimeError('Нужно минимум 1 ГБ RAM; рекомендуется 2 ГБ.')
    if not existing and clean:
        if P('/etc/relay-cascade/exit.json').exists():raise RuntimeError('Этот VPS уже настроен как выходной узел. Основная панель ставится на другой сервер.')
        for path in ('/etc/caddy/Caddyfile','/etc/tproxy-server','/etc/mtproxy','/opt/MTProxy','/var/lib/relay-panel'):
            if P(path).exists():raise RuntimeError('Найдена существующая конфигурация '+path+'. Установщик предназначен для чистого VPS и не будет её перезаписывать.')
        for port in (80,443,2398,8888,8080,8081,8082):
            check_tcp_port(port)

def packages(extra=()):
    env={**os.environ,'DEBIAN_FRONTEND':'noninteractive'}
    run('apt-get','update',env=env)
    run('apt-get','-o','Dpkg::Options::=--force-confold','install','-y','--no-install-recommends','ca-certificates','openssl','curl','build-essential','golang-go','libssl-dev','zlib1g-dev','nftables','kmod','iproute2','iputils-ping','wireguard-tools','conntrack','patch','caddy','python3-flask','python3-qrcode','python3-pil','gunicorn','python3-yaml','age','rclone',*extra,env=env)

def users():
    import pwd
    for name,home in [('relayadmin','/var/lib/relay-panel'),('tproxy','/nonexistent'),('mtproxy','/nonexistent'),('hysteria','/var/lib/hysteria')]:
        try:pwd.getpwnam(name)
        except KeyError:run('useradd','--system','--home-dir',home,'--shell','/usr/sbin/nologin',name)

def build(source,work):
    archive=work/'relay.tar.gz';download(f'https://codeload.github.com/telegramdesktop/tproxy-server/tar.gz/{RELAY_COMMIT}',archive,RELAY_SHA256)
    relay=extract(archive,work/'relay')
    run('patch','--batch','--forward','-p1','-i',str(source/'relay/accounting.patch'),cwd=relay)
    for name in ('accounting.go','accounting_test.go','shared_profile_test.go'):shutil.copyfile(source/'relay'/name,relay/'internal/session'/name)
    run('gofmt','-w','internal/session/accounting.go','internal/session/accounting_test.go','internal/session/manager.go','internal/session/session.go','internal/server/server.go',cwd=relay)
    run('go','test','./...',cwd=relay)
    run('go','build','-trimpath','-o',str(work/'tproxy-server'),'./cmd/tproxy-server',cwd=relay)
    archive=work/'mtproxy.tar.gz';download(f'https://codeload.github.com/TelegramMessenger/MTProxy/tar.gz/{MTPROXY_COMMIT}',archive,MTPROXY_SHA256)
    mtproxy=extract(archive,work/'mtproxy')
    run('make','-j2',cwd=mtproxy)
    run('/usr/bin/python3',str(source/'tests/test_panel.py'))
    return work/'tproxy-server',mtproxy

def configure_conntrack():
    # The module must exist before systemd-sysctl runs, including on cold boots.
    directory('/etc/modules-load.d')
    write('/etc/modules-load.d/relay-conntrack.conf','nf_conntrack\n')
    run('modprobe','nf_conntrack')
    current=int(subprocess.check_output(['sysctl','-n','net.netfilter.nf_conntrack_max'],text=True).strip())
    limit=max(current,262144)
    directory('/etc/sysctl.d')
    path='/etc/sysctl.d/90-relay-conntrack.conf'
    write(path,f'net.netfilter.nf_conntrack_max = {limit}\n')
    run('sysctl','-p',path)


TELEGRAM_INPUTS = (
    ('proxy-secret', 'https://core.telegram.org/getProxySecret'),
    ('proxy-multi.conf', 'https://core.telegram.org/getProxyConfig'),
)


def prepare_telegram_inputs():
    """Fetch both official inputs. No cache, alternate URL, or write to /etc."""
    pair = {}
    with tempfile.TemporaryDirectory(prefix='relay-telegram-inputs-') as tmp:
        for name, url in TELEGRAM_INPUTS:
            path = P(tmp) / name
            download(url, path)  # Existing HTTPS/cascade routing, retries and limits.
            data = path.read_bytes()
            if ((name == 'proxy-secret' and len(data) != 128) or
                (name == 'proxy-multi.conf' and not (100 <= len(data) < 1048576
                 and b'default ' in data and b'proxy_for ' in data))):
                raise RuntimeError('Telegram отдал неверный формат конфигурации.')
            pair[name] = data
    return pair


def install_telegram_inputs(pair, directory):
    """Prepare both replacements before either rename; restore on partial I/O failure."""
    directory = P(directory)
    with tempfile.TemporaryDirectory(prefix='.relay-pair-', dir=directory) as tmp:
        stage = P(tmp)
        for name, _ in TELEGRAM_INPUTS:
            previous = directory / name
            target = stage / name
            with target.open('xb') as f:
                f.write(pair[name])
                f.flush()
                os.fsync(f.fileno())
            shutil.chown(target, 'root', 'mtproxy')
            target.chmod(0o640)
            try:
                mode = previous.lstat().st_mode
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(mode):
                raise RuntimeError('Недопустимый тип установленного файла MTProxy.')
            # Same-filesystem hard link preserves exact contents, owner and mode.
            os.link(previous, stage / (name + '.previous'))
        try:
            for name, _ in TELEGRAM_INPUTS:
                os.replace(stage / name, directory / name)
        except (OSError, KeyboardInterrupt):
            for name, _ in TELEGRAM_INPUTS:
                if not (stage / name).exists():  # its rename succeeded
                    previous = stage / (name + '.previous')
                    if previous.exists():
                        os.replace(previous, directory / name)
                    else:
                        (directory / name).unlink(missing_ok=True)
            raise


def install_files(source,options,work,candidate,mtproxy,telegram_inputs=None):
    from cascade_install import install_entry
    # A prepared tunnel can bootstrap Telegram config on a filtered RU network.
    if P('/etc/relay-cascade/state.json').exists():
        from cascade_control import Controller as Cascade
        cascade=Cascade();cascade.apply(cascade.read())
    # Fresh installs may first have to bootstrap their prepared entry tunnel.
    # Updates pass the validated in-memory pair obtained before any service stop.
    if telegram_inputs is None:
        telegram_inputs = prepare_telegram_inputs()
    directory(BASE);directory(BASE/'releases')
    release=BASE/'releases'/(VERSION+'-'+str(int(time.time())))
    shutil.copytree(source,release,ignore=shutil.ignore_patterns('.git','__pycache__','*.pyc'))
    for folder,dirs,files in os.walk(release):
        P(folder).chmod(0o755)
        for name in files:(P(folder)/name).chmod(0o644)
    directory('/etc/relay-panel',mode=0o700)
    directory('/var/lib/relay-panel','relayadmin','relayadmin',0o700)
    directory('/var/lib/tproxy-accounting','tproxy','relayadmin',0o2750)
    directory('/etc/tproxy-server','root','tproxy',0o750)
    directory('/etc/mtproxy','root','mtproxy',0o750)
    directory('/srv/relay-site')
    if not P('/etc/relay-panel/users.json').exists():
        state={'host':options['domain'],'paused':False,'users':[{'id':'default','name':'Мой ключ','group':'Личное','secret':secrets.token_hex(16),'enabled':True,'created':int(time.time())}],'events':[]}
        json_write('/etc/relay-panel/users.json',state,mode=0o600)
    if not P('/var/lib/relay-panel/auth.json').exists():
        code=secrets.token_urlsafe(24)
        json_write('/var/lib/relay-panel/auth.json',{'host':options['domain'],'session_key':secrets.token_hex(32),'setup_hash':hashlib.sha256(code.encode()).hexdigest(),'setup_expires':int(time.time())+86400},mode=0o600,user='relayadmin',group='relayadmin')
        write('/etc/relay-panel/setup-code',code+'\n',mode=0o600)
    state=json.loads(P('/etc/relay-panel/users.json').read_text())
    active=active_users(state)
    profiles=[dict(name=u['id'],secret=u['secret'],backend='127.0.0.1:2398',carrier_mode='https') for u in active]
    if not profiles:profiles=[dict(name='suspended',secret=secrets.token_hex(16),backend='127.0.0.1:2398')]
    json_write('/etc/tproxy-server/profiles.json',{'profiles':profiles},mode=0o400,group='tproxy')
    json_write('/etc/mtproxy/managed-secrets.json',{'secrets':[p['secret'] for p in profiles],'enabled':bool(active)},mode=0o640,group='mtproxy')
    key=P('/etc/tproxy-server/token.key')
    if not key.exists():
        key.write_bytes(secrets.token_bytes(32));shutil.chown(key,'tproxy','tproxy');key.chmod(0o400)
    elif len(key.read_bytes())!=32:raise RuntimeError('Повреждён ключ релея. Он не будет перезаписан.')
    json_write('/etc/tproxy-server/config.json',dict(public_hostname=options['domain'],base_path='',listen='127.0.0.1:8080',admin_listen='127.0.0.1:8081',public_dir='/srv/relay-site',static_routes='exact',profiles_file='/run/credentials/tproxy-server.service/profiles.json'),mode=0o640,group='tproxy')
    write('/etc/tproxy-server/firewall.nft',FIREWALL)
    configure_conntrack()
    if not P('/srv/relay-site/index.html').exists():write('/srv/relay-site/index.html',render_site(options))
    route=json.loads(subprocess.check_output(['ip','-j','-4','route','get','149.154.175.50']))[0]
    local=route.get('prefsrc') or route.get('src')
    if not local:raise RuntimeError('Не удалось определить исходящий IPv4 сервера.')
    nat=f'--nat-info {ipaddress.IPv4Address(local)}:{options["ip"]}' if local!=options['ip'] else ''
    write('/etc/mtproxy/mtproxy.env',f'MTPROXY_WORKERS=1\nMTPROXY_MAX_CONNECTIONS=4096\nMTPROXY_NAT_ARGS="{nat}"\n',mode=0o640,group='mtproxy')
    # Both old binaries must be stopped before replacing their files/directories.
    # A previous-version refresh job can rewrite the config and restart MTProxy.
    # Quiesce its timer/service before touching either input, also on legacy 0.8.
    for unit in ('relay-refresh.timer', 'relay-refresh.service', 'mtproxy.service', 'tproxy-server.service'):
        if P('/etc/systemd/system', unit).exists():run('systemctl','stop',unit)
    install_telegram_inputs(telegram_inputs, P('/etc/mtproxy'))
    target=P('/opt/MTProxy')
    if target.exists():shutil.move(str(target),str(work/'previous-mtproxy'))
    shutil.copytree(mtproxy,target)
    for folder,dirs,files in os.walk(target):
        P(folder).chmod(0o755)
        for name in files:(P(folder)/name).chmod(0o644)
    (target/'objs/bin/mtproto-proxy').chmod(0o755)
    shutil.copyfile(candidate,'/usr/local/bin/tproxy-server.new');P('/usr/local/bin/tproxy-server.new').chmod(0o755);os.replace('/usr/local/bin/tproxy-server.new','/usr/local/bin/tproxy-server')
    current=BASE/'current';new=BASE/'next';new.unlink(missing_ok=True);new.symlink_to(release,target_is_directory=True);new.replace(current)
    for name,contents in units().items():write(P('/etc/systemd/system')/name,contents)
    write('/usr/local/sbin/relay-panel','#!/bin/sh\nexec /usr/bin/python3 /opt/relay-panel/current/manage.py "$@"\n',mode=0o755)
    from backup_install import install as install_backup
    from hysteria_install import install as install_hysteria,caddy as hy2_caddy
    install_backup(sys.modules[__name__])
    install_hysteria(sys.modules[__name__],options,work)
    from amnezia_install import install as install_amnezia
    install_amnezia(sys.modules[__name__],options,work)
    from qwdtt_install import install as install_qwdtt
    install_qwdtt(sys.modules[__name__],options,work)
    from svalka_install import install as install_svalka,caddy as svalka_caddy
    install_svalka(sys.modules[__name__],options,work,source)
    install_entry(sys.modules[__name__])
    import caddy_sites
    managed=[options['domain'],options.get('hy2_domain'),options.get('svalka_domain')]
    kept=caddy_sites.preserve(sys.modules[__name__],managed)
    # A failed update restores the old Caddyfile, which still defines these sites: forget the copy then.
    if kept:PRESERVED.append(kept)
    write('/etc/caddy/Caddyfile',caddyfile(options['domain'],options['email'])+(hy2_caddy(options['hy2_domain']) if options.get('hy2_domain') else '')+(svalka_caddy(options['svalka_domain']) if options.get('svalka_domain') else '')+caddy_sites.includes())
    run('caddy','validate','--config','/etc/caddy/Caddyfile','--adapter','caddyfile')
    run('/usr/local/bin/tproxy-server','-config','/etc/tproxy-server/config.json','-profiles-file','/etc/tproxy-server/profiles.json','-check')
    run('systemd-analyze','verify',*[str(P('/etc/systemd/system')/name) for name in units()])

def restart_cascade(attempts=4,pause=3):
    # The proxies are bound to relay-cascade: give its AWG engine a few seconds instead of failing the update
    # (and stopping every client protocol) on a first start that systemd would retry anyway.
    for attempt in range(attempts):
        try:return run('systemctl','restart','relay-cascade')
        except RuntimeError:
            if attempt==attempts-1:raise
            time.sleep(pause)
            run('systemctl','reset-failed','relay-cascade')


def activate(standby=False):
    run('systemctl','daemon-reload')
    run('systemctl','enable','relay-cascade','relay-monitor')
    run('systemctl','restart','relay-monitor')
    restart_cascade()
    run('systemctl','enable','--now','relay-update-check.timer')
    run('systemctl','enable','--now','tproxy-firewall')
    run('systemctl','enable','mtproxy','tproxy-server','relay-helper','relay-panel','relay-refresh.timer')
    run('systemctl','reset-failed','mtproxy','tproxy-server','relay-helper','relay-panel')
    run('systemctl','restart',*(['relay-helper','relay-panel'] if standby else ['mtproxy','tproxy-server','relay-helper','relay-panel']))
    if not standby:run('systemctl','start','relay-refresh.timer')
    run('systemctl','enable','--now','caddy')
    run('systemctl','restart','caddy')
    run('systemctl','enable','--now','relay-backup')
    from hysteria_install import activate as activate_hysteria
    activate_hysteria(sys.modules[__name__],json.loads(STATE.read_text()),standby=standby)
    from amnezia_install import activate as activate_amnezia
    activate_amnezia(sys.modules[__name__],json.loads(STATE.read_text()),standby=standby)
    from qwdtt_install import activate as activate_qwdtt
    activate_qwdtt(sys.modules[__name__],json.loads(STATE.read_text()),standby=standby)
    from svalka_install import activate as activate_svalka
    activate_svalka(sys.modules[__name__],json.loads(STATE.read_text()),standby=standby)

def health(domain,public=True):
    state=json.loads((STATE.parent/'users.json').read_text())
    for _ in range(25):
        try:
            with urllib.request.urlopen(health_url(state),timeout=3) as result:assert result.status==200
            request=urllib.request.Request('http://127.0.0.1:8082/control/',headers={'Host':domain})
            with urllib.request.urlopen(request,timeout=3) as result:assert result.status==200
            break
        except (OSError,AssertionError):time.sleep(1)
    else:raise RuntimeError('Службы не стали готовы. Выполни relay-panel status; журнал: '+str(LOG))
    if public:
        for _ in range(24):
            try:
                with urllib.request.urlopen('https://'+domain+'/control/',timeout=6) as result:
                    if result.status==200:return
            except OSError:pass
            time.sleep(2)
        raise RuntimeError('Службы запущены, но сайт по HTTPS пока не открывается. Проверь, что домен указывает на этот сервер и у хостера открыты входящие TCP 80 и 443. Потом запусти relay-panel menu и выбери «Проверить». Ключи сохранены.')

class Steps:
    """Numbered progress lines; a finished step gets a check mark and its duration."""
    def __init__(self,names,report=None):self.report=report;self.names=list(names);self.index=0;self.started=None
    def next(self):
        self.done();self.index+=1;self.started=time.monotonic()
        if self.report:self.report(self.index+2)
        print('\n'+accent('['+str(self.index)+'/'+str(len(self.names))+']')+' '+bold(self.names[self.index-1]+'…'),flush=True)
    def done(self):
        if self.started is None:return
        seconds=int(time.monotonic()-self.started);self.started=None
        print('  '+green('✓ готово')+' за '+(str(seconds//60)+' мин '+str(seconds%60)+' с' if seconds>=60 else str(seconds)+' с'),flush=True)


def component_names(options):
    return [name for field,name,hint,module in COMPONENTS if options.get(field)]


def joined(names):
    return names[0] if len(names)==1 else ', '.join(names[:-1])+' и '+names[-1]


def summary(options,existing=None):
    """Everything that will be on the server, with the ports the hosting firewall must let through."""
    rows=[('Панель','https://'+options['domain']+'/control/',None),('Telegram WEB',options['domain'],None)]
    if options.get('hy2_domain'):rows.append(('Hysteria 2',options['hy2_domain']+', UDP-порт '+str(options['hy2_port']),'hy2_domain'))
    if options.get('awg_domain'):rows.append(('AmneziaWG',options['awg_domain']+', UDP-порт '+str(options['awg_port']),'awg_domain'))
    if options.get('qwdtt_domain'):rows.append(('qWDTT',options['qwdtt_domain']+', порт '+str(options['qwdtt_port'])+' UDP и TCP','qwdtt_domain'))
    if options.get('svalka_domain'):rows.append(('СВАЛКА',options['svalka_domain'],'svalka_domain'))
    if options.get('buferturn_domain'):rows.append(('BuferTURN','https://'+options['buferturn_domain'],'buferturn_domain'))
    for label,value,field in rows:
        added=existing is not None and field and not existing.get(field)
        print('  '+dim(label.ljust(14))+value+(yellow('   ← добавится') if added else ''))
    udp=[str(options[key]) for key in ('hy2_port','awg_port','qwdtt_port') if options.get(key)]
    tcp=['80','443']+([str(options['qwdtt_port'])] if options.get('qwdtt_port') else [])
    print('\n  У хостера должны быть открыты входящие: TCP '+', '.join(tcp)+(' · UDP '+', '.join(udp) if udp else ''))


def fresh_menu(guards,args):
    """Returns True to install; False when the person left or another mode already ran."""
    while True:
        print(bold('Панель на этом сервере не установлена. Что делаем?')+'\n')
        choice=choose([('1','Установить панель на этот сервер'),
                       ('2','Перенести сюда панель со старого сервера','нужны архив .tar.gz.age с Google Диска и файл relay-recovery-key.txt'),
                       ('9','Особые режимы','выходной узел каскада, туннель до установки'),
                       ('0','Выйти')],'1')
        if choice=='0':return False
        if choice=='1':return True
        if choice=='2':
            guards.close()
            from recovery_wizard import run_wizard
            run_wizard(args.source.resolve(),args.revision,setup=sys.modules[__name__]);return False
        print('\n'+bold('Особые режимы')+'\n')
        special=choose([('1','Выходной узел каскада','зарубежный сервер без панели, через него выходит трафик основного сервера'),
                        ('2','Подготовить туннель до установки','если с этого сервера не открывается Telegram; потом обычная установка'),
                        ('0','Назад')],'0')
        if special=='0':print();continue
        guards.close()
        if special=='1':
            from cascade_install import install_exit
            install_exit(sys.modules[__name__],args.source.resolve())
        else:
            from cascade_install import prepare_entry
            prepare_entry(sys.modules[__name__])
        return False


def update_state(existing,args):
    """'same', 'newer' or 'unknown' (a local run has no published revision to compare)."""
    if args.revision in ('','local'):return 'unknown'
    return 'same' if existing.get('revision')==args.revision else 'newer'


def print_versions(existing,args,note=''):
    print('Сервер:      '+existing['domain'])
    print('Установлено: '+version_text(existing.get('version'),existing.get('revision_date')))
    print('Доступно:    '+version_text(VERSION,args.revision_date)+note)


def version_note(state):
    return {'same':green(' · это последняя версия'),'newer':yellow(' · есть обновление')}.get(state,'')


def existing_menu(existing,args):
    state=update_state(existing,args)
    phase=existing.get('phase')
    print_versions(existing,args,version_note(state))
    if phase=='https-pending':print(yellow('Установка почти закончена: осталось, чтобы заработал HTTPS. Выбери «Проверить».'))
    elif phase!='complete':print(yellow('Прошлая установка не закончилась. Выбери «Продолжить установку».'))
    print()
    first='Продолжить установку' if phase not in ('complete','https-pending') else 'Переустановить эту же версию' if state=='same' else 'Обновить'
    items=[('1',first,'ключи, пароль и статистика сохранятся'),('2','Проверить, что всё работает'),
           ('3','Сделать копию для отката на этом сервере','без шифрования, для переезда не подходит')]
    missing=missing_components(existing)
    if missing:items.append(('4','Добавить: '+', '.join(item[1] for item in missing)))
    items.append(('0','Выйти'))
    default='2' if phase=='https-pending' or (state=='same' and phase=='complete') else '1'
    return choose(items,default)


def add_buferturn(existing,args,options=None):
    if not existing or existing.get('phase')!='complete':
        raise RuntimeError('Сначала нужна успешно установленная панель.')
    from buferturn_install import ask_options, install
    if options is None:
        options=dict(existing)
        ask_options(sys.modules[__name__],options)
        verify_domains(options,['buferturn_domain'],'Проверка BuferTURN')
    if not options.get('buferturn_domain'):
        print('BuferTURN не добавлен.')
        return
    print('  BuferTURN: https://'+options['buferturn_domain']+' · отдельная служба; VPN и СВАЛКА без перезапуска.')
    if ask('Добавить BuferTURN? да / нет','нет',yes_no)!='да':
        raise Cancelled()
    install(sys.modules[__name__],args.source.resolve(),options['buferturn_domain'],existing['ip'],existing['domain'])


def main():
    parser=argparse.ArgumentParser(description=BRAND+': установка, обновление и обслуживание')
    parser.add_argument('--source',type=P,default=P(__file__).resolve().parent)
    parser.add_argument('--revision',default='local')
    parser.add_argument('--revision-date',default='',help='Дата публикации этой версии (ISO 8601, UTC)')
    modes=parser.add_mutually_exclusive_group()
    modes.add_argument('--update',action='store_true',help='Сразу обновить установленную панель, без меню')
    modes.add_argument('--add-buferturn',action='store_true',help='Добавить только BuferTURN к совместимой панели')
    modes.add_argument('--recover',action='store_true',help='Открыть мастер восстановления из зашифрованной копии')
    modes.add_argument('--exit-node',action='store_true',help='Установить только зарубежный выходной узел каскада')
    modes.add_argument('--prepare-cascade',action='store_true',help='Подготовить туннель до установки, если Telegram недоступен из RU')
    parser.add_argument('--signed-target',help=argparse.SUPPRESS)
    args=parser.parse_args()
    if args.signed_target is not None:
        if not args.update or args.signed_target != 'v'+VERSION or not STATE.exists():
            raise RuntimeError('Версия установщика не совпадает с релизом.')
    if not human_date(args.revision_date):args.revision_date=''
    os.umask(0o077)
    if P('/etc/relay-cascade/exit.json').exists() and not STATE.exists() and not (args.prepare_cascade or args.add_buferturn or args.recover):
        from cascade_install import exit_menu
        exit_menu(sys.modules[__name__],args.source.resolve(),args.update)
        return
    if args.prepare_cascade:
        from cascade_install import prepare_entry
        prepare_entry(sys.modules[__name__]);return
    if args.exit_node:
        from cascade_install import install_exit
        install_exit(sys.modules[__name__],args.source.resolve());return
    existing=json.loads(STATE.read_text()) if STATE.exists() else None
    from recovery_wizard import pending, run_wizard
    if (args.add_buferturn or args.signed_target) and pending():
        raise RuntimeError('Сначала заверши восстановление панели.')
    if args.recover or pending():
        run_wizard(args.source.resolve(),args.revision,setup=sys.modules[__name__]);return
    if args.update and not existing:raise RuntimeError('На этом сервере панель ещё не установлена. Для установки запусти команду из README.')
    # A busy server may still become a cascade exit or a recovery target: the clean-server
    # check belongs to the panel installation itself, after the person chose it.
    preflight(existing,clean=False)
    sys.path.insert(0,str(P(__file__).parent/'panel'))
    from migration_state import blocked, mutation
    if blocked():raise RuntimeError('Сервер остановлен для переезда, поэтому обновление не запустится. Вернуть его в работу: relay-panel migration resume. Состояние: relay-panel migration status.')
    with contextlib.ExitStack() as guards:
        from migration_state import exclusive
        migration_guard = guards.enter_context(contextlib.ExitStack())
        migration_guard.enter_context(exclusive() if args.signed_target else mutation())
        import fcntl
        lock=guards.enter_context(open_install_lock())
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise RuntimeError('Установщик уже запущен в другом окне. Дождись, пока он закончит.') from None
        print('\n'+bold('AutoTURN')+accent(' relay')+dim(' · установщик · '+version_text(VERSION,args.revision_date))+'\n')
        if args.signed_target:
            from updater import version, progress
            existing=json.loads(STATE.read_bytes())
            if version(args.signed_target)<=version('v'+existing['version']):
                raise RuntimeError('Эта версия уже установлена или устарела.')
        if args.add_buferturn:
            add_buferturn(existing,args)
            return
        mode='install'
        if existing:
            if args.update:
                print_versions(existing,args,version_note(update_state(existing,args)))
                if update_state(existing,args)=='same' and existing.get('phase')=='complete':
                    print('\n'+green('Уже установлена последняя версия, обновлять нечего.')+' Переустановить её: relay-panel menu → 1.');return
                choice='1'
            else:choice=existing_menu(existing,args)
            if choice=='0':return
            from manage import backup,show_access
            if choice=='3':
                path=backup()
                print('\n'+green('✓ Копия для отката сохранена: ')+str(path))
                print(BACKUP_NOTE)
                return
            if choice=='2':
                print('Проверяю службы и HTTPS…')
                health(existing['domain']);existing['phase']='complete';json_write(STATE,existing,mode=0o600)
                print(green('✓ Службы работают, панель открывается по HTTPS.')+'\n');show_access();return
            options=dict(existing)
            if choice=='4':
                mode='add'
                heading('Шаг 1 из 2','Что добавить')
                added=optional_protocols(options,separate_buferturn=True)
                if added:verify_domains(options,added,'Шаг 2 из 2')
                if not any(options.get(field) for field in added):print('Ничего не добавлено.');return
                if added==['buferturn_domain']:
                    add_buferturn(existing,args,options)
                    return
            else:mode='update'
        else:
            if not fresh_menu(guards,args):return
            preflight(None)
            options=new_options()
        print('\n'+bold({'install':'Всё готово к установке','update':'Всё готово к обновлению','add':'Всё готово к добавлению'}[mode])+'\n')
        summary(options,existing)
        if existing:print('  Ключи, пароль, 2FA и статистика сохранятся. Перед обновлением делается копия; если что-то пойдёт не так, прежняя версия вернётся сама.')
        if mode=='add' and update_state(existing,args)=='newer':print('  Заодно панель обновится до версии '+version_text(VERSION,args.revision_date)+'.')
        print('  Это займёт несколько минут. Не закрывай консоль до конца.')
        if not args.signed_target and ask('\nНачать? да / нет','нет',yes_no)!='да':print('Отменено. На сервере ничего не изменено.');return
        # On an existing node, use its running, configured route. Do NOT reapply
        # networking or go direct merely to make a preflight succeed. A failed
        # upstream check leaves the old panel/traffic and its files untouched.
        telegram_inputs = None
        if existing:
            try:
                telegram_inputs = prepare_telegram_inputs()
            except (OSError, ValueError, RuntimeError) as error:
                raise RuntimeError('Не удалось подготовить официальные файлы Telegram до обновления. '
                                   'Службы не остановлены. Проверьте доступ через текущий маршрут '
                                   'и повторите обновление. ' + str(error)) from error
            if not args.signed_target:
                # The manual path previously had only a shared migration lock.
                # Upgrade it non-blockingly before any side effect: installed
                # refresh processes use the same lock, including the 0.8 worker.
                migration_guard.close()
                migration_guard.enter_context(exclusive())
        requested_buferturn=options.pop('buferturn_domain',None) if not existing else None
        directory('/etc/relay-panel',mode=0o700)
        if not existing:json_write(STATE,options,mode=0o600)
        names=['Устанавливаю системные пакеты','Собираю Telegram-прокси и проверяю его тестами']
        if existing:names.append('Сохраняю копию для отката')
        names+=['Настраиваю '+joined(['панель']+component_names(options)),'Запускаю службы','Проверяю HTTPS-сертификат и сайт']
        steps=Steps(names,progress if args.signed_target else None)
        print(dim('Подробный журнал: '+str(LOG)))
        steps.next()
        if requested_buferturn:packages(extra=('python3-venv',))
        else:packages()
        users()
        with tempfile.TemporaryDirectory(prefix='relay-panel-build-',dir='/var/tmp') as folder:
            steps.next();work=P(folder);candidate,mtproxy=build(args.source.resolve(),work)
            # Keep the previous config, binary and source tree before any activation change.
            snapshot=None
            if existing:
                steps.next()
                run('systemctl','stop','relay-panel','relay-helper')
                from manage import backup
                try:snapshot=backup(include_programs=True)
                except (Exception,KeyboardInterrupt):
                    # A full disk or unreadable backup must not leave the old UI down.
                    run('systemctl','restart','relay-helper','relay-panel')
                    raise
                print('  Копия: '+str(snapshot))
            try:
                # The rollback archive must contain the previous protocol selection.
                json_write(STATE,options,mode=0o600)
                steps.next();install_files(args.source.resolve(),options,work,candidate,mtproxy,telegram_inputs=telegram_inputs)
                steps.next();activate()
                health(options['domain'],public=False)
            except (Exception,KeyboardInterrupt):
                # Before the rollback restarts Caddy: the restored Caddyfile defines these sites itself.
                forget_preserved()
                if snapshot:
                    print('\n'+red('Не получилось.')+' Возвращаю предыдущую версию…',flush=True)
                    from manage import restore_internal
                    if args.signed_target:progress(9)
                    restore_internal(snapshot)
                    if args.signed_target:progress(10)
                    print(green('Предыдущая версия восстановлена, всё работает как до обновления.'))
                else:
                    subprocess.run(['systemctl','stop',*SERVICES],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                raise
        options.update(version=VERSION,revision=args.revision,revision_date=args.revision_date,phase='https-pending');json_write(STATE,options,mode=0o600)
        steps.next();health(options['domain'])
        steps.done()
        options['phase']='complete';json_write(STATE,options,mode=0o600)
        try:
            # Only after a fully successful update: older rollback copies and releases are no longer needed.
            from manage import prune_backups,prune_releases
            prune_releases();prune_backups()
        except OSError:pass
        if args.signed_target:return
        from manage import show_access
        print('\n'+green('Готово. '+('Панель установлена.' if mode=='install' else 'Обновление установлено.'))+'\n');show_access()
        if requested_buferturn:
            from buferturn_install import install
            try:
                install(sys.modules[__name__],args.source.resolve(),requested_buferturn,options['ip'],options['domain'])
            except (OSError,ValueError,RuntimeError) as error:
                raise RuntimeError('Панель установлена и работает, BuferTURN не добавлен: '+str(error)) from None

if __name__=='__main__':
    try:main()
    except Cancelled:print('\nОтменено. На сервере ничего не изменено.')
    except (RuntimeError,OSError,ValueError) as error:
        print('\n'+red('Ошибка:',sys.stderr)+' '+str(error),file=sys.stderr);sys.exit(1)
    except KeyboardInterrupt:print('\nПрервано. Повтори ту же команду установки: сохранённые ключи и прогресс восстановления останутся на VPS.',file=sys.stderr);sys.exit(130)
