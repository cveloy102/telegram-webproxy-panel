"""Run against the authenticated 1.0.0 server ZIP; no personal client, DB or VPS."""
import concurrent.futures
import contextlib
import errno
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import pwd
import shutil
import socket
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid

HERE = Path(__file__).resolve().parent
STOCK = os.environ.get("BUFER_STOCK_DIR")
if not STOCK:
    raise SystemExit("Set BUFER_STOCK_DIR to the verified BuferTURN 1.0.0 archive root")
STOCK = Path(STOCK).resolve()
sys.path.insert(0, str(STOCK))
from server.pairing import PUBLIC_TEST_SPACE, issue
from server.store import Denied, INVITE_TTL_MS, MAX_DEVICES, Store

sys.path.insert(0, str(HERE))
from admission import MAX_FEEDS, Registry, dispatch, handle  # noqa: E402

backup_spec = importlib.util.spec_from_file_location("buferturn_backup", HERE / "backup.py")
backup_module = importlib.util.module_from_spec(backup_spec)
backup_spec.loader.exec_module(backup_module)


class StoreLab(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="bt-adm-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = self.root / "relay.sqlite"
        self.now = 1800000000000
        self.store = Store(self.db, now_ms=lambda: self.now)
        self.registry = Registry(self.db, now_ms=lambda: self.now)
        self.left = issue(2)
        self.right = issue(2)

    def send(self, op, **args):
        return dispatch(self.registry, {"op": op, **args})

    def create(self, room, name):
        reply = self.send("create", name=name, space=room.space)
        self.assertIs(reply.get("ok"), True)
        return reply["data"]["id"]

    def grant(self, feed_id, r, i=0):
        return self.send("issue", id=feed_id, space=r.space, invite=r.invitations[i])

    def error(self, reply, code):
        self.assertEqual(reply, {"ok": False, "error": code})

    def test_independent_feeds_from_public_pairing_format(self):
        feed_a = self.create(self.left, "Дом")
        feed_b = self.create(self.right, "Друг")
        self.assertNotEqual(feed_a, feed_b)
        listed = self.send("list")["data"]["feeds"]
        self.assertEqual({row["name"] for row in listed}, {"Дом", "Друг"})
        device_a, device_b = issue(2).invitations
        for feed, bundle, device in ((feed_a,self.left,device_a), (feed_b,self.right,device_b)):
            with self.assertRaises(Denied):
                self.store.claim(bundle.invitations[0], device)
            self.assertEqual(self.grant(feed,bundle)["data"]["expiresAt"], self.now + INVITE_TTL_MS)
            self.assertEqual(self.store.claim(bundle.invitations[0], device), 201)
            self.assertEqual(self.store.check(device), bundle.space)
        item_id = str(uuid.uuid4())
        body = os.urandom(128)  # opaque synthetic payload
        self.assertEqual(self.store.put(device_a, item_id, body), 201)
        self.assertEqual(self.store.get(device_a, item_id), body)
        self.assertEqual(self.store.snapshot(device_b), [])
        self.assertIsNone(self.store.get(device_b, item_id))
        self.assertEqual(self.store.get(device_a, item_id), body)

    def test_cross_space_or_unknown_feed_never_grants(self):
        feed_a = self.create(self.left, "A")
        feed_b = self.create(self.right, "B")
        self.error(self.send("issue", id=feed_a, space=self.right.space, invite=self.right.invitations[0]),
                   "conflict")
        self.error(self.grant(uuid.uuid4().hex,self.right), "not_found")
        self.assertTrue(self.grant(feed_a,self.left)["ok"])
        self.error(self.send("issue", id=feed_b, space=self.right.space, invite=self.left.invitations[0]),
                   "conflict")
        self.assertEqual(self.grant(feed_b, self.right)["data"]["expiresAt"], self.now + INVITE_TTL_MS)

    def test_exact_retry_of_create_and_casefold_conflicts(self):
        first = self.create(self.left, "  Группа  ")
        self.assertEqual(first,self.create(self.left,"Группа"))
        self.error(self.send("create",name="группа",space=self.right.space),"conflict")
        self.error(self.send("create",name="друг",space=self.left.space),"conflict")

    def test_retried_issue_does_not_extend_and_claim_cannot_be_reactivated(self):
        feed = self.create(self.left,"A")
        deadline = self.now + INVITE_TTL_MS
        self.assertEqual(self.grant(feed,self.left)["data"]["expiresAt"],deadline)
        self.now += 507
        self.assertEqual(self.grant(feed,self.left)["data"]["expiresAt"],deadline)
        device, other_device = issue(2).invitations
        self.assertEqual(self.store.claim(self.left.invitations[0],device),201)
        self.assertEqual(self.store.claim(self.left.invitations[0],device),204)
        with self.assertRaises(Denied):
            self.store.claim(self.left.invitations[0],other_device)
        self.error(self.grant(feed,self.left),"conflict")
        self.assertTrue(self.store.revoke(device))
        self.error(self.grant(feed,self.left),"conflict")

    def test_expired_invite_is_never_reissued(self):
        feed = self.create(self.left,"A")
        old = self.grant(feed,self.left)["data"]["expiresAt"]
        self.now = old
        self.error(self.grant(feed,self.left),"conflict")
        # A fresh allow purges the first, which is now a tombstone.
        self.assertTrue(self.grant(feed,self.left,i=1)["ok"])
        self.error(self.grant(feed,self.left),"conflict")
        with self.assertRaises(Denied):
            self.store.claim(self.left.invitations[0],issue(1).invitations[0])

    def test_outside_cli_room_cannot_be_adopted(self):
        self.store.allow(self.left.space, self.left.invitations)
        self.error(self.send("create",name="existing",space=self.left.space),"conflict")

    def test_stock_rotation_removes_only_matching_metadata(self):
        old = self.create(self.left,"A")
        other = self.create(self.right,"B")
        self.assertTrue(self.grant(old,self.left)["ok"])
        rotated = issue(1)
        self.store.rotate(self.left.space,rotated.space,rotated.invitations)
        self.error(self.grant(old,self.left,i=1),"not_found")
        self.error(self.send("create",name="A",space=self.left.space),"conflict")
        self.error(self.send("create",name="C",space=rotated.space),"conflict")
        self.assertEqual([x["id"] for x in self.send("list")["data"]["feeds"]],[other])
        self.assertTrue(self.grant(other,self.right)["ok"])

    def test_unavailable_store_never_creates_replacement(self):
        moved = self.root / "saved.sqlite"
        self.db.rename(moved)
        self.error(self.send("list"),"unavailable")
        self.assertFalse(self.db.exists())
        with self.assertRaises(ValueError):
            Registry(self.db)
        self.assertFalse(self.db.exists())

    def test_bad_db_and_symlink_are_fail_closed(self):
        bad = self.root / "another.sqlite"
        with contextlib.closing(sqlite3.connect(bad)) as conn:
            conn.execute("CREATE TABLE unrelated(a)")
            conn.commit()
        before = bad.read_bytes()
        with self.assertRaises(ValueError):
            Registry(bad)
        self.assertEqual(bad.read_bytes(), before)
        link = self.root / "link.sqlite"
        link.symlink_to(self.db)
        with self.assertRaises(ValueError):
            Registry(link)

    def test_strict_input_never_echoes_secrets(self):
        bads = [
            {"op":"register"},
            {"op":["list"]},
            {"op":"list","ct2":"never"},
            {"op":"create","name":"wrong\nname","space":self.left.space},
            {"op":"create","name":"x"*65,"space":self.left.space},
            {"op":"create","name":"C\u202eB","space":self.left.space},
            {"op":"create","name":"CT2.invalid.private","space":self.left.space},
            {"op":"create","name":"A","space":self.left.codes[0]},
            {"op":"create","name":"A","space":PUBLIC_TEST_SPACE},
            {"op":"issue","id":123,"space":self.left.space,"invite":self.left.invitations[0]},
        ]
        for value in bads:
            self.error(dispatch(self.registry,value),"invalid_request")
        self.assertEqual(self.send("list")["data"]["feeds"],[])

    def test_bounds_and_same_expired_slots_can_be_reused(self):
        feed=self.create(self.left,"room0")
        for i in range(1,MAX_FEEDS):
            self.create(issue(1),f"room{i}")
        self.error(self.send("create",name="another",space=issue(1).space),"limit_reached")
        invites = issue(MAX_DEVICES)
        for digest in invites.invitations:
            self.assertTrue(self.send("issue",id=feed,space=self.left.space,invite=digest)["ok"])
        self.error(self.grant(feed,self.left),"limit_reached")
        self.now += INVITE_TTL_MS
        self.assertTrue(self.grant(feed,self.left)["ok"])

    def test_create_reservation_and_issue_transaction_rollback(self):
        feed=self.create(self.left,"A")
        with patch("admission.uuid.uuid4",return_value=uuid.UUID(hex=feed)):
            self.error(self.send("create",name="B",space=self.right.space),"unavailable")
        with self.store._db() as db:
            self.assertIsNone(db.execute("SELECT digest FROM spaces WHERE digest=?",(self.right.space,)).fetchone())
        original=self.registry.store._allow
        def fail_after_grant(*args):
            original(*args)
            raise sqlite3.OperationalError("synthetic rollback")
        with patch.object(self.registry.store,"_allow",side_effect=fail_after_grant):
            self.error(self.grant(feed,self.left),"unavailable")
        with self.assertRaises(Denied):
            self.store.claim(self.left.invitations[0],issue(1).invitations[0])
        self.assertTrue(self.grant(feed,self.left)["ok"])

    def test_concurrent_retries_single_records(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            ids = set(pool.map(lambda _:self.create(self.left,"A"),range(12)))
            self.assertEqual(len(ids),1)
            feed = ids.pop()
            expiries = set(pool.map(lambda _:self.grant(feed,self.left)["data"]["expiresAt"],range(12)))
            self.assertEqual(expiries,{self.now+INVITE_TTL_MS})
        with self.store._db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM invites").fetchone()[0],1)

    def test_backup_schema_and_foreign_db_guards(self):
        self.create(self.left,"A")
        copy = self.root / "online-copy.sqlite"
        self.assertTrue(backup_module.snapshot(self.db,copy))
        self.assertEqual(Registry(copy).list(),self.registry.list())
        other = self.root / "other.sqlite"
        with contextlib.closing(sqlite3.connect(other)) as db:
            db.execute("CREATE TABLE bogus(a)")
        with self.assertRaises(ValueError):
            backup_module.snapshot(other,self.root/"should-not-exist.sqlite")
        self.assertFalse((self.root/"should-not-exist.sqlite").exists())

    def test_native_age_public_recipient_shapes_only(self):
        for recipient in ("age1" + "q"*58, "age1pq1" + "q"*1952):
            self.assertIsNotNone(backup_module.RECIPIENT.fullmatch(recipient))
        for value in ("age1" + "q"*59, "age1pq1" + "q"*1951, "age1pq1" + "b"*1952,
                      "AGE-SECRET-KEY-1EXAMPLE", "age-plugin", "--recipient", ""):
            self.assertIsNone(backup_module.RECIPIENT.fullmatch(value))

    @unittest.skipUnless(shutil.which("age") and shutil.which("age-keygen"),"Need age tools")
    def test_backup_authentic_roundtrip_and_no_clobber(self):
        # age <= 1.3 defaults to a classic key; newer versions also support an
        # explicit classic mode. Exercise both supported modes when available.
        probe=subprocess.run(["age-keygen","--help"],capture_output=True,text=True,check=False)
        modes=[()]
        if "-pq=false" in probe.stdout+probe.stderr:
            modes.append(("-pq=false",))
        for index, mode in enumerate(modes):
            with self.subTest(keygen=mode):
                self.backup_roundtrip(index,mode)

    def backup_roundtrip(self,index,mode):
        feed=self.create(self.left,"A")
        self.assertTrue(self.grant(feed,self.left)["ok"])
        key=self.root/f"verification-{index}.age"
        subprocess.run(["age-keygen",*mode,"-o",str(key)],stderr=subprocess.DEVNULL,check=True)
        recipient=subprocess.check_output(["age-keygen","-y",str(key)],text=True).strip()
        sealed=self.root/f"backup-{index}.tar.gz.age"
        result=backup_module.backup(self.db,sealed,recipient)
        self.assertTrue(result["containsFeedRegistry"])
        self.assertEqual(sealed.stat().st_mode & 0o777,0o600)
        self.assertEqual(hashlib.sha256(sealed.read_bytes()).hexdigest(),result["sha256"])
        with self.assertRaises(FileExistsError):
            backup_module.backup(self.db,sealed,recipient)
        archive=self.root/f"verify-{index}.tar.gz"
        subprocess.run(["age","--decrypt","--identity",str(key),"--output",str(archive),str(sealed)],check=True)
        restored=self.root/f"roundtrip-{index}.sqlite"
        with tarfile.open(archive,mode="r:gz") as payload:
            self.assertEqual(payload.getnames(),["relay.sqlite","manifest.json"])
            body=payload.extractfile("relay.sqlite").read()
            metadata=json.load(payload.extractfile("manifest.json"))
            self.assertEqual(hashlib.sha256(body).hexdigest(),metadata["sha256"])
            restored.write_bytes(body)
        self.assertEqual(Registry(restored).list(),self.registry.list())
        self.assertEqual(Store(restored,now_ms=lambda:self.now).claim(
            self.left.invitations[0],issue(1).invitations[0]),201)


class SocketLab(unittest.TestCase):
    def test_kernel_peer_uid_not_json_or_group(self):
        client, server = socket.socketpair()
        with client, server:
            handle(server, object(), os.getuid()+1)
            server.shutdown(socket.SHUT_WR)
            self.assertEqual(client.recv(1024),b"")

    def test_wire_protocol_and_one_frame_limit(self):
        with tempfile.TemporaryDirectory(prefix="bt-adm-pair-") as temp:
            db=Path(temp)/"relay.sqlite"
            Store(db)
            registry=Registry(db)
            def request(raw):
                client, server = socket.socketpair()
                with client, server:
                    client.sendall(raw)
                    client.shutdown(socket.SHUT_WR)
                    handle(server,registry,os.getuid())
                    with client.makefile("rb") as f: return json.loads(f.readline(16_384))
            self.assertEqual(request(b'{\"op\":\"list\"}\n'),{"ok":True,"data":{"feeds":[]}})
            for malformed in (
                b'{\"op\":\"list\",\"op\":\"issue\"}\n', b'{\"op\":\"list\"}\n{}\n',
                b'{\"op\":\"list\"}', b'\xff\n', b'{' + b'x'*2048 + b'}\n',
            ):
                self.assertEqual(request(malformed),{"ok":False,"error":"invalid_request"})
            r=issue(1)
            label="Омск"+chr(0x1f680)
            create=json.dumps({"op":"create","name":label,"space":r.space},ensure_ascii=False)
            response=request(create.encode()+b"\n")
            self.assertEqual(response["data"]["name"],label)
            grant=request(json.dumps({"op":"issue","id":response["data"]["id"],
                                      "space":r.space,"invite":r.invitations[0]}).encode()+b"\n")
            self.assertIsInstance(grant["data"]["expiresAt"],int)

    @unittest.skipIf(os.geteuid()==0,"Production helper intentionally refuses UID 0")
    def test_real_private_socket_daemon(self):
        try:
            with socket.socket(socket.AF_UNIX):
                pass
        except PermissionError as error:
            if error.errno in (errno.EPERM, errno.EACCES) and not os.getenv("BUFER_REQUIRE_LISTENER"):
                self.skipTest("Sandbox prohibits AF_UNIX listener creation; socketpair covered separately")
            raise
        with tempfile.TemporaryDirectory(prefix="bt-adm-sock-") as tmp:
            root=Path(tmp);db=root/"relay.sqlite";sock=root/"control.sock"
            Store(db)
            cmd=[sys.executable,"-B",str(HERE/"admission.py"),"--db",str(db),"--socket",str(sock),
                 "--client-user",pwd.getpwuid(os.getuid()).pw_name]
            with subprocess.Popen(cmd,env={**os.environ,"PYTHONPATH":str(STOCK)},
                                  stdout=subprocess.PIPE,stderr=subprocess.PIPE) as helper:
                def request(raw):
                    with socket.socket(socket.AF_UNIX) as client:
                        client.settimeout(4)
                        client.connect(str(sock));client.sendall(raw)
                        with client.makefile("rb") as f: return json.loads(f.readline(4096))
                try:
                    deadline = time.monotonic()+3
                    while not sock.exists() and helper.poll() is None and time.monotonic()<deadline:
                        time.sleep(0.02)
                    self.assertTrue(sock.exists())
                    self.assertEqual(sock.stat().st_mode & 0o777,0o700)
                    self.assertEqual(request(b'{"op":"list"}\n'),{"ok":True,"data":{"feeds":[]}})
                    self.assertEqual(request(b'{"op":"list","op":"issue"}\n'),
                                     {"ok":False,"error":"invalid_request"})
                    self.assertEqual(request(b'{"op":"list"}\n{"op":"list"}\n'),
                                     {"ok":False,"error":"invalid_request"})
                    self.assertEqual(request(b'{"op":"list","large":"'+b'*'*2048+b'"}\n'),
                                     {"ok":False,"error":"invalid_request"})
                    team=issue(1)
                    create={"op":"create","space":team.space,"name":"Дом"}
                    created=request(json.dumps(create).encode()+b"\n")["data"]
                    granted=request(json.dumps({"op":"issue","id":created["id"],
                                               "space":team.space,"invite":team.invitations[0]}).encode()+b"\n")
                    self.assertIsInstance(granted["data"]["expiresAt"],int)
                    self.assertEqual(Store(db).claim(team.invitations[0],issue(1).invitations[0]),201)
                finally:
                    helper.terminate()
                    stdout,stderr=helper.communicate(timeout=4)
                    self.assertEqual(stdout+stderr,b"")


if __name__ == "__main__":
    unittest.main(verbosity=2)
