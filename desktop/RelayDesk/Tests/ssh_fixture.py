"""Loopback-only SSH server. Never evaluates received commands."""
import sys, socket, threading, json, pathlib, tempfile
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'out'/'ssh-test'))
import paramiko
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.hazmat.primitives import serialization

key = paramiko.RSAKey.generate(2048)
userkey = paramiko.RSAKey.generate(2048)
ready=threading.Event()
class Server(paramiko.ServerInterface):
    def get_allowed_auths(self, username): return 'publickey,password'
    def check_auth_password(self,username,password):
        return paramiko.AUTH_SUCCESSFUL if password=='fixture' else paramiko.AUTH_FAILED
    def check_auth_publickey(self,username,k):
        return paramiko.AUTH_SUCCESSFUL if k==userkey else paramiko.AUTH_FAILED
    def check_channel_request(self,kind,chanid):return paramiko.OPEN_SUCCEEDED
    def check_channel_exec_request(self,ch,cmd):
        if b'json.load(sys.stdin)' not in cmd:return False
        ready.set()
        return True

with tempfile.TemporaryDirectory() as folder,socket.socket() as sock:
    filename=str(pathlib.Path(folder)/'key')
    if 'ed25519' in sys.argv:
        private=ed25519.Ed25519PrivateKey.generate()
        pathlib.Path(filename).write_bytes(private.private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.OpenSSH,serialization.BestAvailableEncryption(b'local-test')))
        userkey=paramiko.Ed25519Key.from_private_key_file(filename,password='local-test')
    else:
        userkey.write_private_key_file(filename,password='local-test')
    sock.bind(('127.0.0.1',0))
    sock.listen()
    sock.settimeout(12)
    print(sock.getsockname()[1],flush=True)
    print(filename,flush=True)
    ui='panel' in sys.argv or 'empty' in sys.argv
    if ui:print(key.fingerprint,flush=True)
    for i in range(2 if ui else 4):
        conn,_=sock.accept()
        ready.clear()
        with paramiko.Transport(conn) as tr:
            tr.add_server_key(key)
            try:
                tr.start_server(server=Server())
                channel=tr.accept(timeout=6)
                if not channel or not ready.wait(5):continue
                data=channel.makefile('rb').read()
                code,q=json.loads(data)
                assert 'def dispatch(' in code and q=={'op':'inspect'} and b'local-test' not in data
                channel.sendall(b'{"role":"new","job":{}}\n' if 'empty' in sys.argv else
                                b'{"role":"panel","domain":"test.example","phase":"complete","version":"0.7.0","job":{}}\n')
                channel.send_exit_status(0)
                channel.shutdown_write()
                channel.close()
                if ui:tr.join(2)
            except (EOFError,ConnectionError,paramiko.SSHException):
                if i in (1,3):raise


