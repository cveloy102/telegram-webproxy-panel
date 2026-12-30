"""Local test stand. The two personal tables live outside the release assets."""
import base64
import hashlib
import hmac
import os
from pathlib import Path
import secrets
import sqlite3
from contextlib import closing
from flask import Flask, Response, abort, request, jsonify

ROOT = Path(__file__).resolve().parent

def register_icons(app, db_file, authorized, csrf):
    with closing(sqlite3.connect(db_file)) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS device_uploads(
                id TEXT PRIMARY KEY, label TEXT NOT NULL, mime TEXT NOT NULL, data BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS device_choices(
                profile TEXT PRIMARY KEY, icon TEXT NOT NULL, device TEXT NOT NULL);
        """)

    @app.route('/control/api/device-icons', methods=['GET','POST'])
    def device_icons():
        if not authorized():
            abort(403)
        if request.method == 'POST' and not hmac.compare_digest(
                request.headers.get('X-CSRF-Token','').encode(),csrf().encode()):
            abort(403)
        with closing(sqlite3.connect(db_file)) as db, db:
            if request.method == 'GET':
                payload = [dict(id=k, name=name, mime=mime,
                                data=base64.b64encode(raw).decode('ascii'), hash=k[4:])
                           for k,name,mime,raw in db.execute('SELECT id,label,mime,data FROM device_uploads')]
                payload.extend(dict(id=k,icon=icon,device=name)
                               for k,icon,name in db.execute('SELECT profile,icon,device FROM device_choices'))
                return jsonify(payload),200,{'Cache-Control':'no-store'}
            changes = request.get_json()
            if not isinstance(changes,list):
                abort(400)
            for item in changes:
                if not isinstance(item,dict) or not isinstance(item.get('id'),str):
                    abort(400)
                key=item['id']
                if key.startswith('client:'):
                    icon=item.get('icon','')
                    if not isinstance(icon,str) or not isinstance(item.get('device'),str):
                        abort(400)
                    if icon.startswith('img-') and not db.execute('SELECT 1 FROM device_uploads WHERE id=?',(icon,)).fetchone():
                        abort(409)
                    db.execute('INSERT OR REPLACE INTO device_choices VALUES(?,?,?)',(key,icon,item['device']))
                elif key.startswith('img-') and item.get('remove'):
                    db.execute('DELETE FROM device_uploads WHERE id=?',(key,))
                    db.execute("UPDATE device_choices SET icon='' WHERE icon=?",(key,))
                elif key.startswith('img-'):
                    try:
                        raw=base64.b64decode(item['data'],validate=True)
                    except (ValueError,TypeError,KeyError):
                        abort(400)
                    if not raw or key!='img-'+hashlib.sha256(raw).hexdigest():
                        abort(400)
                    db.execute('INSERT OR IGNORE INTO device_uploads VALUES(?,?,?,?)',
                               (key,str(item.get('name','')),str(item.get('mime','')),raw))
                else:
                    abort(400)
        return '',204

def demo_app(data):
    data.mkdir(parents=True,exist_ok=True)
    app=Flask(__name__,static_folder=None)
    token=secrets.token_urlsafe(32)
    def local():
        return request.host.split(':')[0]=='127.0.0.1' and request.remote_addr=='127.0.0.1'
    register_icons(app,data/'panel.sqlite3',lambda:local() and
                   hmac.compare_digest(request.headers.get('X-Preview','').encode(),token.encode()),lambda:token)

    @app.get('/')
    def preview():
        if not local():
            abort(403)
        html=(ROOT/'PanelTURN-Demo.html').read_text('utf8')
        html=html.replace('<!--ICON_SERVER-->',f'<meta name="icon-server" content="{token}">')
        return Response(html,headers={'Cache-Control':'no-store','X-Frame-Options':'DENY'})
    return app

if __name__=='__main__':
    data=Path(os.environ.get('PANELTURN_DEMO_DATA',ROOT.parent/'.panelturn-demo'))
    demo_app(data).run(host='127.0.0.1',port=5096,debug=False)
