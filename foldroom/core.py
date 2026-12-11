"""Foldroom（合頁）v0.3.0-draft 核心邏輯。

所有權限判斷都喺呢度（伺服器）做，唔靠畫面隱藏按鈕。
只用 Python 標準庫 + SQLite 本機資料庫，方便喺 Mac 直接跑。
"""

import json
import re
import secrets
import sqlite3
import threading
import time
from typing import Callable, Dict, List, Optional
from urllib.parse import urlparse

MAX_MEMBERS = 10
ROOM_HOURS_MIN, ROOM_HOURS_MAX = 1, 24 * 14
INVITE_HOURS_MIN, INVITE_HOURS_MAX = 1, 24 * 7
MSG_MAX_LEN = 2000
RATE_WINDOW_SEC, RATE_MAX_MSGS = 10, 8
COLUMNS = ("idea", "todo", "decided")  # 構思／待辦／已定
CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
URL_RE = re.compile(r"https?://[^\s<>\"']+")


class AppError(Exception):
    def __init__(self, status: int, code: str, message: str, extra: Optional[dict] = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra or {}


SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, display_name TEXT NOT NULL, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(
  token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS rooms(
  id TEXT PRIMARY KEY, title TEXT NOT NULL, owner_id INTEGER NOT NULL REFERENCES users(id),
  created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL, max_members INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS members(
  room_id TEXT NOT NULL REFERENCES rooms(id), user_id INTEGER NOT NULL REFERENCES users(id),
  role TEXT NOT NULL, joined_at INTEGER NOT NULL, left_at INTEGER,
  PRIMARY KEY(room_id, user_id));
CREATE TABLE IF NOT EXISTS invites(
  id INTEGER PRIMARY KEY, room_id TEXT NOT NULL REFERENCES rooms(id), token TEXT NOT NULL UNIQUE,
  created_by INTEGER NOT NULL, created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL,
  revoked_at INTEGER);
CREATE TABLE IF NOT EXISTS join_requests(
  id INTEGER PRIMARY KEY, room_id TEXT NOT NULL REFERENCES rooms(id),
  user_id INTEGER NOT NULL REFERENCES users(id), invite_id INTEGER NOT NULL REFERENCES invites(id),
  status TEXT NOT NULL, created_at INTEGER NOT NULL, decided_at INTEGER, decided_by INTEGER);
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY, room_id TEXT NOT NULL REFERENCES rooms(id),
  user_id INTEGER NOT NULL REFERENCES users(id), client_msg_id TEXT NOT NULL,
  body TEXT NOT NULL, created_at INTEGER NOT NULL,
  UNIQUE(room_id, user_id, client_msg_id));
CREATE TABLE IF NOT EXISTS cards(
  id TEXT PRIMARY KEY, room_id TEXT NOT NULL REFERENCES rooms(id),
  source_message_id INTEGER UNIQUE REFERENCES messages(id),
  title TEXT NOT NULL, why TEXT NOT NULL DEFAULT '', column_key TEXT NOT NULL,
  assignee TEXT NOT NULL DEFAULT '', due TEXT NOT NULL DEFAULT '',
  link_url TEXT NOT NULL DEFAULT '', link_kind TEXT NOT NULL DEFAULT '',
  version INTEGER NOT NULL, created_by INTEGER NOT NULL, created_at INTEGER NOT NULL,
  updated_by INTEGER NOT NULL, updated_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS card_history(
  id INTEGER PRIMARY KEY, card_id TEXT NOT NULL REFERENCES cards(id), version INTEGER NOT NULL,
  changed_by INTEGER NOT NULL, changed_at INTEGER NOT NULL, fields TEXT NOT NULL);
"""


def classify_link(url: str) -> str:
    """只睇網址分類，唔會連去外部網站、唔取內容、唔改分享權限。"""
    try:
        p = urlparse(url)
    except ValueError:
        return ""
    host = (p.hostname or "").lower()
    path = p.path or ""
    if host == "docs.google.com":
        if path.startswith("/document"):
            return "Google Docs"
        if path.startswith("/spreadsheets"):
            return "Google Sheets"
        if path.startswith("/presentation"):
            return "Google Slides"
        return "Google 文件"
    if host == "drive.google.com":
        return "Google Drive"
    if host.endswith(".sharepoint.com") or host in ("onedrive.live.com", "1drv.ms") \
            or host.endswith("office.com") or host.endswith("office365.com"):
        return "Microsoft 365"
    return "其他連結"


def _clean_text(value, field: str, max_len: int, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise AppError(400, "bad_input", "「%s」格式唔啱" % field)
    value = value.strip()
    if required and not value:
        raise AppError(400, "bad_input", "「%s」唔可以留空" % field)
    if len(value) > max_len:
        raise AppError(400, "bad_input", "「%s」太長（最多 %d 字）" % (field, max_len))
    return value


def _clean_int(value, field: str, lo: int, hi: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AppError(400, "bad_input", "「%s」要係數字" % field)
    value = int(value)
    if value < lo or value > hi:
        raise AppError(400, "bad_input", "「%s」要喺 %d 至 %d 之間" % (field, lo, hi))
    return value


class Store:
    def __init__(self, db_path: str = ":memory:", clock: Callable[[], float] = time.time):
        self.clock = clock
        self.lock = threading.RLock()
        self.db = sqlite3.connect(db_path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    # ---------- helpers ----------
    def now(self) -> int:
        return int(self.clock())

    def _tx(self):
        store = self

        class _Tx:
            def __enter__(self_):
                store.lock.acquire()
                store.db.execute("BEGIN IMMEDIATE")
                return store.db

            def __exit__(self_, exc_type, exc, tb):
                try:
                    store.db.execute("ROLLBACK" if exc_type else "COMMIT")
                finally:
                    store.lock.release()
                return False

        return _Tx()

    def _one(self, sql, args=()):
        return self.db.execute(sql, args).fetchone()

    def _all(self, sql, args=()):
        return self.db.execute(sql, args).fetchall()

    def _room(self, room_id) -> sqlite3.Row:
        room = self._one("SELECT * FROM rooms WHERE id=?", (room_id,))
        if room is None:
            raise AppError(404, "not_found", "搵唔到呢間房，或者你冇權限睇")
        return room

    def _is_expired(self, room) -> bool:
        return self.now() >= room["expires_at"]

    def _active_member(self, room_id, user_id):
        return self._one(
            "SELECT * FROM members WHERE room_id=? AND user_id=? AND left_at IS NULL",
            (room_id, user_id))

    def _require_member(self, room_id, user) -> sqlite3.Row:
        room = self._one("SELECT * FROM rooms WHERE id=?", (room_id,))
        # 非成員同「房唔存在」回覆一樣，唔洩露房間存在
        if room is None or self._active_member(room_id, user["id"]) is None:
            raise AppError(404, "not_found", "搵唔到呢間房，或者你冇權限睇")
        return room

    def _require_owner(self, room_id, user) -> sqlite3.Row:
        room = self._require_member(room_id, user)
        if room["owner_id"] != user["id"]:
            raise AppError(403, "owner_only", "只有房主可以做呢個動作")
        return room

    def _require_writable(self, room):
        if self._is_expired(room):
            raise AppError(423, "room_locked", "房間已到期鎖上，唔可以再改")

    def _active_count(self, room_id) -> int:
        return self._one(
            "SELECT COUNT(*) c FROM members WHERE room_id=? AND left_at IS NULL", (room_id,))["c"]

    def _room_view(self, room, user_id) -> dict:
        return {
            "id": room["id"], "title": room["title"],
            "expires_at": room["expires_at"], "expired": self._is_expired(room),
            "is_owner": room["owner_id"] == user_id,
            "member_count": self._active_count(room["id"]),
            "max_members": room["max_members"],
        }

    # ---------- 假登入（本機原型專用） ----------
    def dev_login(self, display_name) -> dict:
        name = _clean_text(display_name, "顯示名稱", 30, required=True)
        token = secrets.token_urlsafe(24)
        with self._tx() as db:
            cur = db.execute("INSERT INTO users(display_name, created_at) VALUES(?,?)",
                             (name, self.now()))
            uid = cur.lastrowid
            db.execute("INSERT INTO sessions(token,user_id,created_at) VALUES(?,?,?)",
                       (token, uid, self.now()))
        return {"token": token, "user": {"id": uid, "display_name": name}}

    def user_for_token(self, token: Optional[str]):
        if not token:
            return None
        with self.lock:
            return self._one(
                "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=?",
                (token,))

    # ---------- W3：開房、邀請、批准、上限 ----------
    def create_room(self, user, title, hours) -> dict:
        title = _clean_text(title, "房名", 60, required=True)
        hours = _clean_int(hours, "房間時限（小時）", ROOM_HOURS_MIN, ROOM_HOURS_MAX)
        rid = "r_" + secrets.token_hex(6)
        now = self.now()
        with self._tx() as db:
            db.execute("INSERT INTO rooms(id,title,owner_id,created_at,expires_at,max_members)"
                       " VALUES(?,?,?,?,?,?)",
                       (rid, title, user["id"], now, now + hours * 3600, MAX_MEMBERS))
            db.execute("INSERT INTO members(room_id,user_id,role,joined_at) VALUES(?,?,?,?)",
                       (rid, user["id"], "owner", now))
            room = self._room(rid)
            return self._room_view(room, user["id"])

    def list_my_rooms(self, user) -> List[dict]:
        with self.lock:
            rows = self._all(
                "SELECT r.* FROM rooms r JOIN members m ON m.room_id=r.id "
                "WHERE m.user_id=? AND m.left_at IS NULL ORDER BY r.created_at DESC",
                (user["id"],))
            return [self._room_view(r, user["id"]) for r in rows]

    def room_detail(self, user, room_id) -> dict:
        with self.lock:
            room = self._require_member(room_id, user)
            view = self._room_view(room, user["id"])
            view["members"] = [
                {"user_id": r["user_id"], "display_name": r["display_name"], "role": r["role"]}
                for r in self._all(
                    "SELECT m.user_id, m.role, u.display_name FROM members m "
                    "JOIN users u ON u.id=m.user_id WHERE m.room_id=? AND m.left_at IS NULL "
                    "ORDER BY m.joined_at", (room_id,))]
            return view

    def lock_room_now(self, user, room_id) -> dict:
        with self._tx() as db:
            room = self._require_owner(room_id, user)
            self._require_writable(room)
            db.execute("UPDATE rooms SET expires_at=? WHERE id=?", (self.now(), room_id))
            return self._room_view(self._room(room_id), user["id"])

    def create_invite(self, user, room_id, hours) -> dict:
        hours = _clean_int(hours, "邀請時限（小時）", INVITE_HOURS_MIN, INVITE_HOURS_MAX)
        with self._tx() as db:
            room = self._require_owner(room_id, user)
            self._require_writable(room)
            token = secrets.token_urlsafe(18)
            now = self.now()
            expires = min(now + hours * 3600, room["expires_at"])  # 唔可以長過房間
            cur = db.execute("INSERT INTO invites(room_id,token,created_by,created_at,expires_at)"
                             " VALUES(?,?,?,?,?)", (room_id, token, user["id"], now, expires))
            return self._invite_view(self._one("SELECT * FROM invites WHERE id=?",
                                               (cur.lastrowid,)))

    def _invite_view(self, inv) -> dict:
        now = self.now()
        status = "revoked" if inv["revoked_at"] else ("expired" if now >= inv["expires_at"]
                                                     else "active")
        return {"id": inv["id"], "token": inv["token"], "expires_at": inv["expires_at"],
                "status": status}

    def list_invites(self, user, room_id) -> List[dict]:
        with self.lock:
            self._require_owner(room_id, user)
            return [self._invite_view(i) for i in self._all(
                "SELECT * FROM invites WHERE room_id=? ORDER BY id DESC", (room_id,))]

    def revoke_invite(self, user, room_id, invite_id) -> dict:
        with self._tx() as db:
            self._require_owner(room_id, user)
            inv = self._one("SELECT * FROM invites WHERE id=? AND room_id=?", (invite_id, room_id))
            if inv is None:
                raise AppError(404, "not_found", "搵唔到呢條邀請")
            now = self.now()
            if not inv["revoked_at"]:
                db.execute("UPDATE invites SET revoked_at=? WHERE id=?", (now, invite_id))
                # 用呢條連結提交、未批嘅申請一併作廢
                db.execute("UPDATE join_requests SET status='cancelled', decided_at=? "
                           "WHERE invite_id=? AND status='pending'", (now, invite_id))
            return self._invite_view(self._one("SELECT * FROM invites WHERE id=?", (invite_id,)))

    def _usable_invite(self, token):
        inv = self._one("SELECT * FROM invites WHERE token=?", (token,)) if token else None
        if inv is None:
            raise AppError(404, "invite_invalid", "邀請連結無效")
        if inv["revoked_at"]:
            raise AppError(410, "invite_revoked", "邀請連結已被房主撤銷")
        if self.now() >= inv["expires_at"]:
            raise AppError(410, "invite_expired", "邀請連結已過期")
        room = self._room(inv["room_id"])
        if self._is_expired(room):
            raise AppError(423, "room_locked", "房間已到期鎖上，唔可以再加入")
        return inv, room

    def invite_info(self, user, token) -> dict:
        """拎住連結嘅人只會見到房名同自己申請狀態，見唔到聊天或成果。"""
        with self.lock:
            inv, room = self._usable_invite(token)
            req = self._one("SELECT status FROM join_requests WHERE room_id=? AND user_id=? "
                            "ORDER BY id DESC LIMIT 1", (room["id"], user["id"]))
            return {"room_title": room["title"], "room_id": room["id"],
                    "is_member": self._active_member(room["id"], user["id"]) is not None,
                    "my_request": req["status"] if req else None,
                    "full": self._active_count(room["id"]) >= room["max_members"]}

    def request_join(self, user, token) -> dict:
        with self._tx() as db:
            inv, room = self._usable_invite(token)
            if self._active_member(room["id"], user["id"]):
                raise AppError(409, "already_member", "你已經係成員")
            pending = self._one("SELECT id FROM join_requests WHERE room_id=? AND user_id=? "
                                "AND status='pending'", (room["id"], user["id"]))
            if pending:
                return {"request_id": pending["id"], "status": "pending"}
            if self._active_count(room["id"]) >= room["max_members"]:
                raise AppError(409, "room_full", "房間已滿（上限 %d 人）" % room["max_members"])
            cur = db.execute("INSERT INTO join_requests(room_id,user_id,invite_id,status,created_at)"
                             " VALUES(?,?,?,?,?)",
                             (room["id"], user["id"], inv["id"], "pending", self.now()))
            return {"request_id": cur.lastrowid, "status": "pending"}

    def list_requests(self, user, room_id) -> List[dict]:
        with self.lock:
            self._require_owner(room_id, user)
            return [{"id": r["id"], "user_id": r["user_id"], "display_name": r["display_name"],
                     "created_at": r["created_at"]}
                    for r in self._all(
                        "SELECT q.*, u.display_name FROM join_requests q JOIN users u "
                        "ON u.id=q.user_id WHERE q.room_id=? AND q.status='pending' "
                        "ORDER BY q.id", (room_id,))]

    def decide_request(self, user, room_id, request_id, approve: bool) -> dict:
        with self._tx() as db:
            room = self._require_owner(room_id, user)
            self._require_writable(room)
            req = self._one("SELECT * FROM join_requests WHERE id=? AND room_id=?",
                            (request_id, room_id))
            if req is None:
                raise AppError(404, "not_found", "搵唔到呢個申請")
            if req["status"] != "pending":
                raise AppError(409, "not_pending", "呢個申請已處理或已作廢")
            now = self.now()
            if not approve:
                db.execute("UPDATE join_requests SET status='rejected', decided_at=?, decided_by=?"
                           " WHERE id=?", (now, user["id"], request_id))
                return {"status": "rejected"}
            inv = self._one("SELECT * FROM invites WHERE id=?", (req["invite_id"],))
            if inv["revoked_at"]:
                raise AppError(410, "invite_revoked", "申請所用嘅邀請已被撤銷")
            # 上限喺同一個交易入面由伺服器數，唔靠畫面計數
            if self._active_count(room_id) >= room["max_members"]:
                raise AppError(409, "room_full", "房間已滿（上限 %d 人）" % room["max_members"])
            existing = self._one("SELECT * FROM members WHERE room_id=? AND user_id=?",
                                 (room_id, req["user_id"]))
            if existing:
                db.execute("UPDATE members SET left_at=NULL, joined_at=?, role='member' "
                           "WHERE room_id=? AND user_id=?", (now, room_id, req["user_id"]))
            else:
                db.execute("INSERT INTO members(room_id,user_id,role,joined_at) VALUES(?,?,?,?)",
                           (room_id, req["user_id"], "member", now))
            db.execute("UPDATE join_requests SET status='approved', decided_at=?, decided_by=? "
                       "WHERE id=?", (now, user["id"], request_id))
            return {"status": "approved"}

    def remove_member(self, user, room_id, target_user_id) -> dict:
        with self._tx() as db:
            room = self._require_owner(room_id, user)
            if target_user_id == room["owner_id"]:
                raise AppError(400, "bad_input", "房主唔可以移除自己")
            if not self._active_member(room_id, target_user_id):
                raise AppError(404, "not_found", "呢個人唔係成員")
            db.execute("UPDATE members SET left_at=? WHERE room_id=? AND user_id=?",
                       (self.now(), room_id, target_user_id))
            return {"status": "removed"}

    def leave_room(self, user, room_id) -> dict:
        with self._tx() as db:
            room = self._require_member(room_id, user)
            if room["owner_id"] == user["id"]:
                raise AppError(400, "bad_input", "房主唔可以退出（可以鎖房）")
            db.execute("UPDATE members SET left_at=? WHERE room_id=? AND user_id=?",
                       (self.now(), room_id, user["id"]))
            return {"status": "left"}

    # ---------- W4：聊天 ----------
    def _message_view(self, m) -> dict:
        return {"id": m["id"], "user_id": m["user_id"], "display_name": m["display_name"],
                "client_msg_id": m["client_msg_id"], "body": m["body"],
                "created_at": m["created_at"], "card_id": m["card_id"]}

    def _message_row(self, message_id):
        return self._one(
            "SELECT m.*, u.display_name, c.id AS card_id FROM messages m "
            "JOIN users u ON u.id=m.user_id LEFT JOIN cards c ON c.source_message_id=m.id "
            "WHERE m.id=?", (message_id,))

    def post_message(self, user, room_id, client_msg_id, body) -> dict:
        if not isinstance(client_msg_id, str) or not CLIENT_ID_RE.match(client_msg_id):
            raise AppError(400, "bad_input", "訊息編號格式唔啱")
        body = _clean_text(body, "訊息", MSG_MAX_LEN, required=True)
        with self._tx() as db:
            room = self._require_member(room_id, user)
            self._require_writable(room)
            # 斷線重送：同一個人同一個訊息編號只會存一次
            dup = self._one("SELECT id FROM messages WHERE room_id=? AND user_id=? "
                            "AND client_msg_id=?", (room_id, user["id"], client_msg_id))
            if dup:
                return {"duplicate": True, "message": self._message_view(self._message_row(dup["id"]))}
            recent = self._one("SELECT COUNT(*) c FROM messages WHERE room_id=? AND user_id=? "
                               "AND created_at>?",
                               (room_id, user["id"], self.now() - RATE_WINDOW_SEC))["c"]
            if recent >= RATE_MAX_MSGS:
                raise AppError(429, "rate_limited", "發送太快，請等幾秒再試")
            cur = db.execute("INSERT INTO messages(room_id,user_id,client_msg_id,body,created_at)"
                             " VALUES(?,?,?,?,?)",
                             (room_id, user["id"], client_msg_id, body, self.now()))
            return {"duplicate": False,
                    "message": self._message_view(self._message_row(cur.lastrowid))}

    def list_messages(self, user, room_id, after_id=0, limit=200) -> dict:
        with self.lock:
            room = self._require_member(room_id, user)
            rows = self._all(
                "SELECT m.*, u.display_name, c.id AS card_id FROM messages m "
                "JOIN users u ON u.id=m.user_id LEFT JOIN cards c ON c.source_message_id=m.id "
                "WHERE m.room_id=? AND m.id>? ORDER BY m.id LIMIT ?",
                (room_id, after_id, limit))
            return {"messages": [self._message_view(r) for r in rows],
                    "expired": self._is_expired(room)}

    # ---------- W5：成果卡同成果板 ----------
    CARD_FIELDS = ("title", "why", "column", "assignee", "due", "link_url")

    def _card_view(self, c) -> dict:
        src = None
        if c["source_message_id"]:
            m = self._message_row(c["source_message_id"])
            src = {"message_id": m["id"], "display_name": m["display_name"],
                   "created_at": m["created_at"], "body": m["body"]}
        return {"id": c["id"], "title": c["title"], "why": c["why"], "column": c["column_key"],
                "assignee": c["assignee"], "due": c["due"], "link_url": c["link_url"],
                "link_kind": c["link_kind"], "version": c["version"], "source": src,
                "updated_at": c["updated_at"]}

    def _card_row(self, room_id, card_id):
        c = self._one("SELECT * FROM cards WHERE id=? AND room_id=?", (card_id, room_id))
        if c is None:
            raise AppError(404, "not_found", "搵唔到呢張成果卡")
        return c

    def card_from_message(self, user, room_id, message_id) -> dict:
        if isinstance(message_id, bool) or not isinstance(message_id, int):
            raise AppError(400, "bad_input", "請揀一條訊息")
        with self._tx() as db:
            room = self._require_member(room_id, user)
            self._require_writable(room)
            m = self._one("SELECT * FROM messages WHERE id=? AND room_id=?", (message_id, room_id))
            if m is None:
                raise AppError(404, "not_found", "搵唔到呢條訊息")
            existing = self._one("SELECT * FROM cards WHERE source_message_id=?", (message_id,))
            if existing:  # 同一條訊息只會有一張卡，撳多次都係打開同一張
                return {"created": False, "card": self._card_view(existing)}
            body = m["body"]
            url_match = URL_RE.search(body)
            link = url_match.group(0) if url_match else ""
            title = re.sub(r"\s+", " ", URL_RE.sub("", body)).strip()[:60] or "（連結）"
            cid = "c_" + secrets.token_hex(6)
            now = self.now()
            db.execute("INSERT INTO cards(id,room_id,source_message_id,title,why,column_key,"
                       "assignee,due,link_url,link_kind,version,created_by,created_at,"
                       "updated_by,updated_at) VALUES(?,?,?,?,'','idea','','',?,?,1,?,?,?,?)",
                       (cid, room_id, message_id, title, link, classify_link(link) if link else "",
                        user["id"], now, user["id"], now))
            db.execute("INSERT INTO card_history(card_id,version,changed_by,changed_at,fields)"
                       " VALUES(?,?,?,?,?)", (cid, 1, user["id"], now, json.dumps(["created"])))
            return {"created": True, "card": self._card_view(self._card_row(room_id, cid))}

    def list_cards(self, user, room_id) -> List[dict]:
        with self.lock:
            self._require_member(room_id, user)
            return [self._card_view(c) for c in self._all(
                "SELECT * FROM cards WHERE room_id=? ORDER BY created_at, id", (room_id,))]

    def get_card(self, user, room_id, card_id) -> dict:
        with self.lock:
            self._require_member(room_id, user)
            return self._card_view(self._card_row(room_id, card_id))

    def _clean_card_fields(self, data: dict) -> Dict[str, str]:
        out = {}
        if "title" in data:
            out["title"] = _clean_text(data["title"], "標題", 80, required=True)
        if "why" in data:
            out["why"] = _clean_text(data["why"], "點解重要", 200)
        if "column" in data:
            if data["column"] not in COLUMNS:
                raise AppError(400, "bad_input", "欄位只可以係 構思／待辦／已定")
            out["column_key"] = data["column"]
        if "assignee" in data:
            out["assignee"] = _clean_text(data["assignee"], "負責人", 30)
        if "due" in data:
            due = _clean_text(data["due"], "限期", 10)
            if due and not re.match(r"^\d{4}-\d{2}-\d{2}$", due):
                raise AppError(400, "bad_input", "限期格式要係 YYYY-MM-DD")
            out["due"] = due
        if "link_url" in data:
            link = _clean_text(data["link_url"], "外部文件連結", 500)
            if link:
                p = urlparse(link)
                if p.scheme not in ("http", "https") or not p.hostname:
                    raise AppError(400, "bad_input", "連結要以 http:// 或 https:// 開頭")
            out["link_url"] = link
            out["link_kind"] = classify_link(link) if link else ""
        return out

    def update_card(self, user, room_id, card_id, data: dict) -> dict:
        expected = data.get("version")
        if isinstance(expected, bool) or not isinstance(expected, int):
            raise AppError(400, "bad_input", "缺少版本號")
        fields = self._clean_card_fields(data)
        if not fields:
            raise AppError(400, "bad_input", "冇嘢要改")
        with self._tx() as db:
            room = self._require_member(room_id, user)
            self._require_writable(room)
            card = self._card_row(room_id, card_id)
            if card["version"] != expected:
                # 唔靜靜覆蓋：退回最新版本，叫用家睇完再改
                raise AppError(409, "version_conflict",
                               "有人啱啱改過呢張卡，已載入最新版本，請睇清楚再改",
                               {"card": self._card_view(card)})
            new_version = card["version"] + 1
            now = self.now()
            sets = ", ".join("%s=?" % k for k in fields)
            db.execute("UPDATE cards SET %s, version=?, updated_by=?, updated_at=? "
                       "WHERE id=? AND version=?" % sets,
                       list(fields.values()) + [new_version, user["id"], now, card_id, expected])
            # 歷史只記改咗邊啲欄位名，唔記內容
            db.execute("INSERT INTO card_history(card_id,version,changed_by,changed_at,fields)"
                       " VALUES(?,?,?,?,?)",
                       (card_id, new_version, user["id"], now,
                        json.dumps(sorted(k for k in fields if k != "link_kind"))))
            return self._card_view(self._card_row(room_id, card_id))
