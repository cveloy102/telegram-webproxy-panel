"""Private admission for an unmodified, pinned BuferTURN 1.0.0 relay (Linux only)."""
import argparse
import json
import os
from pathlib import Path
import pwd
import re
import socket
import sqlite3
import stat
import struct
import sys
import time
import unicodedata
import uuid

# Deliberately pinned to server 1.0.0. _db/_allow/_used implement the relay's
# existing invariants under the very same SQLite write transaction.
from server.pairing import BLOCKED, digest_arg
from server.store import MAX_DEVICES, Store

MAX_REQUEST_BYTES = 2_048
MAX_FEEDS = 16
READ_DEADLINE = 1.5
BACKLOG = 8
LABEL_FORBIDDEN = re.compile(r"(?:ct1|ct2|dt2)\.", re.IGNORECASE)
ID_RE = re.compile(r"[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}")
PEERCRED = struct.Struct("=iII")


class RequestError(Exception):
    """Only these fixed, non-sensitive strings ever go back to the caller."""


def parse_name(value):
    if (not isinstance(value, str) or
            any(unicodedata.category(char).startswith("C") for char in value)):
        raise RequestError("invalid_request")
    name = unicodedata.normalize("NFC", value.strip())
    if not 1 <= len(name) <= 64 or LABEL_FORBIDDEN.search(name):
        raise RequestError("invalid_request")
    return name


def parse_digest(value):
    if not isinstance(value, str):
        raise RequestError("invalid_request")
    try:
        value = digest_arg(value)
    except ValueError:
        raise RequestError("invalid_request") from None
    if value in BLOCKED:
        raise RequestError("invalid_request")
    return value


class PanelStore(Store):
    def __init__(self, path, now_ms=None):
        # Don't invoke Store's bootstrap: it may create a missing database or
        # run purge. The independently started stock relay owns initial setup.
        self.path = Path(path)
        self.now_ms = now_ms or (lambda: time.time_ns() // 1_000_000)
        if self.path.is_symlink() or not self.path.is_file():
            raise ValueError("A dedicated initialized relay DB is required")


class Registry:
    def __init__(self, path, *, now_ms=None):
        self.store = PanelStore(path, now_ms=now_ms)
        # Stock _db refuses foreign or incompatible database IDs/schemas.
        with self.store._db(write=True) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS panel_v1_feeds (
                    id TEXT PRIMARY KEY NOT NULL,
                    name TEXT NOT NULL,
                    name_key TEXT NOT NULL UNIQUE,
                    space TEXT NOT NULL UNIQUE REFERENCES spaces(digest) ON DELETE CASCADE
                )
            """)

    @staticmethod
    def _row(row):
        return dict(zip(("id", "name", "space"), row, strict=True))

    def list(self):
        with self.store._db() as db:
            return {"feeds": [self._row(row) for row in db.execute("""
                SELECT id, name, space FROM panel_v1_feeds ORDER BY name_key, id LIMIT ?
            """, (MAX_FEEDS,))]}

    def create(self, name, space):
        name, space = parse_name(name), parse_digest(space)
        name_key = unicodedata.normalize("NFC", name.casefold())
        with self.store._db(write=True) as db:
            known = db.execute(
                "SELECT id, name, space FROM panel_v1_feeds WHERE name_key=? OR space=?",
                (name_key, space)
            ).fetchall()
            if known:
                if len(known) == 1 and known[0][1:] == (name, space):
                    return self._row(known[0])  # exact retry, no second space
                raise RequestError("conflict")
            # Refuse to adopt or relabel an existing unmanaged/retired space.
            if self.store._used(db, space):
                raise RequestError("conflict")
            if db.execute("SELECT COUNT(*) FROM panel_v1_feeds").fetchone()[0] >= MAX_FEEDS:
                raise RequestError("limit_reached")
            feed_id = uuid.uuid4().hex
            db.execute("INSERT INTO spaces VALUES (?)", (space,))
            db.execute("INSERT INTO panel_v1_feeds VALUES (?, ?, ?, ?)",
                       (feed_id, name, name_key, space))
            return {"id": feed_id, "name": name, "space": space}

    def issue(self, feed_id, space, invite):
        if not isinstance(feed_id, str) or not ID_RE.fullmatch(feed_id):
            raise RequestError("invalid_request")
        space, invite = parse_digest(space), parse_digest(invite)
        with self.store._db(write=True) as db:
            feed = db.execute("SELECT space FROM panel_v1_feeds WHERE id=?",
                              (feed_id,)).fetchone()
            if feed is None:
                raise RequestError("not_found")
            if space != feed[0]:
                raise RequestError("conflict")
            now = self.store.now_ms()
            existing = db.execute(
                "SELECT space, expires, device FROM invites WHERE digest=?",
                (invite,)
            ).fetchone()
            if existing is not None:
                if existing[0] == space and existing[1] > now and existing[2] is None:
                    return {"expiresAt": existing[1]}  # lost response; never extend TTL
                raise RequestError("conflict")
            if self.store._used(db, invite):
                raise RequestError("conflict")
            # Stock allocation expires old grants first. Match its effective
            # limit here for a stable error code without parsing exception text.
            occupied = db.execute("""
                SELECT (SELECT COUNT(*) FROM devices WHERE space=?)
                     + (SELECT COUNT(*) FROM invites WHERE space=? AND device IS NULL AND expires>?)
            """, (space, space, now)).fetchone()[0]
            if occupied >= MAX_DEVICES:
                raise RequestError("limit_reached")
            self.store._allow(db, space, (invite,))
            return {"expiresAt": db.execute("SELECT expires FROM invites WHERE digest=?",
                                           (invite,)).fetchone()[0]}


METHODS = {
    "list": (),
    "create": ("name", "space"),
    "issue": ("id", "space", "invite"),
}


def dispatch(registry, request):
    try:
        op = request.get("op") if isinstance(request, dict) else None
        params = METHODS.get(op) if isinstance(op, str) else None
        if params is None or request.keys() != {"op", *params}:
            raise RequestError("invalid_request")
        method = {"list": registry.list, "create": registry.create, "issue": registry.issue}[op]
        return {"ok": True, "data": method(*(request[k] for k in params))}
    except RequestError as error:
        return {"ok": False, "error": str(error)}
    except (OSError, sqlite3.Error, ValueError):
        return {"ok": False, "error": "unavailable"}


def _decode_pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("Duplicate JSON key")
        obj[key] = value
    return obj


def _read_frame(client):
    deadline = time.monotonic() + READ_DEADLINE
    frame = bytearray()
    while len(frame) <= MAX_REQUEST_BYTES:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        client.settimeout(remaining)
        part = client.recv(min(1024, MAX_REQUEST_BYTES + 1 - len(frame)))
        if not part:
            break
        frame.extend(part)
        if len(frame) > MAX_REQUEST_BYTES:
            break
        if b"\n" in frame:
            line, following = frame.split(b"\n", 1)
            if following:
                break
            return json.loads(line.decode("utf-8"), object_pairs_hook=_decode_pairs)
    raise ValueError("Invalid request frame")


def handle(client, registry, client_uid):
    if PEERCRED.unpack(client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, PEERCRED.size))[1] != client_uid:
        return  # credentials from Linux kernel, not caller JSON, environment or group
    try:
        response = dispatch(registry, _read_frame(client))
    except (ValueError, RecursionError):
        response = {"ok": False, "error": "invalid_request"}
    client.settimeout(1.0)
    client.sendall(json.dumps(response, ensure_ascii=False, separators=(",", ":")).encode() + b"\n")


def serve(listener, registry, client_uid):
    # One short request per connection; no unbounded worker fan-out.
    while True:
        client, _ = listener.accept()
        with client:
            try:
                handle(client, registry, client_uid)
            except OSError:
                continue  # peer closed or timed out; do not log payload or credentials


def inherited_socket():
    if os.environ.get("LISTEN_PID") != str(os.getpid()) or os.environ.get("LISTEN_FDS") != "1":
        raise ValueError("An activated Unix socket is required")
    listener = socket.socket(fileno=3)
    if listener.family != socket.AF_UNIX or not listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN):
        listener.close()
        raise ValueError("Unexpected activation socket type")
    os.set_inheritable(3, False)
    return listener


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--client-user", required=True, help="Local Relay Panel service account")
    parser.add_argument("--socket", type=Path, help="Lab only: new socket in a private directory")
    args = parser.parse_args()
    if os.geteuid() == 0:
        parser.error("Must run under a dedicated non-root service account")
    os.umask(0o077)
    created = False
    try:
        # Validate listener and peer choice before writing any schema.
        uid = pwd.getpwnam(args.client_user).pw_uid
        if uid == 0:
            raise ValueError("Root is not the web panel account")
        if args.socket is None:
            listener = inherited_socket()
        else:
            directory = args.socket.parent
            owner = directory.lstat()
            if not stat.S_ISDIR(owner.st_mode) or owner.st_uid != os.geteuid() or owner.st_mode & 0o077:
                raise ValueError("Unsafe lab socket directory")
            listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            listener.bind(str(args.socket))
            created = True
            listener.listen(BACKLOG)
        with listener:
            serve(listener, Registry(args.db), uid)
    except (KeyError, OSError, sqlite3.Error, ValueError):
        # No connection metadata, invitation/room digests, labels or data.
        print("BuferTURN admission helper unavailable; check service configuration", file=sys.stderr)
        return 1
    finally:
        if created:
            args.socket.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
