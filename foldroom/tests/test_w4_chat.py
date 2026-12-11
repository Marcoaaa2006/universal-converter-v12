"""W4：兩人聊天、重送唔重複、防洗版、非成員／到期房被拒、日誌唔寫正文。"""
from helpers import ServerTestCase


class TestW4(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.owner, self.bea = self.login("阿明"), self.login("阿Bea")
        self.rid = self.make_room(self.owner)
        self.join(self.owner, self.rid, self.bea)
        self.base = "/api/rooms/%s/messages" % self.rid

    def send(self, who, cid, body):
        return who.post(self.base, {"client_msg_id": cid, "body": body})

    # ---------- 正常情況 ----------
    def test_two_people_see_each_other_in_order(self):
        self.assertEqual(self.send(self.owner, "m1", "假資料：週五交初稿？")[0], 201)
        self.assertEqual(self.send(self.bea, "b1", "好，我負責引言")[0], 201)
        for who in (self.owner, self.bea):
            st, res = who.get(self.base)
            self.assertEqual(st, 200)
            self.assertEqual([m["body"] for m in res["messages"]],
                             ["假資料：週五交初稿？", "好，我負責引言"])
            self.assertEqual([m["display_name"] for m in res["messages"]], ["阿明", "阿Bea"])

    def test_poll_after_id_returns_only_new(self):
        first = self.send(self.owner, "m1", "一")[1]["message"]["id"]
        self.send(self.bea, "b1", "二")
        st, res = self.bea.get(self.base + "?after=%d" % first)
        self.assertEqual([m["body"] for m in res["messages"]], ["二"])

    def test_resend_after_disconnect_not_duplicated(self):
        st1, r1 = self.send(self.bea, "retry-001", "斷線前打嘅字")
        st2, r2 = self.send(self.bea, "retry-001", "斷線前打嘅字")
        self.assertEqual((st1, st2), (201, 200))
        self.assertTrue(r2["duplicate"])
        self.assertEqual(r1["message"]["id"], r2["message"]["id"])
        self.assertEqual(len(self.owner.get(self.base)[1]["messages"]), 1)

    # ---------- 應被拒絕 ----------
    def test_non_member_cannot_read_or_send(self):
        outsider = self.login("外人")
        self.send(self.owner, "m1", "秘密計劃（假資料）")
        self.assertEqual(outsider.get(self.base)[0], 404)
        self.assertEqual(self.send(outsider, "x1", "我想入嚟")[0], 404)
        self.assertEqual(len(self.owner.get(self.base)[1]["messages"]), 1)

    def test_pending_applicant_cannot_read(self):
        cat = self.login("Cat")
        tok = self.invite(self.owner, self.rid)["token"]
        cat.post("/api/invite/%s/request" % tok)
        self.assertEqual(cat.get(self.base)[0], 404)

    def test_other_room_member_cannot_read(self):
        other_owner = self.login("另一房主")
        self.make_room(other_owner, title="另一間房")
        self.send(self.owner, "m1", "只屬於 A 房")
        self.assertEqual(other_owner.get(self.base)[0], 404)

    def test_expired_room_rejects_send(self):
        self.clock.advance(73 * 3600)
        st, res = self.send(self.bea, "late1", "遲咗")
        self.assertEqual((st, res["error"]), (423, "room_locked"))

    def test_rate_limit(self):
        for i in range(8):
            self.assertEqual(self.send(self.bea, "s%d" % i, "洗版 %d" % i)[0], 201)
        self.assertEqual(self.send(self.bea, "s8", "第九條")[0], 429)
        self.clock.advance(11)
        self.assertEqual(self.send(self.bea, "s9", "等咗一陣")[0], 201)

    def test_empty_or_too_long_rejected(self):
        self.assertEqual(self.send(self.bea, "e1", "   ")[0], 400)
        self.assertEqual(self.send(self.bea, "e2", "字" * 2001)[0], 400)
        self.assertEqual(self.send(self.bea, "bad id!", "hi")[0], 400)

    def test_chat_body_never_written_to_log(self):
        secret = "唔應該出現喺日誌嘅正文-ZX81"
        self.send(self.bea, "p1", secret)
        self.owner.get(self.base)
        log = self.log.getvalue()
        self.assertIn("messages.post", log)
        self.assertNotIn(secret, log)
        self.assertNotIn("ZX81", log)
        self.assertNotIn(self.rid, log)   # 連房號都唔記
