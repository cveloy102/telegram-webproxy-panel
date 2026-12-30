"""Owner-only BuferTURN provisioning; no clipboard, room key or relay DB access."""

import json
import os
import re
import socket
import stat
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from flask import abort, jsonify, redirect, render_template, request

DIGEST = re.compile(r"[a-f0-9]{64}", re.ASCII)
FEED_ID = re.compile(r"[a-f0-9]{12}4[a-f0-9]{3}[89ab][a-f0-9]{15}", re.ASCII)
CODE = re.compile(r"(?:ct1|ct2|dt2)\.", re.IGNORECASE | re.ASCII)
HTTPS_ADDRESS = re.compile(r"https://[a-z0-9.-]+(?::[0-9]{1,5})?(?:/[A-Za-z0-9_-]+)*", re.ASCII)
MAX_REPLY = 16384
FILE_CONFIG_VERSION = 1
PANEL_CONFIG_PATH = Path("/etc/relay-panel-buferturn/panel.json")
INSTALLED_SOCKET = "/run/buferturn-admin/control.sock"
ERRORS = {
    "invalid_request": (400, "Проверь название и отпечатки. Полный код сюда не нужен."),
    "not_found": (404, "Лента не найдена. Обнови список."),
    "conflict": (409, "Ключ не от этой ленты, либо название или отпечаток уже используется."),
    "limit_reached": (409, "Достигнут лимит лент, устройств или ожидающих приглашений."),
    "unavailable": (503, "Локальная служба BuferTURN не ответила."),
}


@dataclass(frozen=True)
class Config:
    address: str
    socket_path: str


class Refusal(Exception):
    def __init__(self, error):
        self.code = error


def file_config():
    try:
        # The installer atomically publishes a root-managed, bounded, non-secret
        # file. The panel loads it on the next request without a process restart.
        with os.fdopen(os.open(PANEL_CONFIG_PATH, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
            info = os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o640:
                return "", ""
            raw = f.read(1025)
            if len(raw) > 1024:
                return "", ""
            value = json.loads(raw)
        if (isinstance(value, dict) and set(value) == {"address", "socket"}
                and isinstance(value["address"], str) and value["socket"] == INSTALLED_SOCKET):
            return value["address"], value["socket"]
    except (OSError, ValueError, RecursionError):
        pass
    return "", ""


def config():
    env_address, env_socket = os.getenv("RELAY_BUFER_ADDRESS"), os.getenv("RELAY_BUFER_SOCKET")
    if env_address is not None or env_socket is not None:
        # Preserve existing manual deployments and explicit overrides.
        address, path = env_address or "", env_socket or ""
    else:
        address, path = file_config()
    if (len(address) > 400 or not HTTPS_ADDRESS.fullmatch(address)
            or not path.startswith("/") or len(os.fsencode(path)) > 103
            or ".." in path.split("/") or "\x00" in path):
        return None
    try:
        split = urlsplit(address)
        if split.port == 0 or not all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in split.hostname.split(".")
        ):
            return None
    except (AttributeError, ValueError):
        return None
    return Config(address, path)


def valid_name(value):
    if not isinstance(value, str) or len(value) > 256 or any(
        unicodedata.category(char).startswith("C") for char in value
    ):
        raise Refusal("invalid_request")
    value = unicodedata.normalize("NFC", value.strip())
    if not 1 <= len(value) <= 64 or CODE.search(value):
        raise Refusal("invalid_request")
    return value


def validate(value, pattern):
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise Refusal("invalid_request")
    return value


def fields(actual, expected):
    if not isinstance(actual, dict) or set(actual) != expected:
        raise Refusal("invalid_request")
    return actual


def call(path, message):
    """Fixed local admin protocol. Never forward arbitrary URLs, paths or query strings."""
    payload = (json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(7)
            conn.connect(path)
            conn.sendall(payload)
            with conn.makefile("rb") as stream:
                raw = stream.readline(MAX_REPLY + 1)
        if not raw.endswith(b"\n") or len(raw) > MAX_REPLY:
            raise ValueError()
        reply = json.loads(raw)
        if isinstance(reply, dict):
            if set(reply) == {"ok", "data"} and reply["ok"] is True and isinstance(reply["data"], dict):
                return reply["data"]
            if set(reply) == {"ok", "error"} and reply["ok"] is False:
                error = reply["error"]
                if isinstance(error, str) and error in ERRORS:
                    raise Refusal(error)
    except (OSError, ValueError, RecursionError):
        pass
    raise Refusal("unavailable")


def public_feed(data):
    """Don't reflect any values beyond the feed id and name, even on a bad peer response."""
    try:
        return {"id": validate(data["id"], FEED_ID), "name": valid_name(data["name"])}
    except (KeyError, TypeError, Refusal):
        raise Refusal("unavailable") from None


def register(app, authorized, csrf):
    app.jinja_env.globals["buferturn_installed"] = lambda: config() is not None

    @app.get("/control/buferturn")
    def buferturn_home():
        if not authorized():
            response = redirect("/control/?next=/control/buferturn")
            local = ("127.0.0.1", "::1")
            peer = request.environ.get("werkzeug.proxy_fix.orig", {}).get("REMOTE_ADDR", request.remote_addr)
            forwarded = any(name.lower() == "forwarded" or name.lower().startswith("x-forwarded-")
                            for name in request.headers.keys())
            # Loopback-only deployment probe: confirm the running worker, not
            # its files on disk. Report the mode only, never addresses or values.
            if peer in local and request.remote_addr in local and not forwarded:
                # The existing local installer checks both the exact redirect
                # Location and mode header. Browser/forwarded requests keep next.
                response = redirect("/control/")
                override = any(key in os.environ for key in ("RELAY_BUFER_ADDRESS", "RELAY_BUFER_SOCKET"))
                response.headers["X-Relay-Bufer-Config"] = "manual" if override else "file-v1"
            return response
        return render_template("buferturn.html", csrf=csrf(), installed=config() is not None)

    def perform(action):
        # app.protect enforces owner, exact Origin, CSRF, JSON-object and the migration lock.
        cfg = config()
        if cfg is None:
            abort(404)
        if request.args:
            message = ERRORS["invalid_request"][1]
            return jsonify(error="invalid_request", message=message), 400
        try:
            return action(cfg)
        except Refusal as refused:
            status, message = ERRORS[refused.code]
            return jsonify(error=refused.code, message=message), status

    @app.get("/control/api/buferturn/state")
    def buferturn_state():
        def state(cfg):
            reply = call(cfg.socket_path, {"op": "list"})
            feeds = reply.get("feeds")
            if not isinstance(feeds, list) or len(feeds) > 16:
                raise Refusal("unavailable")
            public = [public_feed(feed) for feed in feeds]
            if len({feed["id"] for feed in public}) != len(public):
                raise Refusal("unavailable")
            return jsonify(address=cfg.address, feeds=public)
        return perform(state)

    @app.post("/control/api/buferturn/feeds")
    def buferturn_create_feed():
        def create(cfg):
            data = fields(request.get_json(silent=True), {"name", "space"})
            message = {"op": "create", "name": valid_name(data["name"]),
                       "space": validate(data["space"], DIGEST)}
            reply = call(cfg.socket_path, message)
            feed = public_feed(reply)
            if reply.get("space") != message["space"] or feed["name"] != message["name"]:
                raise Refusal("unavailable")
            return jsonify(feed), 201
        return perform(create)

    @app.post("/control/api/buferturn/invitations")
    def buferturn_issue_invitation():
        def issue(cfg):
            data = fields(request.get_json(silent=True), {"id", "space", "invite"})
            message = {"op": "issue", "id": validate(data["id"], FEED_ID),
                       "space": validate(data["space"], DIGEST),
                       "invite": validate(data["invite"], DIGEST)}
            if message["space"] == message["invite"]:
                raise Refusal("invalid_request")
            expires = call(cfg.socket_path, message).get("expiresAt")
            if type(expires) is not int or not 1 <= expires <= 8_640_000_000_000_000:
                raise Refusal("unavailable")
            return jsonify(expiresAt=expires), 201
        return perform(issue)
