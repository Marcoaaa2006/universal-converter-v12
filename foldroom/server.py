"""Foldroom（合頁）本機伺服器。

用法：python3 server.py            （預設 http://127.0.0.1:8765）
      python3 server.py --port 9000 --db 我的測試.db

只聽本機（127.0.0.1），外人連唔到。日誌只記「動作類型 + 結果碼」，
唔記聊天正文、成果卡內容、邀請碼或登入憑證。
"""

import argparse
import json
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from core import AppError, Store  # noqa: E402

STATIC_DIR = os.path.join(HERE, "static")
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
MAX_BODY = 64 * 1024

# (方法, 路徑樣式, 處理函數名, 日誌用名稱)
ROUTES = [
    ("POST", r"/api/login", "login", "login"),
    ("GET", r"/api/me", "me", "me"),
    ("GET", r"/api/rooms", "rooms_list", "rooms.list"),
    ("POST", r"/api/rooms", "rooms_create", "rooms.create"),
    ("GET", r"/api/rooms/(?P<rid>[\w-]+)", "room_detail", "room.detail"),
    ("POST", r"/api/rooms/(?P<rid>[\w-]+)/lock", "room_lock", "room.lock"),
    ("POST", r"/api/rooms/(?P<rid>[\w-]+)/leave", "room_leave", "room.leave"),
    ("GET", r"/api/rooms/(?P<rid>[\w-]+)/invites", "invites_list", "invites.list"),
    ("POST", r"/api/rooms/(?P<rid>[\w-]+)/invites", "invites_create", "invites.create"),
    ("POST", r"/api/rooms/(?P<rid>[\w-]+)/invites/(?P<iid>\d+)/revoke", "invite_revoke",
     "invite.revoke"),
    ("GET", r"/api/rooms/(?P<rid>[\w-]+)/requests", "requests_list", "requests.list"),
    ("POST", r"/api/rooms/(?P<rid>[\w-]+)/requests/(?P<qid>\d+)/(?P<act>approve|reject)",
     "request_decide", "request.decide"),
    ("POST", r"/api/rooms/(?P<rid>[\w-]+)/members/(?P<uid>\d+)/remove", "member_remove",
     "member.remove"),
    ("GET", r"/api/rooms/(?P<rid>[\w-]+)/messages", "messages_list", "messages.list"),
    ("POST", r"/api/rooms/(?P<rid>[\w-]+)/messages", "messages_post", "messages.post"),
    ("GET", r"/api/rooms/(?P<rid>[\w-]+)/cards", "cards_list", "cards.list"),
    ("POST", r"/api/rooms/(?P<rid>[\w-]+)/cards", "cards_create", "cards.create"),
    ("GET", r"/api/rooms/(?P<rid>[\w-]+)/cards/(?P<cid>[\w-]+)", "card_get", "card.get"),
    ("PATCH", r"/api/rooms/(?P<rid>[\w-]+)/cards/(?P<cid>[\w-]+)", "card_update", "card.update"),
    ("GET", r"/api/invite/(?P<tok>[\w-]+)", "invite_info", "invite.info"),
    ("POST", r"/api/invite/(?P<tok>[\w-]+)/request", "invite_request", "invite.request"),
]
COMPILED = [(m, re.compile("^" + p + "$"), h, n) for m, p, h, n in ROUTES]


class Handler(BaseHTTPRequestHandler):
    server_version = "Foldroom/0.3"
    store = None  # type: Store
    log_sink = sys.stderr

    # ---- 安全日誌：唔記路徑參數、唔記正文 ----
    def log_message(self, fmt, *args):  # 覆蓋預設（預設會記完整路徑）
        pass

    def _log(self, route_name, status):
        self.log_sink.write("[foldroom] %s %s -> %d\n" % (self.command, route_name, status))
        self.log_sink.flush()

    def _send(self, status, payload=None, content_type="application/json; charset=utf-8",
              raw=None):
        body = raw if raw is not None else json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; script-src 'self'; style-src 'self'; "
                         "img-src 'self'; connect-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            raise AppError(413, "too_large", "內容太大")
        if length == 0:
            return {}
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise AppError(400, "bad_json", "格式錯誤")
        if not isinstance(data, dict):
            raise AppError(400, "bad_json", "格式錯誤")
        return data

    def _user(self, required=True):
        auth = self.headers.get("Authorization", "")
        token = auth[7:] if auth.startswith("Bearer ") else None
        user = self.store.user_for_token(token)
        if user is None and required:
            raise AppError(401, "login_required", "請先登入")
        return user

    def _dispatch(self):
        path = urlparse(self.path).path
        if self.command == "GET" and path in STATIC_FILES:
            name, ctype = STATIC_FILES[path]
            with open(os.path.join(STATIC_DIR, name), "rb") as f:
                self._send(200, raw=f.read(), content_type=ctype)
            self._log("static", 200)
            return
        route_name = "unknown"
        try:
            for method, rx, handler, name in COMPILED:
                m = rx.match(path)
                if m and method == self.command:
                    route_name = name
                    status, payload = getattr(self, "h_" + handler)(**m.groupdict())
                    self._send(status, payload)
                    self._log(route_name, status)
                    return
            raise AppError(404, "no_route", "搵唔到")
        except AppError as e:
            payload = {"error": e.code, "message": e.message}
            payload.update(e.extra)
            self._send(e.status, payload)
            self._log(route_name, e.status)
        except Exception as e:  # 唔將內容或堆疊寫入日誌
            self._send(500, {"error": "server_error", "message": "伺服器出錯"})
            self.log_sink.write("[foldroom] %s %s -> 500 (%s)\n"
                                % (self.command, route_name, type(e).__name__))

    do_GET = do_POST = do_PATCH = _dispatch

    # ---- handlers ----
    def h_login(self):
        return 200, self.store.dev_login(self._body().get("display_name"))

    def h_me(self):
        u = self._user()
        return 200, {"id": u["id"], "display_name": u["display_name"]}

    def h_rooms_list(self):
        return 200, {"rooms": self.store.list_my_rooms(self._user())}

    def h_rooms_create(self):
        u = self._user()
        b = self._body()
        return 201, self.store.create_room(u, b.get("title"), b.get("hours", 72))

    def h_room_detail(self, rid):
        return 200, self.store.room_detail(self._user(), rid)

    def h_room_lock(self, rid):
        return 200, self.store.lock_room_now(self._user(), rid)

    def h_room_leave(self, rid):
        return 200, self.store.leave_room(self._user(), rid)

    def h_invites_list(self, rid):
        return 200, {"invites": self.store.list_invites(self._user(), rid)}

    def h_invites_create(self, rid):
        u = self._user()
        return 201, self.store.create_invite(u, rid, self._body().get("hours", 24))

    def h_invite_revoke(self, rid, iid):
        return 200, self.store.revoke_invite(self._user(), rid, int(iid))

    def h_requests_list(self, rid):
        return 200, {"requests": self.store.list_requests(self._user(), rid)}

    def h_request_decide(self, rid, qid, act):
        return 200, self.store.decide_request(self._user(), rid, int(qid), act == "approve")

    def h_member_remove(self, rid, uid):
        return 200, self.store.remove_member(self._user(), rid, int(uid))

    def h_messages_list(self, rid):
        q = parse_qs(urlparse(self.path).query)
        try:
            after = int(q.get("after", ["0"])[0])
        except ValueError:
            after = 0
        return 200, self.store.list_messages(self._user(), rid, after)

    def h_messages_post(self, rid):
        u = self._user()
        b = self._body()
        res = self.store.post_message(u, rid, b.get("client_msg_id"), b.get("body"))
        return (200 if res["duplicate"] else 201), res

    def h_cards_list(self, rid):
        return 200, {"cards": self.store.list_cards(self._user(), rid)}

    def h_cards_create(self, rid):
        u = self._user()
        res = self.store.card_from_message(u, rid, self._body().get("message_id"))
        return (201 if res["created"] else 200), res

    def h_card_get(self, rid, cid):
        return 200, self.store.get_card(self._user(), rid, cid)

    def h_card_update(self, rid, cid):
        u = self._user()
        return 200, self.store.update_card(u, rid, cid, self._body())

    def h_invite_info(self, tok):
        return 200, self.store.invite_info(self._user(), tok)

    def h_invite_request(self, tok):
        return 201, self.store.request_join(self._user(), tok)


def make_server(store, host="127.0.0.1", port=8765, log_sink=None):
    handler = type("BoundHandler", (Handler,),
                   {"store": store, "log_sink": log_sink or sys.stderr})
    return ThreadingHTTPServer((host, port), handler)


def main():
    ap = argparse.ArgumentParser(description="Foldroom 本機原型伺服器")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--db", default=os.path.join(HERE, "foldroom-local.db"))
    args = ap.parse_args()
    store = Store(args.db)
    httpd = make_server(store, port=args.port)
    print("合頁 Foldroom 本機原型已啟動： http://127.0.0.1:%d" % args.port)
    print("（只限本機；全部係假資料。按 Control + C 停止）")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")


if __name__ == "__main__":
    main()
