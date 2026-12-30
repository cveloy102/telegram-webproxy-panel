"""Owner-authenticated qWDTT page: profiles, import link with QR, egress mode. Shares the panel's login,
Origin and CSRF checks; every operation goes to the root controller over its Unix socket."""
import base64
import io
import json
import os
from pathlib import Path
import socket
import qrcode
from flask import abort,jsonify,redirect,render_template,request

SOCKET=os.getenv('RELAY_QWDTT_SOCKET','/run/relay-qwdtt/control.sock')
UNIT=Path(os.getenv('RELAY_QWDTT_UNIT','/etc/systemd/system/relay-qwdtt.service'))
ACTIONS=('create','update','extend','activate','deactivate','delete','unbind','routing')


def installed():
    return UNIT.exists()


def helper(payload):
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
        s.settimeout(40);s.connect(SOCKET)
        s.sendall(json.dumps(payload,ensure_ascii=False).encode()+b'\n');raw=b''
        while not raw.endswith(b'\n'):
            part=s.recv(65536)
            if not part or len(raw)>2**21:raise OSError('Служба управления не ответила')
            raw+=part
    result=json.loads(raw)
    if not result['ok']:raise ValueError(result['error'])
    return result['data']


def register(app,authorized,csrf,profile_deleted=None):
    app.jinja_env.globals['qwdtt_installed']=installed

    @app.get('/control/qwdtt')
    def qwdtt_home():
        if not authorized():return redirect('/control/')
        return render_template('qwdtt.html',csrf=csrf(),installed=installed())

    @app.get('/control/api/qwdtt/state')
    def qwdtt_state():
        try:return jsonify(helper({'op':'status'}))
        except (OSError,ValueError):return jsonify(error='qWDTT не установлен или служба временно недоступна'),503

    @app.post('/control/api/qwdtt/action')
    def qwdtt_action():
        payload=request.get_json(silent=True)
        if not isinstance(payload,dict) or payload.get('op') not in ACTIONS:abort(400)
        try:
            result=helper(payload)
            if profile_deleted and payload.get('op')=='delete':
                profile_deleted('qwdtt',payload.get('id'))
            return jsonify(result)
        except (OSError,ValueError) as e:return jsonify(error=str(e)),400

    @app.post('/control/api/qwdtt/key')
    def qwdtt_key():
        payload=request.get_json(silent=True)
        if not isinstance(payload,dict) or not isinstance(payload.get('id'),str):abort(400)
        try:
            result=helper({'op':'export','id':payload['id']})
            image=qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_L,box_size=6,border=4)
            image.add_data(result['uri']);image.make(fit=True)
            buffer=io.BytesIO();image.make_image().save(buffer,format='PNG')
            response=jsonify(uri=result['uri'],qr=base64.b64encode(buffer.getvalue()).decode())
            response.headers['Cache-Control']='no-store'
            return response
        except (OSError,ValueError) as e:return jsonify(error=str(e)),400
