# Components and attribution

This repository contains its own installer, control panel, and optional relay accounting additions. It does not bundle the upstream relay or MTProxy repositories or redistribute them under the project's MIT license.

| Component | Source | Handling |
|---|---|---|
| Telegram WEB relay | https://github.com/telegramdesktop/tproxy-server | Downloaded at the commit in `installer.py`, verified by SHA-256, then patched locally for accounting. Consult upstream for its terms. |
| MTProxy | https://github.com/TelegramMessenger/MTProxy | Downloaded at a fixed commit and built locally. GNU GPL v2 terms apply to that component; see upstream license. |
| AdGuard Home | https://github.com/AdguardTeam/AdGuardHome/releases/tag/v1.0.2 | Optional DNS add-on only. Upstream Linux amd64 executable (GPL v3), downloaded separately, verified by SHA-256; LICENSE.txt retained alongside it. |
| HaGeZi DNS blocklists | https://github.com/hagezi/dns-blocklists/tree/5762b9e986cafb3bb7131de60af5bfaa2629e531 | Optional Adblock snapshot chosen at installation. Pinned revision and SHA-256 per list. Upstream header retained; see [upstream license](https://github.com/hagezi/dns-blocklists/blob/5762b9e986cafb3bb7131de60af5bfaa2629e531/LICENSE). |
| Caddy | https://github.com/caddyserver/caddy | Ubuntu package; upstream Apache-2.0. |
| Hysteria 2 | https://github.com/HyNetworks/hysteria | Optional official binary pinned with SHA-256 in `hysteria_install.py`; upstream MIT. |
| age | https://github.com/FiloSottile/age | Ubuntu package for X25519 encrypted snapshots; upstream BSD-3-Clause. |
| rclone | https://rclone.org/ | Ubuntu package for Google Drive uploads; upstream MIT. |
| Flask / Werkzeug | https://palletsprojects.com/ | Ubuntu packages; upstream BSD licenses. |
| Gunicorn | https://github.com/benoitc/gunicorn | Ubuntu package; upstream MIT license. |
| python-qrcode / Pillow | https://github.com/lincolnloop/python-qrcode / https://python-pillow.org/ | Ubuntu packages; see respective upstream licenses. |
| Go / gorilla/websocket | https://go.dev/ / https://github.com/gorilla/websocket | Build tool and relay dependency; see respective upstream licenses. |

Service definitions in `units.py` are project-specific. The accounting patch is maintained against one upstream commit; upstream updates require a reviewed patch and new checksums, not an unreviewed download of the latest branch.

Telegram is a trademark of its respective owner. This independent project does not imply affiliation or endorsement.

AmneziaWG 3.1 uses the official [amneziawg-go](https://github.com/amnezia-vpn/amneziawg-go) (MIT) and [amneziawg-tools](https://github.com/amnezia-vpn/amneziawg-tools) (GPL-2.0). Both source archives and the Go toolchain are pinned by SHA-256 in `amnezia_install.py`. Their licenses remain available in the upstream source trees; project code does not incorporate these implementations.

qWDTT (optional) is built from [SpaceNeuroX/proxy-turn-vk-android](https://github.com/SpaceNeuroX/proxy-turn-vk-android) (GNU GPL v3) at the commit pinned by SHA-256 in `qwdtt_install.py`, with the same Go toolchain as AmneziaWG. The installer replaces one upstream file (`server/optimization.go`) so the server keeps the host TCP settings; the server runs as a separate program and project code does not incorporate it. Its license remains available in the upstream source tree.
