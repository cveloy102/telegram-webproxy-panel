"""Sealed local backup of only the dedicated BuferTURN relay DB plus feed registry."""
import argparse
import contextlib
import datetime
import hashlib
import io
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
import time

# Source IDs for the pinned, unmodified BuferTURN relay 1.0.0.
APPLICATION_ID = 0x4254524E  # BTRN
SCHEMA = 2
RELAY_VERSION = "1.0.0"
RELAY_TABLES = frozenset(("spaces", "clips", "devices", "invites", "retired"))
FEEDS = "panel_v1_feeds"
# Native classic X25519 and the age 1.4 default hybrid X25519 + ML-KEM key.
# Fixed HRPs and lengths exclude passphrases, plugins, and CLI-like strings.
BECH32 = r"[qpzry9x8gf2tvdw0s3jn54khce6mua7l]"
RECIPIENT = re.compile(rf"(?:age1{BECH32}{{58}}|age1pq1{BECH32}{{1952}})", re.ASCII)


def open_db(path):
    return contextlib.closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro",
                                             uri=True, timeout=3))


def validate(db, *, deep=False):
    if (db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID or
            db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA):
        raise ValueError("Not the supported BuferTURN relay database")
    tables = set(row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'"))
    if not RELAY_TABLES <= tables:
        raise ValueError("Incomplete BuferTURN schema")
    if deep and (db.execute("PRAGMA quick_check(1)").fetchall() != [("ok",)] or
                 db.execute("PRAGMA foreign_key_check").fetchone() is not None):
        raise ValueError("BuferTURN snapshot failed integrity validation")
    return FEEDS in tables


def snapshot(source, replica):
    deadline = time.monotonic() + 90

    def progress(_status, _remaining, _total):
        if time.monotonic() >= deadline:
            raise TimeoutError("Online backup timed out")

    with open_db(source) as current:
        validate(current)
        with contextlib.closing(sqlite3.connect(replica)) as copied:
            current.backup(copied, pages=128, progress=progress, sleep=0.1)
    with open_db(replica) as copied:
        return validate(copied, deep=True)


def seal(replica, target, info, recipient):
    with subprocess.Popen(["age", "--encrypt", "--recipient", recipient,
                           "--output", str(target)], stdin=subprocess.PIPE,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
        try:
            # Compression and encryption stream; no plaintext tar on disk.
            with tarfile.open(fileobj=process.stdin, mode="w|gz") as archive:
                item = tarfile.TarInfo("relay.sqlite")
                item.size = replica.stat().st_size
                item.mode = 0o600
                with replica.open("rb") as f:
                    archive.addfile(item, f)
                body = json.dumps(info, sort_keys=True).encode()
                item = tarfile.TarInfo("manifest.json")
                item.size, item.mode = len(body), 0o600
                archive.addfile(item, io.BytesIO(body))
            process.stdin.close()
            if process.wait(timeout=45) != 0:
                raise ValueError("age encryption failed")
        except BaseException:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            raise


def safe_destination(path):
    parent = path.parent
    meta = parent.lstat()
    if (not path.name.endswith(".tar.gz.age") or not stat.S_ISDIR(meta.st_mode) or
            meta.st_uid != os.geteuid() or meta.st_mode & 0o077):
        raise ValueError("Use a new *.tar.gz.age in a directory of mode 0700")
    if os.path.lexists(path):
        raise FileExistsError("Backup destination already exists")


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def backup(db, output, recipient):
    if db.is_symlink() or not db.is_file() or not RECIPIENT.fullmatch(recipient):
        raise ValueError("Use an existing regular relay database and a public age recipient")
    safe_destination(output)
    with tempfile.TemporaryDirectory(prefix=".buferturn-snapshot-", dir=output.parent) as tmp:
        temp = Path(tmp)
        stage = temp / "snapshot.tar.gz.age"
        replica = temp / "replica.sqlite"
        feeds = snapshot(db, replica)
        info = {
            "format": "relay-panel-buferturn-db-backup-v1",
            "sourceRelay": RELAY_VERSION,
            "createdAt": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "containsFeedRegistry": feeds,
            "sha256": digest(replica),
            "bytes": replica.stat().st_size,
        }
        seal(replica, stage, info, recipient)
        stage.chmod(0o600)
        sealed_digest = digest(stage)
        if stage.stat().st_size <= 200:
            raise ValueError("Unexpected empty encrypted archive")
        with stage.open("rb") as f:
            os.fsync(f.fileno())
        # Publish one valid encrypted file atomically, no clobber or cleanup of older archives.
        os.link(stage, output, follow_symlinks=False)
        directory = os.open(output.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        return {"sha256": sealed_digest, "bytes": stage.stat().st_size,
                "containsFeedRegistry": feeds}


def interrupt(_sig, _frame):
    raise InterruptedError


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--recipient", required=True, help="Public age1 recipient, not a private key")
    args = parser.parse_args()
    os.umask(0o077)
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, interrupt)
    try:
        # Only aggregate verification metadata; no path, key, label or profile strings.
        print(json.dumps(backup(args.db, args.output, args.recipient), sort_keys=True))
    except (OSError, sqlite3.Error, ValueError, subprocess.SubprocessError):
        print("BuferTURN backup failed; check the DB, private destination and public age recipient",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
