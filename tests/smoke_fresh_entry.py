"""Actual fresh installer dialogue for each optional-protocol combination in CI."""
import contextlib
import http.client
import json
import ssl
import tempfile
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

if os.getenv('GITHUB_ACTIONS')!='true' or os.geteuid()!=0:raise SystemExit('Expendable GitHub runner only')
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'panel')]
import installer as setup
from ci_caddy_loopback import fixture_port_checker
import hysteria_install
import buferturn_install
from helper import Controller as Telegram

mode=sys.argv[1];assert mode in ('none','hysteria','amnezia','both','svalka','qwdtt','buferturn')
assert not setup.STATE.exists(),'Fresh installation requires a fresh CI runner'
want_hy=mode in ('hysteria','both');want_awg=mode in ('amnezia','both');want_svalka=mode=='svalka';want_qwdtt=mode=='qwdtt';want_bufer=mode=='buferturn'
caddyfile=setup.caddyfile;health=setup.health;hy_activate=hysteria_install.activate


def local_caddy(domain,email=''):
    return caddyfile(domain,email).replace(domain+' {',domain+' {\n tls internal',1)


def local_hysteria(context,options,standby=False):
    if not options.get('hy2_domain'):return
    import yaml
    from hy2_control import Controller
    control=Controller()
    subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=hy2.example.com',
                    '-keyout','/var/lib/hysteria/test.key','-out','/var/lib/hysteria/test.crt'],check=True,capture_output=True)
    import shutil
    for name in ('test.key','test.crt'):shutil.chown('/var/lib/hysteria/'+name,'hysteria','hysteria')
    cfg=yaml.safe_load(control.config.read_text());cfg.pop('acme',None)
    cfg['tls']={'cert':'/var/lib/hysteria/test.crt','key':'/var/lib/hysteria/test.key'}
    setup.write(control.config,yaml.safe_dump(cfg),mode=0o640,group='hysteria')
    hy_activate(context,options,standby=standby)



BT_DOMAIN='bufertest.example.com'
if mode in ('svalka','buferturn'):
    # Synthetic test-only hostname on the disposable runner. No public ACME
    # or actual provider account: Caddy and the stock HTTPS check still run.
    with Path('/etc/hosts').open('a') as f:f.write('\n127.0.0.1 '+BT_DOMAIN+'\n')

bt_site=buferturn_install.site_text
bt_public=buferturn_install.public_relay

def local_bufer_site(template,domain):
    template=template.replace('buferturn.example.com {','buferturn.example.com {\n    tls internal',1)
    return bt_site(template,domain)

def local_bufer_public(domain):
    assert domain==BT_DOMAIN
    authority=next((p for p in (Path('/var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt'),
                                 Path('/var/lib/caddy/pki/authorities/local/root.crt')) if p.is_file()),None)
    assert authority is not None, 'Caddy internal CA was not created'
    with tempfile.TemporaryDirectory(prefix='trusted-bufer-lab-') as folder:
        cafile=Path(folder)/'ca.pem'
        cafile.write_bytes(Path('/etc/ssl/certs/ca-certificates.crt').read_bytes()+b'\n'+authority.read_bytes())
        with patch.dict(os.environ,{'SSL_CERT_FILE':str(cafile)}):
            bt_public(domain)  # Exact shipped client-facing verification: trusted TLS and Bearer 401.
        context=ssl.create_default_context(cafile=cafile)
        with contextlib.closing(http.client.HTTPSConnection(domain,443,context=context,timeout=5)) as conn:
            conn.request('GET','/control/')
            assert conn.getresponse().status==404,'BuferTURN must not forward admin routes'

def service_active(unit):
    return subprocess.run(['systemctl','is-active','--quiet',unit],check=False).returncode==0

def protected_snapshot():
    files=['/etc/caddy/Caddyfile','/etc/relay-panel/install.json','/etc/relay-panel/users.json',
           '/var/lib/relay-panel/auth.json','/etc/relay-cascade/state.json']
    units=['relay-panel','relay-helper','mtproxy','tproxy-server','relay-cascade','svalka-sync','caddy']
    return ([Path(p).read_bytes() if Path(p).exists() else None for p in files],
            [subprocess.check_output(['systemctl','show','--property=InvocationID','--value',u]) for u in units])

# Menu, domain, IP, email, then optional component numbers and their details.
answers=['1','relay.example.com','','']
answers+=[' '.join(number for number,wanted in (('1',want_hy),('2',want_awg),('3',want_qwdtt),('4',want_svalka),('5',want_bufer)) if wanted)]
answers+=['hy2.example.com','24443'] if want_hy else []
answers+=['vpn.example.com','51820'] if want_awg else []
answers+=['qwdtt.example.com','56000'] if want_qwdtt else []
answers+=['sync.example.com'] if want_svalka else []
answers+=[BT_DOMAIN] if want_bufer else []
answers+=['да']
with patch.object(sys,'argv',['installer.py','--source',str(ROOT),'--revision','fresh-'+mode]),\
     patch.object(setup,'check_tcp_port',fixture_port_checker(setup.check_tcp_port)),\
     patch.object(setup,'public_ipv4',return_value='1.1.1.1'),patch.object(setup,'check_dns'),\
     patch.object(setup,'caddyfile',local_caddy),patch.object(setup,'health',lambda domain,public=True:health(domain,public=False)),\
     patch('hysteria_install.activate',local_hysteria),patch('manage.show_access'),\
     patch.object(buferturn_install,'site_text',local_bufer_site),patch.object(buferturn_install,'public_relay',local_bufer_public),patch('builtins.input',side_effect=answers):
    setup.main()
from awg_routes import helper as awg
from hy2_routes import helper as hy2
state=json.loads(setup.STATE.read_text())
assert state['phase']=='complete' and state['version']==setup.VERSION
assert buferturn_install.PANEL_CONFIG.exists()==want_bufer
if not want_bufer:assert not buferturn_install.STATE.exists(), 'no BuferTURN data with no opt-in'
assert bool(state.get('hy2_domain'))==want_hy
assert bool(state.get('awg_domain'))==want_awg
tg=Telegram();tg.call({'op':'create','name':'Fresh friend','group':'Семья'})
before=Path('/etc/relay-panel/users.json').read_bytes()
auth=Path('/var/lib/relay-panel/auth.json').read_bytes()
if want_hy:
    hy2({'op':'create','name':'Fresh HY friend','group':'Семья'});hy2({'op':'migration_ready'})
if want_awg:
    awg({'op':'create','name':'Fresh AWG friend','group':'Семья'});awg({'op':'migration_ready'})
assert bool(state.get('svalka_domain'))==want_svalka
if want_svalka:
    # Real PocketBase: panel account works, accounts can be created, data goes into the encrypted backup format.
    import io,svalka_routes
    from backup_archive import build_tar,layout
    created=svalka_routes.action({'op':'create','email':'friend@example.com','password':'secret-12345'})
    assert [u['email'] for u in created['users']]==['friend@example.com'] and created['signup'] is False
    assert svalka_routes.action({'op':'signup','open':True})['signup'] is True
    caddyfile=Path('/etc/caddy/Caddyfile').read_text()
    assert 'sync.example.com {' in caddyfile and 'respond @admin 404' in caddyfile
    # Brute-force protection really is on in PocketBase (not just requested).
    import svalka_install
    owner=json.loads(svalka_install.CREDENTIALS.read_text())
    token=svalka_install.local_api('POST','/api/collections/_superusers/auth-with-password',{'identity':owner['email'],'password':owner['password']})['token']
    live=svalka_install.local_api('GET','/api/settings',token=token)
    assert live['rateLimits']['enabled'] is True and live['trustedProxy']['headers']==['X-Forwarded-For'],live['rateLimits']
    assert {r['label'] for r in live['rateLimits']['rules']}=={'*:auth','users:create'}
    metadata=build_tar(io.BytesIO(),layout())
    assert 'svalka/data.db' in metadata['files'] and metadata['svalka'] and metadata['svalka_domain']=='sync.example.com'
assert bool(state.get('qwdtt_domain'))==want_qwdtt
if want_qwdtt:
    # Real wdtt-server built from the pinned sources: profiles go through the root controller and its admin API.
    import io,urllib.parse
    from qwdtt_routes import helper as qwdtt
    from backup_archive import build_tar,layout
    created=qwdtt({'op':'create','name':'Fresh qWDTT friend','hash':'https://vk.com/call/join/AbCdEfGh12345678','days':30,'devices':1})['profile']
    assert created['label']=='Fresh qWDTT friend' and created['bound_devices']==0
    uri=qwdtt({'op':'export','id':created['id']})['uri']
    query=urllib.parse.parse_qs(urllib.parse.urlsplit(uri).query)
    assert uri.startswith('qwdtt://config?') and query['peer']==['qwdtt.example.com:56000'] and query['hashes']==['AbCdEfGh12345678']
    assert qwdtt({'op':'deactivate','id':created['id']})['profile']['is_deactivated'] is True
    assert qwdtt({'op':'activate','id':created['id']})['profile']['is_deactivated'] is False
    state_now=qwdtt({'op':'status'})
    assert state_now['online'] and [p['label'] for p in state_now['profiles']]==['Fresh qWDTT friend']
    assert state_now['routing']['mode']=='cascade' and state_now['routing']['cascade_configured'] is False
    assert qwdtt({'op':'routing','routing':'ru_split'})['mode']=='ru_split'
    tables=subprocess.run(['nft','list','tables'],capture_output=True,text=True,check=True).stdout
    assert 'table inet relay_qwdtt\n' in tables and 'table inet relay_qwdtt_routing\n' in tables
    listening=subprocess.run(['ss','-H','-lnu'],capture_output=True,text=True,check=True).stdout
    assert ':56000 ' in listening and ':56001 ' in listening
    metadata=build_tar(io.BytesIO(),layout())
    assert metadata['qwdtt'] and metadata['qwdtt_domain']=='qwdtt.example.com' and 'qwdtt/wdtt/passwords.json' in metadata['files']
    try:qwdtt({'op':'delete','id':created['id'],'confirm_name':'wrong'});raise AssertionError('delete without the exact name')
    except ValueError:pass
for service,expected in (('hysteria-server',want_hy),('relay-hy2',want_hy),('amneziawg-server',want_awg),('relay-awg',want_awg),('qwdtt-server',want_qwdtt),('relay-qwdtt',want_qwdtt),('svalka-sync',want_svalka)):
    assert (subprocess.run(['systemctl','is-active','--quiet',service]).returncode==0)==expected,service
# Exercise existing-installation check, backup, invalid entry and exit through main.
for answer in (['2'],['3'],['invalid','0']):
    with patch.object(sys,'argv',['installer.py','--source',str(ROOT)]),patch('builtins.input',side_effect=answer),\
         patch.object(setup,'health',lambda domain,public=True:health(domain,public=False)),patch('manage.show_access'):
        setup.main()
assert Path('/etc/relay-panel/users.json').read_bytes()==before
assert Path('/var/lib/relay-panel/auth.json').read_bytes()==auth
assert list(Path('/var/backups/relay-panel').glob('*.tar.gz'))

def run_bufer_menu(answers, flags=(), dns_error=False, tls_error=False):
    dns=RuntimeError('synthetic DNS gate') if dns_error else None
    tls=RuntimeError('synthetic TLS gate') if tls_error else None
    with patch.object(sys,'argv',['installer.py','--source',str(ROOT),*flags]),\
         patch.object(setup,'check_dns',side_effect=dns),patch.object(buferturn_install,'site_text',local_bufer_site),\
         patch.object(buferturn_install,'public_relay',side_effect=tls or local_bufer_public),\
         patch.object(setup,'install_files',side_effect=AssertionError('general installer must not run')),\
         patch.object(setup,'activate',side_effect=AssertionError('general services must not restart')),\
         patch.object(setup,'packages',side_effect=AssertionError('must not run apt on the existing panel')),\
         patch('builtins.input',side_effect=answers):
        setup.main()

def check_bufer_active():
    from buferturn_routes import config
    assert buferturn_install.installed()
    assert config().address=='https://'+BT_DOMAIN
    command="import sys; sys.path.insert(0,'/opt/relay-panel/current/panel'); from buferturn_routes import config; assert config().address == 'https://' + sys.argv[1]"
    subprocess.run(['runuser','-u','relayadmin','--','/usr/bin/python3','-B','-c',command,BT_DOMAIN],check=True)
    for unit in (buferturn_install.RELAY_UNIT,buferturn_install.SOCKET_UNIT):
        assert service_active(unit),unit
    buferturn_install.call("runuser","-u","relayadmin","--",buferturn_install.PYTHON,"-B","-c",
                           buferturn_install.CHECK_SOCKET,buferturn_install.SOCKET)
    local_bufer_public(BT_DOMAIN)

if mode=='svalka':
    # On a populated panel, add later through the real menu. No change to
    # owner/login data, Caddyfile, deployment revision, or old service PIDs.
    checked=protected_snapshot()
    try: run_bufer_menu(['4','4',BT_DOMAIN,''])
    except setup.Cancelled: pass  # default no
    else: raise AssertionError('confirmation default must decline')
    assert not buferturn_install.SETTINGS.exists()
    run_bufer_menu(['4','4',BT_DOMAIN,'3'],dns_error=True)  # skip an unready optional name
    assert not buferturn_install.SETTINGS.exists() and protected_snapshot()==checked
    # Build and start the actual isolated stock daemon, then force an HTTPS
    # problem. The owner UI is never published and the existing stack is intact.
    try: run_bufer_menu(['4','4',BT_DOMAIN,'да'],tls_error=True)
    except RuntimeError as error:
        assert 'synthetic TLS gate' in str(error),str(error)
    else: raise AssertionError('TLS failure did not roll back')
    assert not buferturn_install.PANEL_CONFIG.exists() and not buferturn_install.SITE.exists()
    assert not buferturn_install.RELAY.exists() and not buferturn_install.ADMIN.exists()
    assert (buferturn_install.STATE/'relay.sqlite').is_file(), 'rollback must not delete new relay data'
    assert not service_active(buferturn_install.RELAY_UNIT) and not service_active(buferturn_install.SOCKET_UNIT)
    assert protected_snapshot()==checked
    run_bufer_menu([BT_DOMAIN,'да'],['--add-buferturn'])
    check_bufer_active()
    assert protected_snapshot()==checked
    with patch.object(buferturn_install,'stage',side_effect=AssertionError('redo must not download')):
        run_bufer_menu([BT_DOMAIN,'да'],['--add-buferturn'])
    assert protected_snapshot()==checked
    print('PASS: add BuferTURN later, default no, DNS skip, real TLS rollback/retry and no old service restart')

if want_bufer:
    check_bufer_active()
    assert '/etc/caddy/sites.d/*.caddy' in Path('/etc/caddy/Caddyfile').read_text()
    assert 'buferturn_domain' not in state, 'standalone state must not be replaced by ordinary panel upgrades'
    print('PASS: explicit opt-in on a real fresh installation')

print('PASS: fresh real installer dialogue, optional services, user creation, check, backup and exit:',mode)
