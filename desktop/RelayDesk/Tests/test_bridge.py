"""Exercise the actual upstream 0.7.0 functions with all privileged effects mocked."""
import contextlib
import importlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch, Mock

HERE=Path(__file__).resolve().parent
REF=Path(os.environ.get("RELAY_SOURCE",HERE.parents[1]/".desktop-reference")).resolve()
sys.path[:0]=[str(HERE.parent/"App"/"Remote"),str(REF),str(REF/"panel")]
if os.name=="nt":
    for name in ("grp","pwd","fcntl"):sys.modules[name]=Mock(LOCK_EX=2,LOCK_NB=4)
import bridge as b
import installer as s
import cascade_install as cascade
import cascade_control
import manage
import recovery_wizard
import migration_state
import buferturn_install

class TestBridge(unittest.TestCase):
    def setUp(self):
        stack=self.stack=contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.root=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        self.cas=self.root/"cascade"
        self.cfg=dict(ip="1.1.1.1",exitIp="8.8.8.8",name="Осло",port=51821,domain="tg.example.com",email="",
                      mode="install",parts={})
        self.q=dict(id='a'*32,task='panel',date="2026-12-26T00:00:00Z",version=s.VERSION,revision='a'*40)
        self.mock(b,"CAS",self.cas)
        self.mock(b,"RUN",self.root)
        self.mock(b,"STATE",self.root/"state.json")
        self.mock(s,"STATE",b.STATE)
        self.mock(s,"tempfile",types.SimpleNamespace(TemporaryDirectory=lambda **kwargs:contextlib.nullcontext(self.root)))
        self.mock(cascade,"ROOT",b.CAS)
        self.mock(s,"preflight",Mock())
        self.mock(s,"check_dns",Mock())
        self.mock(s,"check_udp_port",Mock())
        self.mock(s,"open_install_lock",lambda:(self.root/"lock").open("a"))
        self.mock(s,"directory",lambda p,**kw: Path(p).mkdir(exist_ok=True) if isinstance(p,Path) else None)
        self.mock(s,"run",Mock())
        self.mock(s,"write",lambda p,t,**kw: Path(p).write_text(t) if isinstance(p,Path) else None)
        self.mock(s,"json_write",lambda p,value,**kw:p.write_text(json.dumps(value)))
        for name in ('activate','build','users','packages','install_files','health'):
            self.mock(s,name,Mock(return_value=(None,None)))
        self.mock(manage,"show_access",Mock())
        self.mock(manage,"backup",Mock(return_value="local"))
        self.mock(manage,"prune_releases",Mock())
        self.mock(manage,"prune_backups",Mock())
        self.mock(recovery_wizard,"pending",lambda:False)
        self.mock(migration_state,"blocked",lambda:False)
        self.mock(migration_state,"mutation",contextlib.nullcontext)
        self.mock(b,"inspect_host",lambda:dict(b.read(b.STATE),components=list(self.cfg['parts'])))
        self.mock(buferturn_install,"install",Mock())
        self.mock(importlib.import_module("qwdtt_install"),"port_free",Mock())
        self.mock(os,"umask",Mock())
        self.mock(sys,"argv",[])
        for name in ('ask','fresh_menu','existing_menu','new_options','optional_protocols','verify_domains'):
            self.mock(s,name,getattr(s,name))
        self.mock(s.Steps,"next",s.Steps.next)
    def mock(self,m,key,value):
        self.stack.enter_context(patch.object(m,key,value,create=True))
    def select(self,*keys):
        self.cfg['parts']={k:dict(domain=k+'.example.com',port=25000+i) for i,k in enumerate(keys)}
    def test_components_and_dns(self):
        self.select(*b.PARTS)
        opt=b.fresh(s,self.cfg)
        self.assertEqual(opt["awg_port"],25001)
        self.assertEqual(s.check_dns.call_count,6)
        self.cfg["parts"]["awg"]["port"]=25000
        with self.assertRaises(ValueError):b.fresh(s,self.cfg)
    def test_dns_blocks(self):
        s.check_dns.side_effect=RuntimeError("DNS")
        with self.assertRaisesRegex(ValueError,'tg.example.com'):b.fresh(s,self.cfg)
        s.packages.assert_not_called()
    def test_install(self):
        self.select(*b.PARTS)
        b.install(s,REF,self.cfg,self.q)
        self.assertEqual(b.read(b.STATE)["phase"],"complete")
        buferturn_install.install.assert_called_once()
        s.install_files.assert_called_once()
    def test_update(self):
        s.json_write(b.STATE,dict(domain="tg.example.com",phase="complete",ip="1.1.1.1",revision="old"))
        self.cfg["mode"]="update"
        b.install(s,REF,self.cfg,self.q)
        manage.backup.assert_called_once_with(include_programs=True)
        self.assertEqual(b.read(b.STATE)["revision"],self.q["revision"])
    def test_add(self):
        s.json_write(b.STATE,dict(domain="tg.example.com",phase="complete",ip="1.1.1.1",revision="old"))
        self.cfg["mode"]="add"
        self.select("qwdtt")
        b.install(s,REF,self.cfg,self.q)
        self.assertEqual(b.read(b.STATE)["qwdtt_port"],25000)
    def test_entry_two_phases(self):
        import base64
        public=base64.b64encode(b'a'*32).decode()
        peer=base64.b64encode(b'b'*32).decode()
        self.mock(cascade,"preflight",Mock())
        self.mock(cascade,"run",Mock(return_value=types.SimpleNamespace(stdout=public)))
        self.mock(cascade_control.Controller,"probe",Mock())
        b.bootstrap(s,REF,self.cfg,'prepare','')
        self.assertEqual((self.cas/'public.key').read_text().strip(),public)
        b.bootstrap(s,REF,self.cfg,'pair',peer)
        self.assertEqual(b.read(self.cas/'state.json')['exit_public_key'],peer)
        cascade_control.Controller.probe.assert_called_once()
    def test_exit(self):
        import base64
        import platform
        self.mock(platform,"machine",lambda:"x86_64")
        self.mock(cascade,"os",types.SimpleNamespace(name="posix",geteuid=lambda:0))
        self.mock(cascade,"Path",lambda p:self.root/p.lstrip("/"))
        self.mock(cascade,"shutil",Mock())
        self.mock(cascade,"preflight",Mock())
        self.mock(cascade,"install_sampler",Mock())
        self.mock(b,"active",lambda n:True)
        (self.root/"etc").mkdir()
        (self.root/"etc/os-release").write_text("ID=ubuntu\nVERSION_ID=24.04")
        (self.root/"run/systemd/system").mkdir(parents=True)
        peer=base64.b64encode(b'a'*32).decode()
        self.mock(cascade,"run",Mock(return_value=types.SimpleNamespace(stdout="dummy")))
        b.bootstrap(s,REF,self.cfg,'exit',peer)
        self.assertEqual(b.read(self.cas/'exit.json'),dict(schema=1,ru_public_key=peer,port=51821))
    def test_worker_launch(self):
        self.mock(b,'active',lambda n: True if (self.root/'status').exists() else False)
        self.mock(b,'guard',Mock())
        command=Mock(return_value=types.SimpleNamespace(returncode=0))
        self.mock(b.subprocess,'run',command)
        code=Path(b.__file__).read_text(encoding='utf-8')
        self.assertTrue(b.start(self.q,code)['running'])
        self.assertIn('--unit=autoturn-relay-task',command.call_args.args[0])
        target=Path(command.call_args.args[0][-1])
        compile(target.read_text(),str(target),'exec')
        with self.assertRaises(ValueError):b.start(self.q,code)
    def test_status(self):
        self.mock(b,'active',lambda name: False)
        b.progress(self.q,'Запуск')
        self.assertFalse(b.status()['running'])
        self.assertTrue(b.status()['error'])
        b.progress(self.q,'Готово',False)
        self.assertEqual(b.status()['message'],'Готово')

if __name__=="__main__":unittest.main()


