#!/usr/bin/env bash
set -euo pipefail
umask 077
args=("$@")
if [[ "$#" -ne 2 ]]; then echo "usage: $0 EXACT_SOURCE_DIR headless-or-headed"; exit 2; fi
repo="$(cd "$1" && pwd -P)"
mode="$2"
[[ "$mode" = headless || "$mode" = headed ]]
self="$(cd "$(dirname "$0")" && pwd -P)"
D="$(mktemp -d)"
F='' C=''
cleanup() {
  for p in "$C" "$F"; do [[ -z "$p" ]] || kill "$p" 2>/dev/null || true; done
  for p in "$C" "$F"; do [[ -z "$p" ]] || wait "$p" 2>/dev/null || true; done
  if [[ -n "$D" && -d "$D" ]]; then rm -rf -- "$D"; fi
}
trap cleanup EXIT
export QA_TEMP="$D" QA_PORT=14613
export HOME="$D/home" XDG_CONFIG_HOME="$D/home/config" XDG_DATA_HOME="$D/home/share" XDG_CACHE_HOME="$D/home/cache" XDG_RUNTIME_DIR="$D/runtime"
mkdir -m 700 -p "$HOME/.pki/nssdb" "$XDG_RUNTIME_DIR" "$D/profile"
openssl req -x509 -newkey rsa:2048 -nodes -sha256 -days 2 -subj /CN=BuferChromeQaLocalCA -addext 'basicConstraints=critical,CA:TRUE' -keyout "$D/cert-ca-key.pem" -out "$D/cert-ca.pem" 2>/dev/null
openssl req -newkey rsa:2048 -nodes -sha256 -subj /CN=localhost -keyout "$D/cert-key.pem" -out "$D/cert.csr" 2>/dev/null
printf 'subjectAltName=DNS:localhost,IP:127.0.0.1\nextendedKeyUsage=serverAuth\n' > "$D/cert-ext"
openssl x509 -req -sha256 -days 2 -CA "$D/cert-ca.pem" -CAkey "$D/cert-ca-key.pem" -in "$D/cert.csr" -extfile "$D/cert-ext" -out "$D/cert.pem" 2>/dev/null
certutil -N --empty-password -d "sql:$HOME/.pki/nssdb"
certutil -A -d "sql:$HOME/.pki/nssdb" -t 'C,,' -n BuferChromeQaLocalCA -i "$D/cert-ca.pem"
PYTHONPATH="$repo/panel" "${QA_PYTHON:-/usr/bin/python3}" "$self/fixture.py" > "$D/server.log" 2>&1 &
F=$!
for _ in $(seq 1 40); do [[ ! -e "$D/fixture.ready" ]] || break; kill -0 "$F" 2>/dev/null || break; sleep .25; done
test -e "$D/fixture.ready" || { echo "fixture server did not start"; exit 1; }
chrome="${QA_CHROME:-google-chrome}"
modeflags=(--ozone-platform=x11)
[[ "$mode" = headed ]] || modeflags=(--headless=new)
"$chrome" "${modeflags[@]}" --disable-gpu --remote-debugging-address=127.0.0.1 --remote-debugging-port=0 --user-data-dir="$D/profile" --no-first-run --no-default-browser-check --window-position=0,0 --window-size=1400,870 --password-store=basic --lang=en-US --disable-background-networking --disable-sync --disable-component-update --disable-domain-reliability --proxy-server=http://127.0.0.1:1 --proxy-bypass-list=localhost,127.0.0.1 --host-resolver-rules='MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1' about:blank > "$D/chrome.log" 2>&1 &
C=$!
for _ in $(seq 1 80); do [[ ! -s "$D/profile/DevToolsActivePort" ]] || break; kill -0 "$C" 2>/dev/null || break; sleep .25; done
test -s "$D/profile/DevToolsActivePort" || { printf 'Chrome could not start with default sandbox; diagnostic classes only:\n'; grep -Eio '(zygote|sandbox|permission denied|missing X server|X connection|fatal)' "$D/chrome.log" | sort | uniq -c || true; exit 1; }
printf "Browser: "; "$chrome" --version 2>/dev/null; printf "Mode: %s\n" "$mode"
node "$self/check.cjs" "$mode"

