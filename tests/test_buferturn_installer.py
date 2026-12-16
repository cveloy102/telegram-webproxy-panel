"""Host-independent checks for opt-in routing and safe boundaries of the add-on."""
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import stat
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import buferturn_install as bt
import installer as panel
from panel import buferturn_routes


class BuferturnInstallerTests(unittest.TestCase):
    def config(self):
        return {"domain":"relay.example.com", "ip":"192.0.2.5", "phase":"complete"}

    def test_feature_opt_in_separate_menu_and_distinct_domains(self):
        options=self.config()
        with patch.object(bt,"installed",return_value=False),contextlib.redirect_stdout(io.StringIO()):
            with patch("builtins.input",side_effect=[""]):
                self.assertEqual(panel.optional_protocols(options),[])
                self.assertNotIn("buferturn_domain",options)
            with patch("builtins.input",side_effect=["1 5","5","relay.example.com",""]):
                self.assertEqual(panel.optional_protocols(options,separate_buferturn=True),["buferturn_domain"])
            self.assertEqual(options["buferturn_domain"],"buferturn.example.com")
        for field in ("domain","hy2_domain","svalka_domain","qwdtt_domain","awg_domain"):
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    panel.domain_rule(options,field)("buferturn.example.com")
        with patch.object(bt,"installed",return_value=True):
            self.assertNotIn("buferturn_domain", {x[0] for x in panel.missing_components(self.config())})

    def test_refusing_or_skipping_addition_never_installs(self):
        config=self.config()
        args=type("Args",(),{"source":Path(".")})
        with patch.object(bt,"install") as install,contextlib.redirect_stdout(io.StringIO()):
            with patch("builtins.input",side_effect=[""]):
                with self.assertRaises(panel.Cancelled):
                    panel.add_buferturn(config,args,dict(config,buferturn_domain="buferturn.example.com"))
            panel.add_buferturn(config,args,config.copy())
            install.assert_not_called()

    def test_existing_older_panel_does_not_auto_upgrade_or_touch_vps(self):
        with tempfile.TemporaryDirectory() as work:
            old=Path(work)/"old_routes.py"
            old.write_text("def config(): return None\n")
            with patch.object(bt,"CURRENT",old),patch.object(bt,"call") as call,patch.object(panel,"check_dns") as dns:
                with self.assertRaisesRegex(RuntimeError,"Сначала обнови саму панель"):
                    bt.preflight(panel,"buferturn.example.com","192.0.2.5","relay.example.com")
                call.assert_not_called();dns.assert_not_called()
        for filename in ("buferturn-admin.service","buferturn-admin.socket"):
            text=(Path(__file__).resolve().parents[1]/"deploy/buferturn/systemd"/filename).read_text()
            self.assertNotIn("relay-panel.service",text)
            self.assertNotIn("cascade",text)

    def test_same_config_is_a_no_op_and_domain_change_is_not_implicit(self):
        with tempfile.TemporaryDirectory() as work:
            ready=Path(work)/"panel.json";ready.write_text("{}")
            with patch.object(bt,"PANEL_CONFIG",ready),patch.object(bt,"installed",return_value=True),\
                 patch.object(bt,"panel_mode",return_value="file-v1"),\
                 patch.object(bt,"read_config",return_value={"domain":"buferturn.example.com"}),\
                 patch.object(bt,"ok",return_value=True) as ready_check,patch.object(bt,"preflight") as preflight:
                bt.install(panel,Path("."),"buferturn.example.com","192.0.2.5","relay.example.com")
                self.assertEqual(ready_check.call_count,2)
                with self.assertRaisesRegex(RuntimeError,"не переносит ленты"):
                    bt.install(panel,Path("."),"other.example.com","192.0.2.5","relay.example.com")
                preflight.assert_not_called()
            self.assertEqual(ready.read_text(),"{}")

    def test_preflight_has_no_uncaught_name_collision_or_mutation(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            route=root/"current.py";route.write_text("FILE_CONFIG_VERSION = 1\n")
            proxy=root/"Caddyfile";proxy.write_text("")
            with patch.multiple(bt,CURRENT=route,CADDY=proxy,SITE=root/"buferturn.caddy"),\
                 patch.object(bt,"panel_mode",return_value="file-v1"),\
                 patch.object(bt,"ok",return_value=True),patch.object(panel,"check_dns") as dns,\
                 patch.object(panel,"check_tcp_port") as port,patch.object(bt,"reserve_files") as reserve,\
                 patch.object(bt,"caddy_adapt",return_value={"apps":{"http":{"routes":[{"match":[{"host":["*.example.com"]}]}]}}}):
                with self.assertRaisesRegex(RuntimeError,"уже обслуживается Caddy"):
                    bt.preflight(panel,"buferturn.example.com","192.0.2.5","relay.example.com")
                dns.assert_called_once_with("buferturn.example.com","192.0.2.5")
                port.assert_called_once_with(8765)
                reserve.assert_not_called()
            self.assertFalse((root/"buferturn.caddy").exists())

    def test_independent_configuration_hot_load_and_manual_env_override(self):
        with tempfile.TemporaryDirectory() as work, patch.dict(os.environ,{},clear=True):
            file=Path(work)/"panel.json"
            with patch.object(buferturn_routes,"PANEL_CONFIG_PATH",file),\
                 patch.object(buferturn_routes.os,"fstat",return_value=SimpleNamespace(st_uid=0,st_mode=stat.S_IFREG|0o640)) as fstat:
                self.assertIsNone(buferturn_routes.config())
                file.write_text(json.dumps({"address":"https://buferturn.example.com","socket":bt.SOCKET}))
                self.assertEqual(buferturn_routes.config().address,"https://buferturn.example.com")
                fstat.return_value=SimpleNamespace(st_uid=1000,st_mode=stat.S_IFREG|0o640)
                self.assertIsNone(buferturn_routes.config())
                fstat.return_value=SimpleNamespace(st_uid=0,st_mode=stat.S_IFREG|0o660)
                self.assertIsNone(buferturn_routes.config())
                fstat.return_value=SimpleNamespace(st_uid=0,st_mode=stat.S_IFREG|0o640)
                with patch.dict(os.environ,{"RELAY_BUFER_ADDRESS":"https://manual.example.com",
                                            "RELAY_BUFER_SOCKET":"/run/manual/control.sock"}):
                    self.assertEqual(buferturn_routes.config().socket_path,"/run/manual/control.sock")
                file.write_text(json.dumps({"address":"https://buferturn.example.com","socket":"/run/unrelated.sock"}))
                self.assertIsNone(buferturn_routes.config())
                file.unlink()
                file.symlink_to("/dev/null")
                self.assertIsNone(buferturn_routes.config())

    def test_new_release_does_not_replace_empty_directory(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            staged=root/"stage";staged.mkdir()
            (staged/"file").write_text("prepared")
            occupied=root/"occupied";occupied.mkdir()
            original=occupied.stat().st_ino
            with patch.object(bt,"RELAY",occupied):
                directories=[]
                with self.assertRaises(FileExistsError):
                    bt.publish_release(staged,directories)
                self.assertEqual(directories,[])
                self.assertEqual(occupied.stat().st_ino,original)
                self.assertEqual(list(occupied.iterdir()),[])
                self.assertEqual((staged/"file").read_text(),"prepared")

    def test_manually_configured_running_worker_is_not_touched(self):
        with patch.object(bt,"panel_mode",return_value="manual"):
            with self.assertRaisesRegex(RuntimeError,"ручную настройку"):
                bt.require_panel("relay.example.com")

    def test_existing_vendor_or_runtime_units_are_not_shadowed(self):
        with patch.object(bt,"call",return_value=SimpleNamespace(stdout=b"loaded\n")) as systemd:
            with self.assertRaisesRegex(RuntimeError,"Служба с именем"):
                bt.require_free_units()
            systemd.assert_called_once_with("systemctl","show","--property=LoadState","--value",
                                            bt.RELAY_UNIT,check=False)
        with patch.object(bt,"call",return_value=SimpleNamespace(stdout=b"not-found\n")) as systemd:
            bt.require_free_units()
            self.assertEqual(systemd.call_count,3)

    def test_unknown_archive_fails_before_extraction(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            bogus=root/"relay.zip";bogus.write_bytes(b"fixture with wrong checksum")
            with self.assertRaisesRegex(RuntimeError,"не совпал"):
                bt.extract(bogus,root/"unpack")
            self.assertFalse((root/"unpack").exists())
