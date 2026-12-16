import base64
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time

from flask import request
from werkzeug.serving import make_server

root = Path(os.environ["QA_TEMP"])
host = f'localhost:{os.environ.get("QA_PORT", "14613")}'
data = root / "data"
data.mkdir(mode=0o700, exist_ok=True)
os.environ.update(
    RELAY_DATA=str(data),
    RELAY_USAGE=str(root / "unused-usage"),
    RELAY_MIGRATION_DATA=str(root / "migration"),
    RELAY_BUFER_ADDRESS="https://sync.invalid",
    RELAY_BUFER_SOCKET=str(root / "unused.sock"),
)
password = "Fixture-password-" + secrets.token_urlsafe(12)
recovery = secrets.token_hex(6).upper()
controls = {"password": password, "recovery": recovery}
data.joinpath("auth.json").write_text(json.dumps({"host": host, "session_key": secrets.token_hex(36)}))
with open(root / "controls.json", "x") as f:
    json.dump(controls, f)
os.chmod(root / "controls.json", 0o600)

import app as panel
import buferturn_routes

salt = secrets.token_hex(16)
totp = base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")
with panel.db() as con:
    con.execute("INSERT INTO owner VALUES(1,?,?,?,1,-1)", (salt, panel.password_hash(password, salt), totp))
    con.execute("INSERT INTO recovery VALUES(?)", (panel.recovery_hash(recovery),))

panel.helper = lambda msg: (_ for _ in ()).throw(ValueError("synthetic unrelated helper off"))
def digest(seed):
    return hashlib.sha256(b"clipturn/space/v2:" + bytes([seed]) * 32).hexdigest()

feeds = [
    {"id": "1" * 12 + "4" + "1" * 3 + "8" + "1" * 15, "name": "Fixture A", "space": digest(65)},
    {"id": "2" * 12 + "4" + "2" * 3 + "9" + "2" * 15, "name": "Fixture B", "space": digest(66)},
]

count = {"good": 0, "wrong": 0, "rejected_raw": 0}
def call(_path, payload):
    if payload == {"op": "list"}:
        return {"feeds": feeds}
    assert set(payload) == {"op", "id", "space", "invite"}
    assert payload["op"] == "issue"
    assert all(re.fullmatch(r"[a-f0-9]{64}", payload[key]) for key in ("space", "invite"))
    match = next((f for f in feeds if payload["id"] == f["id"]), None)
    if not match or payload["space"] != match["space"]:
        count["wrong"] += 1
        (root / "counts.json").write_text(json.dumps(count))
        raise buferturn_routes.Refusal("conflict")
    count["good"] += 1
    (root / "counts.json").write_text(json.dumps(count))
    return {"expiresAt": int(time.time() * 1000) + 60000}

buferturn_routes.call = call
@panel.app.before_request
def audit_raw():
    if request.path.startswith("/control/api/buferturn/"):
        raw = request.get_data(cache=True)
        if b"ct2." in raw or b"ct2." in request.query_string:
            count["rejected_raw"] += 1
            (root / "counts.json").write_text(json.dumps(count))
            return "unexpected raw key rejected", 400
@panel.app.get("/qa-stale")
def stale():
    return "<title>Isolated fixture foreground</title><h1>Isolated fixture foreground</h1>"
server = make_server("127.0.0.1", int(host.split(":")[1]), panel.app,
                     ssl_context=(root / "cert.pem", root / "cert-key.pem"), threaded=True)
(root / "fixture.ready").touch()
server.serve_forever()

