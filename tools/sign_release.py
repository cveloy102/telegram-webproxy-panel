"""Package a local Git tag without publishing anything."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'panel'))
from updater import REPO, version


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tag')
    parser.add_argument('private_key', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    version(args.tag)
    revision = git('rev-parse', '--verify', 'refs/tags/' + args.tag + '^{commit}').decode().strip()
    if ("VERSION='" + args.tag[1:] + "'").encode() not in git('show', revision+':installer.py').splitlines():
        raise SystemExit('Tag does not match installer.VERSION')
    key = args.private_key.resolve(strict=True)
    if ROOT in key.parents:
        raise SystemExit('Keep signing keys outside the repository')
    public = subprocess.check_output(['openssl', 'pkey', '-in', str(key), '-pubout'])
    if public.splitlines() != git('show', revision+':panel/release.pub').splitlines():
        raise SystemExit('Signing key does not match the public key in this release')
    out = args.destination
    out.mkdir(mode=0o700)
    archive = out / 'relay.tar.gz'
    archive.write_bytes(git('archive', '--format=tar.gz', revision))
    meta = dict(repository=REPO, tag=args.tag, revision=revision,
                sha256=hashlib.sha256(archive.read_bytes()).hexdigest())
    manifest = out / 'relay.json'
    manifest.write_bytes(json.dumps(meta, sort_keys=True).encode())
    subprocess.run(['openssl', 'pkeyutl', '-sign', '-rawin', '-inkey', str(key),
                    '-in', str(manifest), '-out', str(out / 'relay.sig')], check=True)


if __name__ == '__main__':
    main()
