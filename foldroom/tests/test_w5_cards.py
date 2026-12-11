"""W5：訊息一鍵變成果卡、單一分欄成果板、同一卡同一 ID、改卡檢查版本。"""
from helpers import ServerTestCase


class TestW5(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.owner, self.bea = self.login("阿明"), self.login("阿Bea")
        self.rid = self.make_room(self.owner)
        self.join(self.owner, self.rid, self.bea)
        self.msgs = "/api/rooms/%s/messages" % self.rid
        self.cards = "/api/rooms/%s/cards" % self.rid

    def say(self, who, cid, body):
        st, res = who.post(self.msgs, {"client_msg_id": cid, "body": body})
        self.assertEqual(st, 201, res)
        return res["message"]["id"]

    def make_card(self, who, mid):
        st, res = who.post(self.cards, {"message_id": mid})
        self.assertIn(st, (200, 201), res)
        return res

    # ---------- 正常情況 ----------
    def test_message_to_card_shows_source_and_keeps_message(self):
        body = "決定：引言由阿Bea寫 https://docs.google.com/document/d/FAKE123/edit"
        mid = self.say(self.owner, "m1", body)
        res = self.make_card(self.bea, mid)
        self.assertTrue(res["created"])
        card = res["card"]
        self.assertEqual(card["column"], "idea")
        self.assertEqual(card["version"], 1)
        self.assertEqual(card["link_kind"], "Google Docs")
        self.assertEqual(card["link_url"], "https://docs.google.com/document/d/FAKE123/edit")
        self.assertEqual(card["source"]["message_id"], mid)
        self.assertEqual(card["source"]["display_name"], "阿明")
        # 原訊息冇被改寫，而且聊天入面知道佢對應邊張卡
        m = self.owner.get(self.msgs)[1]["messages"][0]
        self.assertEqual(m["body"], body)
        self.assertEqual(m["card_id"], card["id"])

    def test_same_card_same_id_from_chat_and_board(self):
        mid = self.say(self.owner, "m1", "待辦：週四前整好圖表")
        first = self.make_card(self.owner, mid)
        again = self.make_card(self.bea, mid)  # 第二個人再撳同一條
        self.assertFalse(again["created"])
        self.assertEqual(first["card"]["id"], again["card"]["id"])
        board = self.bea.get(self.cards)[1]["cards"]
        self.assertEqual([c["id"] for c in board], [first["card"]["id"]])
        # 喺板改，喺聊天入口打開見到同一份改動（只寫一次）
        cid = first["card"]["id"]
        st, upd = self.owner.patch(self.cards + "/" + cid, {"version": 1, "column": "todo",
                                                             "assignee": "阿Bea", "due": "2026-12-18"})
        self.assertEqual(st, 200)
        chat_card_id = self.bea.get(self.msgs)[1]["messages"][0]["card_id"]
        st, via_chat = self.bea.get(self.cards + "/" + chat_card_id)
        self.assertEqual((via_chat["id"], via_chat["column"], via_chat["assignee"], via_chat["version"]),
                         (cid, "todo", "阿Bea", 2))

    def test_two_decisions_from_same_doc_get_separate_cards(self):
        link = "https://docs.google.com/document/d/SAME/edit"
        m1 = self.say(self.owner, "m1", "決定一：阿明寫結論 " + link)
        m2 = self.say(self.owner, "m2", "決定二：阿Bea做參考書目 " + link)
        c1 = self.make_card(self.owner, m1)["card"]
        c2 = self.make_card(self.owner, m2)["card"]
        self.assertNotEqual(c1["id"], c2["id"])
        self.assertEqual(len(self.owner.get(self.cards)[1]["cards"]), 2)

    def test_move_across_three_columns(self):
        cid = self.make_card(self.owner, self.say(self.owner, "m1", "構思：加一頁比較表"))["card"]["id"]
        v = 1
        for col in ("todo", "decided", "idea"):
            st, c = self.bea.patch(self.cards + "/" + cid, {"version": v, "column": col})
            self.assertEqual((st, c["column"]), (200, col))
            v = c["version"]

    def test_link_classification(self):
        cases = {
            "https://docs.google.com/spreadsheets/d/X": "Google Sheets",
            "https://contoso.sharepoint.com/sites/x/doc.docx": "Microsoft 365",
            "https://example.com/report.pdf": "其他連結",
        }
        cid = self.make_card(self.owner, self.say(self.owner, "m1", "連結測試"))["card"]["id"]
        v = 1
        for url, kind in cases.items():
            st, c = self.owner.patch(self.cards + "/" + cid, {"version": v, "link_url": url})
            self.assertEqual((st, c["link_kind"]), (200, kind))
            v = c["version"]

    # ---------- 應被拒絕 ----------
    def test_stale_version_rejected_not_silently_overwritten(self):
        cid = self.make_card(self.owner, self.say(self.owner, "m1", "負責人未定"))["card"]["id"]
        # 兩個人都開住 version 1
        st_a, a = self.owner.patch(self.cards + "/" + cid, {"version": 1, "assignee": "阿明"})
        st_b, b = self.bea.patch(self.cards + "/" + cid, {"version": 1, "assignee": "阿Bea"})
        self.assertEqual(st_a, 200)
        self.assertEqual((st_b, b["error"]), (409, "version_conflict"))
        self.assertEqual(b["card"]["assignee"], "阿明")   # 退回最新版本畀佢睇
        self.assertEqual(b["card"]["version"], 2)
        final = self.owner.get(self.cards + "/" + cid)[1]
        self.assertEqual((final["assignee"], final["version"]), ("阿明", 2))
        # 用最新版本號重試就得
        st, c = self.bea.patch(self.cards + "/" + cid, {"version": 2, "assignee": "阿Bea"})
        self.assertEqual((st, c["version"]), (200, 3))

    def test_missing_version_rejected(self):
        cid = self.make_card(self.owner, self.say(self.owner, "m1", "x"))["card"]["id"]
        self.assertEqual(self.owner.patch(self.cards + "/" + cid, {"assignee": "阿明"})[0], 400)

    def test_non_member_cannot_read_create_or_edit(self):
        outsider = self.login("外人")
        mid = self.say(self.owner, "m1", "內部決定（假資料）")
        cid = self.make_card(self.owner, mid)["card"]["id"]
        self.assertEqual(outsider.get(self.cards)[0], 404)
        self.assertEqual(outsider.get(self.cards + "/" + cid)[0], 404)
        self.assertEqual(outsider.post(self.cards, {"message_id": mid})[0], 404)
        self.assertEqual(outsider.patch(self.cards + "/" + cid, {"version": 1, "title": "改你"})[0], 404)
        self.assertEqual(self.owner.get(self.cards + "/" + cid)[1]["title"], "內部決定（假資料）")

    def test_cannot_use_message_or_card_from_another_room(self):
        rid2 = self.make_room(self.owner, title="B 房")
        mid_b = self.owner.post("/api/rooms/%s/messages" % rid2,
                                {"client_msg_id": "b1", "body": "B 房訊息"})[1]["message"]["id"]
        self.assertEqual(self.owner.post(self.cards, {"message_id": mid_b})[0], 404)
        cid_b = self.owner.post("/api/rooms/%s/cards" % rid2, {"message_id": mid_b})[1]["card"]["id"]
        # Bea 係 A 房成員，但唔係 B 房：用 A 房路徑都攞唔到 B 房張卡
        self.assertEqual(self.bea.get(self.cards + "/" + cid_b)[0], 404)
        self.assertEqual(self.bea.patch(self.cards + "/" + cid_b, {"version": 1, "title": "x"})[0], 404)

    def test_expired_room_rejects_card_changes(self):
        mid = self.say(self.owner, "m1", "決定（假資料）")
        cid = self.make_card(self.owner, mid)["card"]["id"]
        mid2 = self.say(self.owner, "m2", "第二條")
        self.clock.advance(72 * 3600)
        self.assertEqual(self.bea.patch(self.cards + "/" + cid, {"version": 1, "column": "decided"})[0], 423)
        self.assertEqual(self.bea.post(self.cards, {"message_id": mid2})[0], 423)
        # 到期後成員仍可睇（保留期待 Marco 決定）
        self.assertEqual(self.bea.get(self.cards)[0], 200)

    def test_bad_card_input_rejected(self):
        cid = self.make_card(self.owner, self.say(self.owner, "m1", "x"))["card"]["id"]
        for bad in ({"column": "done"}, {"due": "下星期"}, {"link_url": "javascript:alert(1)"},
                    {"title": ""}):
            bad["version"] = 1
            self.assertEqual(self.owner.patch(self.cards + "/" + cid, bad)[0], 400, bad)

    def test_card_text_not_in_log(self):
        mid = self.say(self.owner, "m1", "卡片正文-QQ42")
        cid = self.make_card(self.owner, mid)["card"]["id"]
        self.owner.patch(self.cards + "/" + cid, {"version": 1, "why": "原因-QQ43"})
        log = self.log.getvalue()
        self.assertNotIn("QQ42", log)
        self.assertNotIn("QQ43", log)
        self.assertNotIn(cid, log)
