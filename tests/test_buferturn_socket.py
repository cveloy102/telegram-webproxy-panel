import errno
import io
import json
from pathlib import Path
import socket
import sys
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "panel"))
import buferturn_routes as panel


class PanelAdmissionSocketTest(unittest.TestCase):
    def exchange(self, reply, expected):
        with tempfile.TemporaryDirectory(prefix="bt-route-", dir="/tmp") as work:
            path = str(Path(work) / "control.sock")
            request = []
            try:
                listener = socket.socket(socket.AF_UNIX)
            except OSError as error:
                if error.errno in (errno.EPERM, errno.EAFNOSUPPORT):
                    self.skipTest("Executor does not permit Unix sockets")
                raise
            with listener:
                listener.bind(path)
                listener.listen(1)
                def peer():
                    with listener.accept()[0] as conn:
                        with conn.makefile("rb") as stream:
                            request.append(json.loads(stream.readline()))
                        conn.sendall(reply)
                worker = threading.Thread(target=peer, daemon=True)
                worker.start()
                try:
                    if isinstance(expected, str):
                        with self.assertRaises(panel.Refusal) as error:
                            panel.call(path, {"op":"list"})
                        self.assertEqual(error.exception.code, expected)
                    else:
                        self.assertEqual(panel.call(path, {"op":"list"}), expected)
                finally:
                    worker.join(timeout=2)
                self.assertFalse(worker.is_alive())
                self.assertEqual(request, [{"op":"list"}])

    def test_bounded_utf8_socket_response_and_known_refusals(self):
        feed = {"id":"0"*12+"4000"+"8"+"0"*15, "name":"🎞"*64, "space":"a"*64}
        data = {"feeds":[feed] * 16}
        self.exchange((json.dumps({"ok":True,"data":data})+"\n").encode(), data)
        self.exchange(b'{"ok":false,"error":"conflict"}\n', "conflict")
        self.exchange(b'{"ok":false,"error":"ct2.do-not-reflect"}\n', "unavailable")
        self.exchange(b'{"ok":true,"data":[]}', "unavailable")
        self.exchange(b'{"ok":1,"data":{}}\n', "unavailable")
        self.exchange(b'{"ok":true,"data":{}}', "unavailable")
        self.exchange(b'x'*(panel.MAX_REPLY+1), "unavailable")

    def test_request_has_only_named_contract_and_maximum_feed_names_fit(self):
        # Also exercises the exact framing where the CI process has no AF_UNIX permission.
        feed = {"id":"0"*12+"4000"+"8"+"0"*15, "name":"🎞"*64, "space":"a"*64}
        data = {"feeds":[feed] * 16}
        frame = (json.dumps({"ok":True,"data":data})+"\n").encode()
        self.assertGreater(len(frame), 4096)
        client = MagicMock()
        client.__enter__.return_value = client
        client.makefile.return_value = io.BytesIO(frame)
        request = {"op":"list"}
        with patch.object(panel.socket, "socket", return_value=client) as factory:
            self.assertEqual(panel.call("/run/buferturn/control.sock", request), data)
            factory.assert_called_once_with(socket.AF_UNIX, socket.SOCK_STREAM)
            client.connect.assert_called_once_with("/run/buferturn/control.sock")
            client.sendall.assert_called_once_with(b'{"op":"list"}\n')

    def test_config_disallows_tokens_http_and_invalid_local_paths(self):
        good = "https://panel.example/buferturn"
        with patch.dict("os.environ",{"RELAY_BUFER_ADDRESS":good,"RELAY_BUFER_SOCKET":"/run/admin/control.sock"}):
            self.assertEqual(panel.config().address,good)
            for bad in ("http://panel.example","https://user@panel.example","https://panel.example:99999",
                        good+"?token=yes",good+"#hash",good+"/..","https://-bad.example",good+"%2fother","https://a..b"):
                with self.subTest(address=bad),patch.dict("os.environ",{"RELAY_BUFER_ADDRESS":bad}):
                    self.assertIsNone(panel.config())
            for bad in ("a.sock","/run/../etc/bad","/run/"+("x"*102)):
                with self.subTest(path=bad),patch.dict("os.environ",{"RELAY_BUFER_SOCKET":bad}):
                    self.assertIsNone(panel.config())
