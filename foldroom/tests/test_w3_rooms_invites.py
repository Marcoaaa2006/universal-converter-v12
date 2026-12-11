"""W3：開房、限時可撤銷邀請、房主批准、每房 10 人上限、移除成員、到期房。"""
import threading

from helpers import Client, ServerTestCase


class TestW3(ServerTestCase):
    # ---------- 正常情況 ----------
    def test_owner_creates_room_and_approves_member(self):
        owner = self.login("房主阿明")
        bea = self.login("組員阿Bea")
        rid = self.make_room(owner)
        inv = self.invite(owner, rid)
        # 拎住連結只可以申請，未批准前睇唔到房
        st, req = bea.post("/api/invite/%s/request" % inv["token"])
        self.assertEqual(st, 201)
        self.assertEqual(bea.get("/api/rooms/%s" % rid)[0], 404)
        # 房主見到申請並批准
        st, reqs = owner.get("/api/rooms/%s/requests" % rid)
        self.assertEqual([r["display_name"] for r in reqs["requests"]], ["組員阿Bea"])
        st, _ = owner.post("/api/rooms/%s/requests/%d/approve" % (rid, req["request_id"]))
        self.assertEqual(st, 200)
        st, detail = bea.get("/api/rooms/%s" % rid)
        self.assertEqual(st, 200)
        self.assertEqual(detail["member_count"], 2)
        self.assertFalse(detail["is_owner"])

    def test_owner_can_reject(self):
        owner, bea = self.login("房主"), self.login("Bea")
        rid = self.make_room(owner)
        tok = self.invite(owner, rid)["token"]
        req = bea.post("/api/invite/%s/request" % tok)[1]
        st, _ = owner.post("/api/rooms/%s/requests/%d/reject" % (rid, req["request_id"]))
        self.assertEqual(st, 200)
        self.assertEqual(bea.get("/api/rooms/%s" % rid)[0], 404)

    # ---------- 應被拒絕 ----------
    def test_not_logged_in_rejected(self):
        self.assertEqual(Client(self.port).get("/api/rooms")[0], 401)
        self.assertEqual(Client(self.port, "fake-token-123").get("/api/rooms")[0], 401)

    def test_non_member_cannot_read_or_manage(self):
        owner, outsider = self.login("房主"), self.login("外人")
        rid = self.make_room(owner)
        for path in ("/api/rooms/%s", "/api/rooms/%s/invites", "/api/rooms/%s/requests"):
            self.assertEqual(outsider.get(path % rid)[0], 404, path)
        self.assertEqual(outsider.post("/api/rooms/%s/invites" % rid, {"hours": 1})[0], 404)

    def test_member_cannot_do_owner_actions(self):
        owner, bea, cat = self.login("房主"), self.login("Bea"), self.login("Cat")
        rid = self.make_room(owner)
        self.join(owner, rid, bea)
        # 組員即使直接打 API（唔經按鈕）都唔得
        self.assertEqual(bea.post("/api/rooms/%s/invites" % rid, {"hours": 1})[0], 403)
        self.assertEqual(bea.get("/api/rooms/%s/requests" % rid)[0], 403)
        self.assertEqual(bea.post("/api/rooms/%s/lock" % rid)[0], 403)
        tok = self.invite(owner, rid)["token"]
        req = cat.post("/api/invite/%s/request" % tok)[1]
        self.assertEqual(
            bea.post("/api/rooms/%s/requests/%d/approve" % (rid, req["request_id"]))[0], 403)
        self.assertEqual(cat.get("/api/rooms/%s" % rid)[0], 404)

    def test_revoked_invite_rejected(self):
        owner, bea, cat = self.login("房主"), self.login("Bea"), self.login("Cat")
        rid = self.make_room(owner)
        inv = self.invite(owner, rid)
        pending = cat.post("/api/invite/%s/request" % inv["token"])[1]
        st, res = owner.post("/api/rooms/%s/invites/%d/revoke" % (rid, inv["id"]))
        self.assertEqual((st, res["status"]), (200, "revoked"))
        # 撤銷後新申請被拒
        st, res = bea.post("/api/invite/%s/request" % inv["token"])
        self.assertEqual((st, res["error"]), (410, "invite_revoked"))
        # 撤銷前已提交、未批嘅申請亦唔可以再批
        st, _ = owner.post("/api/rooms/%s/requests/%d/approve" % (rid, pending["request_id"]))
        self.assertEqual(st, 409)
        self.assertEqual(cat.get("/api/rooms/%s" % rid)[0], 404)

    def test_expired_invite_rejected(self):
        owner, bea = self.login("房主"), self.login("Bea")
        rid = self.make_room(owner)
        inv = self.invite(owner, rid, hours=1)
        self.clock.advance(3601)
        st, res = bea.post("/api/invite/%s/request" % inv["token"])
        self.assertEqual((st, res["error"]), (410, "invite_expired"))

    def test_fake_invite_token_rejected(self):
        bea = self.login("Bea")
        self.assertEqual(bea.post("/api/invite/notarealtoken/request")[0], 404)

    def test_eleventh_person_rejected(self):
        owner = self.login("房主")
        rid = self.make_room(owner)
        tok = self.invite(owner, rid)["token"]
        for i in range(9):  # 房主 + 9 人 = 10 人
            self.join(owner, rid, self.login("組員%d" % i), token=tok)
        self.assertEqual(owner.get("/api/rooms/%s" % rid)[1]["member_count"], 10)
        eleventh = self.login("第十一人")
        st, res = eleventh.post("/api/invite/%s/request" % tok)
        self.assertEqual((st, res["error"]), (409, "room_full"))
        self.assertEqual(eleventh.get("/api/rooms/%s" % rid)[0], 404)

    def test_cap_checked_at_approval_not_just_request(self):
        """9 人時兩個人都申請咗；批第一個之後，第二個應被伺服器拒絕。"""
        owner = self.login("房主")
        rid = self.make_room(owner)
        tok = self.invite(owner, rid)["token"]
        for i in range(8):
            self.join(owner, rid, self.login("組員%d" % i), token=tok)
        a, b = self.login("甲"), self.login("乙")
        ra = a.post("/api/invite/%s/request" % tok)[1]
        rb = b.post("/api/invite/%s/request" % tok)[1]
        self.assertEqual(owner.post("/api/rooms/%s/requests/%d/approve"
                                    % (rid, ra["request_id"]))[0], 200)
        st, res = owner.post("/api/rooms/%s/requests/%d/approve" % (rid, rb["request_id"]))
        self.assertEqual((st, res["error"]), (409, "room_full"))

    def test_concurrent_last_seat_only_one_wins(self):
        """最後一個位，兩個批准同時送出：只可以有一個成功。"""
        owner = self.login("房主")
        rid = self.make_room(owner)
        tok = self.invite(owner, rid)["token"]
        for i in range(8):
            self.join(owner, rid, self.login("組員%d" % i), token=tok)
        reqs = [self.login(n).post("/api/invite/%s/request" % tok)[1]["request_id"]
                for n in ("甲", "乙", "丙")]
        results = []

        def approve(qid):
            results.append(owner.post("/api/rooms/%s/requests/%d/approve" % (rid, qid))[0])

        threads = [threading.Thread(target=approve, args=(q,)) for q in reqs]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(results), [200, 409, 409])
        self.assertEqual(owner.get("/api/rooms/%s" % rid)[1]["member_count"], 10)

    def test_removed_member_loses_access(self):
        owner, bea = self.login("房主"), self.login("Bea")
        rid = self.make_room(owner)
        self.join(owner, rid, bea)
        bea_id = bea.get("/api/me")[1]["id"]
        self.assertEqual(owner.post("/api/rooms/%s/members/%d/remove" % (rid, bea_id))[0], 200)
        self.assertEqual(bea.get("/api/rooms/%s" % rid)[0], 404)
        self.assertEqual(bea.get("/api/rooms" )[1]["rooms"], [])

    def test_member_who_left_loses_access(self):
        owner, bea = self.login("房主"), self.login("Bea")
        rid = self.make_room(owner)
        self.join(owner, rid, bea)
        self.assertEqual(bea.post("/api/rooms/%s/leave" % rid)[0], 200)
        self.assertEqual(bea.get("/api/rooms/%s" % rid)[0], 404)

    def test_expired_room_rejects_join(self):
        owner, bea = self.login("房主"), self.login("Bea")
        rid = self.make_room(owner, hours=2)
        inv = self.invite(owner, rid, hours=24)  # 邀請時限會被截到房間到期為止
        self.assertLessEqual(inv["expires_at"], self.clock() + 2 * 3600)
        self.clock.advance(2 * 3600)
        st, res = bea.post("/api/invite/%s/request" % inv["token"])
        self.assertIn(st, (410, 423))
        self.assertEqual(owner.post("/api/rooms/%s/invites" % rid, {"hours": 1})[0], 423)

    def test_owner_lock_now(self):
        owner, bea = self.login("房主"), self.login("Bea")
        rid = self.make_room(owner)
        tok = self.invite(owner, rid)["token"]
        req = bea.post("/api/invite/%s/request" % tok)[1]
        self.assertEqual(owner.post("/api/rooms/%s/lock" % rid)[0], 200)
        self.assertEqual(owner.post("/api/rooms/%s/requests/%d/approve"
                                    % (rid, req["request_id"]))[0], 423)

    def test_bad_input_rejected(self):
        owner = self.login("房主")
        self.assertEqual(owner.post("/api/rooms", {"title": "", "hours": 5})[0], 400)
        self.assertEqual(owner.post("/api/rooms", {"title": "x", "hours": 99999})[0], 400)
        self.assertEqual(Client(self.port).post("/api/login", {"display_name": " "})[0], 400)
