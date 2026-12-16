"""Opt-in installation of the pinned BuferTURN bridge, separate from Relay Panel updates."""
import contextlib
import grp
import hashlib
import http.client
import json
import os
from pathlib import Path, PurePosixPath
import pwd
import shutil
import stat
import subprocess
import tempfile
import time
import zipfile

VERSION = "1.0.0"
ARCHIVE = f"https://github.com/cveloy102/buferturn-app/releases/download/v{VERSION}/BuferTURN-{VERSION}-server.zip"
SHA256 = "84b2b0f5ebd3e585bb8a75d8bbf5e13764cc916de0d1cb22f908d15e777a9477"
RELAY = Path("/opt/buferturn")
ADMIN = Path("/opt/buferturn-admin")
STATE = Path("/var/lib/buferturn")
SETTINGS = Path("/etc/relay-panel-buferturn")
MARKER = SETTINGS / "installer.json"
PANEL_CONFIG = SETTINGS / "panel.json"
CURRENT = Path("/opt/relay-panel/current/panel/buferturn_routes.py")
CADDY = Path("/etc/caddy/Caddyfile")
SITE = CADDY.parent / "sites.d/relay-panel-buferturn.caddy"
UNITS = Path("/etc/systemd/system")
DROPIN = UNITS / "buferturn.service.d"
SOCKET = "/run/buferturn-admin/control.sock"
RELAY_UNIT = "buferturn.service"
SOCKET_UNIT = "buferturn-admin.socket"
HELPER_UNIT = "buferturn-admin.service"
UNIT_NAMES = (RELAY_UNIT, HELPER_UNIT, SOCKET_UNIT)
PYTHON = "/usr/bin/python3"
CHECK_SOCKET = """
import json,socket,sys
with socket.socket(socket.AF_UNIX) as s:
    s.settimeout(8);s.connect(sys.argv[1]);s.sendall(b'{"op":"list"}\\n')
    with s.makefile('rb') as f:raw=f.readline(16385)
    if len(raw)>16384 or not raw.endswith(b'\\n'):raise SystemExit(1)
    reply=json.loads(raw)
    if reply.get('ok') is not True or not isinstance(reply.get('data',{}).get('feeds'),list):
        raise SystemExit(1)
"""


def exists(path):
    return os.path.lexists(path)


def call(*args, timeout=20, cwd=None, check=True):
    try:
        # Never pass shell strings or relay secrets; do not dump unrelated Caddy config
        # or a socket reply into the panel's installer log.
        result = subprocess.run(args, cwd=cwd, timeout=timeout, capture_output=True, check=False)
    except (OSError, subprocess.TimeoutExpired):
        if not check:
            return None
        raise RuntimeError("Не удалось выполнить подготовку BuferTURN: " + Path(args[0]).name) from None
    if check and result.returncode:
        raise RuntimeError("Команда не завершилась успешно при подготовке BuferTURN: " + Path(args[0]).name)
    return result


def ok(*args, **kwargs):
    result = call(*args, check=False, **kwargs)
    return result is not None and result.returncode == 0


def read_config(path):
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
            info = os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o027:
                return None
            raw = f.read(1025)
            if len(raw) > 1024:
                return None
            result = json.loads(raw)
            return result if isinstance(result, dict) else None
    except (OSError, ValueError, RecursionError):
        return None


def installed():
    """Only our installer-managed configuration, never adopt a manual deployment."""
    value, marker = read_config(PANEL_CONFIG), read_config(MARKER)
    return bool(value and marker and value.get("address") == "https://" + str(marker.get("domain", ""))
                and value.get("socket") == SOCKET and marker.get("version") == VERSION)


def ask_options(setup, options):
    options["buferturn_domain"] = setup.ask(
        "  Отдельный HTTPS-домен BuferTURN (без порта и пути)",
        setup.suggested_domain("buferturn", options["domain"]),
        setup.domain_rule(options, "buferturn_domain"),
    )


def hosts(node):
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "host" and isinstance(value, list):
                yield from (x.lower().rstrip(".") for x in value if isinstance(x, str))
            else:
                yield from hosts(value)
    elif isinstance(node, list):
        for value in node:
            yield from hosts(value)


def conflict(hostname, domain):
    return (hostname == domain or hostname == "*" or
            (hostname.startswith("*.") and domain.endswith(hostname[1:])
             and domain.count(".") == hostname.count(".")))


def caddy_adapt():
    result = call("caddy", "adapt", "--config", str(CADDY), "--adapter", "caddyfile")
    try:
        return json.loads(result.stdout)
    except (TypeError, ValueError):
        raise RuntimeError("Не удалось прочитать действующие маршруты Caddy.") from None


def reserve_files(domain):
    marker = {"domain": domain, "version": VERSION}
    if exists(SETTINGS):
        metadata = SETTINGS.lstat()
        if (not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != 0 or metadata.st_mode & 0o027
                or read_config(MARKER) != marker):
            raise RuntimeError("Найдена другая настройка BuferTURN. Установщик её не перезапишет.")
    elif exists(STATE):
        raise RuntimeError("У BuferTURN уже есть каталог данных. Автоматический перенос не выполняется.")
    if any(exists(path) for path in (RELAY, ADMIN, SITE, DROPIN, Path(SOCKET), *(UNITS / x for x in UNIT_NAMES))):
        raise RuntimeError("Найдены файлы или службы BuferTURN. Установщик не заменяет ручную установку или остатки прерванной.")
    return marker


def panel_mode(panel_domain):
    try:
        with contextlib.closing(http.client.HTTPConnection("127.0.0.1", 8082, timeout=4)) as conn:
            conn.request("GET", "/control/buferturn", headers={"Host": panel_domain, "Connection": "close"})
            with conn.getresponse() as response:
                if response.status != 302 or response.getheader("Location") != "/control/":
                    return None
                return response.getheader("X-Relay-Bufer-Config")
    except (OSError, http.client.HTTPException):
        return None


def require_panel(panel_domain):
    mode = panel_mode(panel_domain)
    if mode == "manual":
        raise RuntimeError("Запущенная панель уже использует ручную настройку BuferTURN. Установщик её не заменит.")
    if mode != "file-v1":
        raise RuntimeError("Запущенная панель не подтвердила поддержку BuferTURN. Сначала обнови или проверь саму панель отдельно.")


def require_free_units():
    for unit in UNIT_NAMES:
        status = call("systemctl", "show", "--property=LoadState", "--value", unit, check=False)
        if status is None or status.stdout.strip() != b"not-found":
            raise RuntimeError("Служба с именем " + unit + " уже существует или её состояние неясно. Установщик её не меняет.")


def preflight(setup, domain, ip, panel_domain):
    try:
        if "FILE_CONFIG_VERSION = 1" not in CURRENT.read_text(encoding="utf-8").splitlines():
            raise ValueError
    except (OSError, ValueError):
        raise RuntimeError("Версия панели ещё не умеет добавлять BuferTURN без перезапуска. Сначала обнови саму панель отдельно.") from None
    require_panel(panel_domain)
    if not CADDY.is_file() or not SITE.parent.is_dir() or not ok("systemctl", "is-active", "--quiet", "caddy"):
        raise RuntimeError("Сначала нужен работающий Caddy панели с отдельными сайтами.")
    if not ok(PYTHON, "-c", "import ensurepip"):
        raise RuntimeError("Нет python3-venv. Установи этот пакет отдельно, затем повтори добавление; установщик BuferTURN не запускает apt на рабочей панели.")
    setup.check_dns(domain, ip)
    setup.check_tcp_port(8765)
    if any(conflict(host, domain) for host in hosts(caddy_adapt())):
        raise RuntimeError("Этот HTTPS-домен уже обслуживается Caddy. Выбери отдельное имя.")
    marker = reserve_files(domain)
    require_free_units()
    account(exists(MARKER), create=False)
    return marker


def extract(archive, target):
    size = archive.stat().st_size
    if size > 100_000 or hashlib.sha256(archive.read_bytes()).hexdigest() != SHA256:
        raise RuntimeError("Архив сервера BuferTURN не совпал с закреплённой версией.")
    target.mkdir(mode=0o755)
    target.chmod(0o755)
    with zipfile.ZipFile(archive) as source:
        entries = source.infolist()
        if not entries or len(entries) > 100 or sum(e.file_size for e in entries) > 1_000_000:
            raise RuntimeError("Неожиданный размер архива BuferTURN.")
        for e in entries:
            p = PurePosixPath(e.filename)
            if not p.parts or p.is_absolute() or ".." in p.parts or "\\" in e.filename or stat.S_ISLNK(e.external_attr >> 16):
                raise RuntimeError("Небезопасный путь в архиве BuferTURN.")
        source.extractall(target)
    for path in target.rglob("*"):
        path.chmod(0o755 if path.is_dir() else 0o644)


def stage(work):
    archive = work / "relay.zip"
    call("curl", "--fail", "--silent", "--show-error", "--location", "--retry", "2",
         "--proto", "=https", "--proto-redir", "=https", "--max-filesize", "100000",
         "--max-time", "50", ARCHIVE, "-o", str(archive), timeout=160)
    release = work / "release"
    extract(archive, release)
    call(PYTHON, "-m", "venv", str(release / ".venv"), timeout=60)
    (release / ".venv").chmod(0o755)
    py = str(release / ".venv/bin/python")
    call(py, "-m", "pip", "--isolated", "--disable-pip-version-check", "install",
         "--only-binary=:all:", "--require-hashes", "-r", str(release / "server/requirements-deploy.txt"),
         timeout=160, cwd=release)
    # A restrictive umask is used by the installer. Everything that the
    # service must import or execute is in this root-owned dedicated tree.
    for path in (release / ".venv").rglob("*"):
        if not path.is_symlink():
            path.chmod(0o755 if path.is_dir() or path.stat().st_mode & stat.S_IXUSR else 0o644)
    return release


def account(allow_existing, create=True):
    try:
        row = pwd.getpwnam("buferturn")
    except KeyError:
        try:
            grp.getgrnam("buferturn")
        except KeyError:
            if create:
                call("useradd", "--system", "--user-group", "--home-dir", str(STATE),
                     "--shell", "/usr/sbin/nologin", "buferturn")
            return
        raise RuntimeError("Одноимённая группа buferturn уже существует; чужие учётки не меняются.") from None
    if (not allow_existing or row.pw_uid == 0 or row.pw_dir != str(STATE)
            or row.pw_shell != "/usr/sbin/nologin" or grp.getgrgid(row.pw_gid).gr_name != "buferturn"):
        raise RuntimeError("Одноимённая учётка buferturn уже существует; чужие учётки не меняются.")


def add_file(path, contents, *, mode=0o644, group=0):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".buferturn-", delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(contents)
            f.flush()
            os.fchown(f.fileno(), 0, group)
            os.fchmod(f.fileno(), mode)
            os.fsync(f.fileno())
            # No clobber and no symlink-following even after the initial check.
            os.link(temp, path, follow_symlinks=False)
        finally:
            temp.unlink(missing_ok=True)


def local_relay():
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        with contextlib.closing(http.client.HTTPConnection("127.0.0.1", 8765, timeout=2)) as conn:
            try:
                conn.request("GET", "/v1/clips")
                response = conn.getresponse()
                if response.status == 401 and response.getheader("WWW-Authenticate") == "Bearer":
                    return
            except (OSError, http.client.HTTPException):
                pass
        time.sleep(0.5)
    raise RuntimeError("Локальная служба BuferTURN не отвечает на 127.0.0.1:8765.")


def public_relay(domain):
    deadline = time.monotonic() + 100
    while time.monotonic() < deadline:
        if ok(str(RELAY / ".venv/bin/python"), "-B", "-m", "server", "check", "https://" + domain,
              cwd=RELAY, timeout=9):
            return
        time.sleep(2)
    raise RuntimeError("BuferTURN не прошёл публичную проверку HTTPS. Проверь DNS, доступность TCP 80/443 и сертификат.")


def site_text(template, domain):
    return template.replace("buferturn.example.com", domain).encode()


def publish_release(release, directories):
    # mkdir is exclusive. Unlike rename(source, destination), it cannot
    # silently replace an empty directory created by a concurrent operator.
    RELAY.mkdir(mode=0o755)
    directories.append(RELAY)
    RELAY.chmod(0o755)
    for child in release.iterdir():
        child.rename(RELAY / child.name)


def install(setup, source, domain, ip, panel_domain):
    domain = setup.domain_name(domain)
    if exists(PANEL_CONFIG):
        if installed() and read_config(MARKER)["domain"] == domain:
            require_panel(panel_domain)
            if not all(ok("systemctl", "is-active", "--quiet", unit) for unit in (RELAY_UNIT, SOCKET_UNIT)):
                raise RuntimeError("BuferTURN уже настроен, но служба не отвечает. Проверь отдельные службы BuferTURN.")
            print("BuferTURN уже настроен. Ничего не изменено.")
            return
        raise RuntimeError("Настройка BuferTURN уже есть. Установщик не переносит ленты между доменами.")
    marker = preflight(setup, domain, ip, panel_domain)
    resume = exists(MARKER)
    template = source / "deploy/buferturn"
    files, directories = [], []
    units_loaded = caddy_touched = False

    def put(path, content, **kwargs):
        add_file(path, content, **kwargs)
        files.append(path)

    def rollback():
        success = True
        if units_loaded:
            for command in (("stop", SOCKET_UNIT, HELPER_UNIT, RELAY_UNIT), ("disable", SOCKET_UNIT, RELAY_UNIT)):
                if not ok("systemctl", *command):
                    success = False
        for path in reversed(files):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                success = False
        for path in reversed(directories):
            try:
                shutil.rmtree(path)
            except OSError:
                success = False
        if units_loaded and not ok("systemctl", "daemon-reload"):
            success = False
        if caddy_touched and not ok("systemctl", "reload", "caddy"):
            success = False
        return success

    print("Подготавливаю отдельную службу BuferTURN. VPN и СВАЛКА не перезапускаются.")
    with tempfile.TemporaryDirectory(prefix=".buferturn-stage-", dir=RELAY.parent) as temp:
        release = stage(Path(temp))
        try:
            if not resume:
                SETTINGS.mkdir(mode=0o750)
                os.chown(SETTINGS, 0, grp.getgrnam("relayadmin").gr_gid)
                SETTINGS.chmod(0o750)
                add_file(MARKER, json.dumps(marker).encode(), mode=0o600)
            account(resume)
            publish_release(release, directories)
            ADMIN.mkdir(mode=0o755)
            directories.append(ADMIN)
            ADMIN.chmod(0o755)
            put(ADMIN / "admission.py", (template / "admission.py").read_bytes())
            unit_dir = template / "systemd"
            require_free_units()
            put(UNITS / RELAY_UNIT, (RELAY / "server/deploy/buferturn.service").read_bytes())
            for unit in (HELPER_UNIT, SOCKET_UNIT):
                put(UNITS / unit, (unit_dir / unit).read_bytes())
            DROPIN.mkdir(mode=0o755)
            directories.append(DROPIN)
            put(DROPIN / "20-resources.conf", (unit_dir / "buferturn.resources.conf").read_bytes())
            call("systemd-analyze", "verify", *(str(UNITS / name) for name in UNIT_NAMES), timeout=35)
            call("systemctl", "daemon-reload")
            units_loaded = True
            call("systemctl", "start", RELAY_UNIT)
            local_relay()
            call("systemctl", "start", SOCKET_UNIT)
            call("runuser", "-u", "relayadmin", "--", PYTHON, "-B", "-c", CHECK_SOCKET, SOCKET)
            put(SITE, site_text((template / "caddy/standalone.caddy.example").read_text(), domain))
            if domain not in set(hosts(caddy_adapt())):
                raise RuntimeError("Caddy не подхватил отдельный сайт BuferTURN; прежняя конфигурация остаётся.")
            call("caddy", "validate", "--config", str(CADDY), "--adapter", "caddyfile")
            caddy_touched = True
            call("systemctl", "reload", "caddy")
            setup.check_dns(domain, ip)
            public_relay(domain)
            call("systemctl", "enable", RELAY_UNIT, SOCKET_UNIT)
            # Publish the UI's config last. Running panel workers pick it up on
            # their next request: no change to the panel service or its database.
            put(PANEL_CONFIG, json.dumps({"address": "https://" + domain, "socket": SOCKET}).encode(),
                mode=0o640, group=grp.getgrnam("relayadmin").gr_gid)
        except (Exception, KeyboardInterrupt):
            if not rollback():
                raise RuntimeError("BuferTURN не завершил настройку и требует ручной проверки новых файлов/служб. База не удалена.") from None
            print("Новые службы и сайт BuferTURN отключены. База не удалена; остальная панель не изменена.")
            raise
    print("BuferTURN готов: https://" + domain + ". В панели открой «Управление → BuferTURN».")
