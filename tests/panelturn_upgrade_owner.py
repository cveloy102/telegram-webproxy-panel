"""Production Flask setup -> legacy database on candidate -> baseline code rollback.

Usage: python tests/panelturn_upgrade_owner.py PATH_TO_BASELINE_TREE PATH_TO_CANDIDATE_TREE
Both trees are immutable Git archives. Only the temporary directory is written.
This is application/database compatibility, NOT installer rollback or a VPS test.
"""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time

HOST = 'stage.example.test'
ORIGIN = 'https://' + HOST
CSRF = re.compile(r'<input[^>]*\bname="csrf"\s+value="([^"]+)"')
PASS = 'stand-only-long-owner-password'


def stage(tree, state, phase):
    os.environ.update(RELAY_TEST='1', RELAY_DATA=str(state), RELAY_USAGE=str(state/'usage.json'),
                      RELAY_MIGRATION_DATA=str(state/'migration'), RELAY_BACKUP_SOCKET=str(state/'offline'), RELAY_BUFER_ADDRESS='')
    sys.path.insert(0, str(tree/'panel'))
    sys.path.insert(1, str(tree))
    if phase == 'base':
        (state/'auth.json').write_text(json.dumps(dict(host=HOST, session_key=secrets.token_hex(32),
            setup_hash=hashlib.sha256(b'lab-code').hexdigest(), setup_expires=time.time()+3600)))
    import app as panel
    client=panel.app.test_client()

    def token():
        page=client.get('/control/',base_url=ORIGIN,follow_redirects=True)
        assert page.status_code == 200
        match=CSRF.search(page.get_data(as_text=True))
        assert match, 'no first-party CSRF input in auth page'
        return match.group(1)

    def form(path, **values):
        return client.post('/control/'+path, base_url=ORIGIN, headers={'Origin':ORIGIN},
                           data=dict(values,csrf=token()))

    def owner_digest():
        with contextlib.closing(sqlite3.connect(state/'panel.sqlite3')) as con:
            parts=[
                con.execute('SELECT id,salt,hash,totp,verified FROM owner ORDER BY id').fetchall(),
                con.execute('SELECT hash FROM recovery ORDER BY hash').fetchall(),
                con.execute('SELECT * FROM settings ORDER BY id').fetchall(),
                con.execute("SELECT id,time,profile,kind,text,ack FROM events WHERE profile='lab'").fetchall(),
            ]
            assert con.execute('PRAGMA quick_check').fetchone()==('ok',)
            assert len(parts[0])==1 and parts[0][0][-1]==1 and len(parts[1])==10
            assert len(parts[2])==1 and len(parts[3])==1
        return hashlib.sha256(json.dumps(parts).encode()).hexdigest()

    if phase=='base':
        assert form('setup',code='lab-code',password=PASS).status_code==302
        # A previous (still valid) timestep enables a fresh login immediately after upgrade.
        n=int(time.time())//30-1
        seed=panel.owner()['totp']
        assert form('enroll',otp=panel.otp(seed,n)).status_code==200
        with contextlib.closing(sqlite3.connect(state/'panel.sqlite3')) as con, con:
            con.execute('UPDATE settings SET minutes=17 WHERE id=1')
            con.execute("INSERT INTO events(time,profile,kind,text,ack) VALUES(1700000000,'lab','fixture','baseline',1)")
        (state/'legacy-digest').write_text(owner_digest())
        return

    assert owner_digest() == (state/'legacy-digest').read_text(), 'owner/recovery/settings/event changed'
    # TOTP replay is intentional here: it must fail despite previously working on baseline.
    previous=panel.owner()['last_step']
    seed=panel.owner()['totp']
    reused=panel.otp(seed,previous)
    assert form('login',password=PASS,otp=reused).status_code==400
    # Production accepts previous/current/next step. Baseline enrolled at -1;
    # candidate and rollback can each log in immediately without patching clocks.
    now=max(previous+1,int(time.time())//30)
    good=panel.otp(seed,now)
    assert form('login',password=PASS,otp=good).status_code==302
    assert client.get('/control/updates',base_url=ORIGIN).status_code==200
    assert owner_digest()==(state/'legacy-digest').read_text()
    if phase=='candidate':
        reply=client.get('/control/api/device-icons',base_url=ORIGIN)
        assert reply.status_code==200 and len(reply.get_json()['icons'])>0
        with contextlib.closing(sqlite3.connect(state/'panel.sqlite3')) as con:
            found={row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            assert {'pt_images','pt_devices'}<=found
    else:
        assert client.get('/control/api/device-icons',base_url=ORIGIN).status_code==404


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline',type=Path); parser.add_argument('candidate',type=Path)
    parser.add_argument('--phase',choices=['base','candidate','rollback'])
    parser.add_argument('--state',type=Path)
    args=parser.parse_args()
    base,candidate=args.baseline.resolve(),args.candidate.resolve()
    if args.phase:
        stage(candidate if args.phase=='candidate' else base,args.state,args.phase)
        return
    with tempfile.TemporaryDirectory(prefix='panelturn-lab-owner-') as tmp:
        for phase in ('base','candidate','rollback'):
            subprocess.run([sys.executable,'-B',str(Path(__file__).resolve()),str(base),str(candidate),
                            '--phase',phase,'--state',tmp],check=True)
            print('PASS:',phase,flush=True)
    print('PASS: unchanged owner + 2FA, recovery, settings and historical event across all 3 processes')


if __name__=='__main__':
    main()

