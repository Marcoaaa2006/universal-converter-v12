"""測試工具：每個測試開一個獨立伺服器 + 記憶體資料庫 + 可撥快嘅假時鐘。"""
import http.client
import io
import json
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import Store  # noqa: E402
from server import make_server  # noqa: E402


class FakeClock:
    def __init__(self, t=1_800_000_000):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


class Client:
    def __init__(self, port, token=None):
        self.port = port
        self.token = token

    def call(self, method, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        data = json.dumps(body).encode() if body is not None else None
        conn.request(method, path, body=data, headers=headers)
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        try:
            payload = json.loads(raw.decode())
        except ValueError:
            payload = raw.decode()
        return resp.status, payload

    def get(self, path):
        return self.call("GET", path)

    def post(self, path, body=None):
        return self.call("POST", path, body or {})

    def patch(self, path, body):
        return self.call("PATCH", path, body)


class ServerTestCase(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.store = Store(":memory:", clock=self.clock)
        self.log = io.StringIO()
        self.httpd = make_server(self.store, port=0, log_sink=self.log)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.store.close()

    # ---- 常用步驟 ----
    def login(self, name):
        st, res = Client(self.port).post("/api/login", {"display_name": name})
        self.assertEqual(st, 200, res)
        return Client(self.port, res["token"])

    def make_room(self, owner, title="假資料：小組報告", hours=72):
        st, room = owner.post("/api/rooms", {"title": title, "hours": hours})
        self.assertEqual(st, 201, room)
        return room["id"]

    def invite(self, owner, rid, hours=24):
        st, inv = owner.post("/api/rooms/%s/invites" % rid, {"hours": hours})
        self.assertEqual(st, 201, inv)
        return inv

    def join(self, owner, rid, user, token=None):
        """用邀請申請 + 房主批准，令 user 成為成員。"""
        token = token or self.invite(owner, rid)["token"]
        st, req = user.post("/api/invite/%s/request" % token)
        self.assertEqual(st, 201, req)
        st, res = owner.post("/api/rooms/%s/requests/%d/approve" % (rid, req["request_id"]))
        self.assertEqual(st, 200, res)
        return req["request_id"]
