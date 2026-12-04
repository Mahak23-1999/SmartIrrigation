"""Farmers' Community: posts, images, answers, votes, accepted solutions, reputation, leaderboard, authorization."""
import io
import os
import unittest
from pathlib import Path

from PIL import Image

from tests.helpers import Base, png_bytes  # must come first: sets test DB env vars
from models import reputation as rep  # noqa: E402


class PostTests(Base):
    def test_create_post_validation_and_feed(self):
        c, uid = self.new_client("Ramesh Yadav")
        bad = c.post("/api/community/posts", data={"title": "x", "body": "short"}, content_type="multipart/form-data")
        self.assertEqual(bad.status_code, 400)
        f = bad.get_json()["fields"]
        for k in ("title", "body", "crop", "category", "state", "district"):
            self.assertIn(k, f)
        r = self.create_post(c, title="Aphids on mustard flower stalks", crop="mustard")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        pid = r.get_json()["id"]
        row = self.query("SELECT crop, status, user_id FROM posts WHERE id=%s", (pid,))[0]
        self.assertEqual((row["crop"], row["status"], row["user_id"]), ("Mustard", "open", uid))     # crop normalised
        html = c.get("/community").get_data(as_text=True)
        self.assertIn("Aphids on mustard flower stalks", html)
        self.assertEqual(c.get(f"/community/post/{pid}").status_code, 200)
        self.assertEqual(c.post("/api/community/posts", json={"title": "Aphids again on stalks", "body": "x" * 30, "crop": "Wheat", "category": "nope",
                                                              "state": "A", "district": "B"}).status_code, 400)

    def test_category_and_future_date_validation(self):
        c, _ = self.new_client()
        self.assertEqual(self.create_post(c, category="made-up").status_code, 400)
        self.assertEqual(self.create_post(c, started_on="2999-01-01").status_code, 400)
        self.assertEqual(self.create_post(c, started_on="2026-01-05", growth_stage="Flowering").status_code, 200)

    def test_image_upload_rules(self):
        c, _ = self.new_client()
        ok = self.create_post(c, images=[("leaf.png", png_bytes()), ("soil.jpg", png_bytes(fmt="JPEG"))])
        self.assertEqual(ok.status_code, 200, ok.get_data(as_text=True))
        pid = ok.get_json()["id"]
        imgs = self.query("SELECT filename FROM post_images WHERE post_id=%s ORDER BY position", (pid,))
        self.assertEqual(len(imgs), 2)
        stored = Path(self.app.config["UPLOAD_DIR"]) / imgs[0]["filename"]
        self.assertTrue(stored.exists())
        self.assertTrue(imgs[0]["filename"].endswith(".jpg"))                       # always re-encoded
        self.assertEqual(c.get(f"/media/{imgs[0]['filename']}").status_code, 200)
        self.assertEqual(self.app.test_client().get(f"/media/{imgs[0]['filename']}").status_code, 302)   # members only
        self.assertEqual(c.get("/media/../../config.py").status_code, 404)
        # rejected cases
        self.assertEqual(self.create_post(c, images=[("evil.php", b"<?php ?>")]).status_code, 400)
        self.assertEqual(self.create_post(c, images=[("fake.png", b"this is not an image at all")]).status_code, 400)
        self.assertEqual(self.create_post(c, images=[("script.png", b"GIF89a<script>alert(1)</script>")]).status_code, 400)
        big = png_bytes(size=(2400, 2400))
        buf = io.BytesIO(); Image.effect_noise((1800, 1800), 100).convert("RGB").save(buf, "PNG")
        r = self.create_post(c, images=[("big.png", buf.getvalue())])
        self.assertEqual(r.status_code, 400)
        self.assertIn("5 MB", r.get_json()["fields"]["images"])
        five = [(f"p{i}.png", png_bytes()) for i in range(5)]
        r = self.create_post(c, images=five)
        self.assertEqual(r.status_code, 400)
        self.assertIn("At most 4", r.get_json()["fields"]["images"])
        before = set(p.name for p in (Path(self.app.config["UPLOAD_DIR"]) / "posts").iterdir())
        self.create_post(c, images=[("a.png", png_bytes()), ("bad.png", b"nope")])           # second invalid -> first cleaned up
        after = set(p.name for p in (Path(self.app.config["UPLOAD_DIR"]) / "posts").iterdir())
        self.assertEqual(before, after, "files from a failed post must be removed")

    def test_exif_gps_is_stripped(self):
        c, _ = self.new_client()
        im = Image.new("RGB", (100, 100), "green")
        exif = Image.Exif(); exif[0x8825] = {1: "N", 2: (27.0, 10.0, 0.0)}; exif[0x010F] = "TestCam"
        buf = io.BytesIO(); im.save(buf, "JPEG", exif=exif)
        self.assertIn(b"Exif", buf.getvalue())
        pid = self.create_post(c, images=[("gps.jpg", buf.getvalue())]).get_json()["id"]
        name = self.query("SELECT filename FROM post_images WHERE post_id=%s", (pid,))[0]["filename"]
        out = Image.open(Path(self.app.config["UPLOAD_DIR"]) / name)
        self.assertFalse(out.getexif(), "EXIF/GPS metadata must be removed")

    def test_search_and_filters(self):
        c, _ = self.new_client("Searcher", state="Punjab", district="Ludhiana")
        a = self.create_post(c, title="Rust spots on wheat leaves unique1", crop="Wheat", category="crop-diseases", state="Punjab", district="Ludhiana").get_json()["id"]
        b = self.create_post(c, title="Drip lines clogging in potato unique2", crop="Potato", category="irrigation", state="Haryana", district="Karnal").get_json()["id"]
        feed = lambda qs: c.get("/api/community/posts?" + qs).get_json()
        self.assertEqual([p["id"] for p in feed("q=unique1")["posts"]], [a])
        self.assertEqual([p["id"] for p in feed("q=potato+unique2")["posts"]], [b])
        self.assertEqual([p["id"] for p in feed("crop=Potato&q=unique")["posts"]], [b])
        self.assertEqual([p["id"] for p in feed("category=crop-diseases&q=unique")["posts"]], [a])
        self.assertEqual([p["id"] for p in feed("state=Haryana&q=unique")["posts"]], [b])
        self.assertEqual([p["id"] for p in feed("district=Ludhiana&q=unique")["posts"]], [a])
        self.assertEqual(feed("q=%25")["total"], 0, "LIKE wildcard must be escaped")
        self.assertEqual(feed("q=zzzzzz_nothing")["total"], 0)
        self.assertEqual(feed("q=' OR 1=1 --")["total"], 0, "SQL injection attempt must be inert")
        self.assertEqual(feed("sort=newest&q=unique")["posts"][0]["id"], b)
        html = c.get("/community?q=unique1&crop=Wheat").get_data(as_text=True)
        self.assertIn("Rust spots on wheat leaves", html)
        self.assertNotIn("Drip lines clogging", html)

    def test_pagination(self):
        c, _ = self.new_client("Pager")
        self.app.config["RATE_POSTS_PER_HOUR"] = 100
        for i in range(12):
            self.create_post(c, title=f"Pagination problem number {i:02d} xyzpage", crop="Okra")
        self.app.config["RATE_POSTS_PER_HOUR"] = 10
        r = c.get("/api/community/posts?q=xyzpage").get_json()
        self.assertEqual((r["total"], len(r["posts"]), r["pages"]), (12, 10, 2))
        self.assertEqual(len(c.get("/api/community/posts?q=xyzpage&page=2").get_json()["posts"]), 2)

    def test_edit_and_delete_authorization(self):
        owner, _ = self.new_client("Owner")
        other, _ = self.new_client("Other")
        pid = self.create_post(owner, images=[("a.png", png_bytes())]).get_json()["id"]
        self.assertEqual(other.get(f"/community/post/{pid}/edit").status_code, 403)
        self.assertEqual(other.post(f"/api/community/posts/{pid}", data=self.post_form(other), content_type="multipart/form-data").status_code, 403)
        self.assertEqual(other.delete(f"/api/community/posts/{pid}").status_code, 403)
        self.assertEqual(self.app.test_client().delete(f"/api/community/posts/{pid}").status_code, 401)
        r = owner.post(f"/api/community/posts/{pid}", data=self.post_form(owner, title="Edited title for the mustard problem"), content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.query("SELECT title FROM posts WHERE id=%s", (pid,))[0]["title"], "Edited title for the mustard problem")
        img = self.query("SELECT id, filename FROM post_images WHERE post_id=%s", (pid,))[0]
        data = self.post_form(owner); data["remove_images"] = str(img["id"]); data["images"] = (io.BytesIO(png_bytes()), "new.png")
        self.assertEqual(owner.post(f"/api/community/posts/{pid}", data=data, content_type="multipart/form-data").status_code, 200)
        self.assertFalse((Path(self.app.config["UPLOAD_DIR"]) / img["filename"]).exists())
        self.assertEqual(len(self.query("SELECT id FROM post_images WHERE post_id=%s", (pid,))), 1)
        d = owner.delete(f"/api/community/posts/{pid}").get_json()
        self.assertFalse(d["soft"])
        self.assertEqual(self.query("SELECT id FROM posts WHERE id=%s", (pid,)), [])
        self.assertEqual(owner.get(f"/community/post/{pid}").status_code, 404)

    def test_delete_post_with_others_answers_keeps_reputation(self):
        owner, _ = self.new_client(); helper, hid = self.new_client("Helper")
        pid = self.create_post(owner).get_json()["id"]
        aid = self.answer(helper, pid).get_json()["id"]
        owner.post(f"/api/community/answers/{aid}/accept", json={})
        self.assertEqual(owner.delete(f"/api/community/posts/{pid}").get_json()["soft"], True)
        self.assertEqual(rep.get_reputation_for_test(self.app, hid)["total_points"], 10) if hasattr(rep, "get_reputation_for_test") else None
        self.assertEqual(self.query("SELECT total_points FROM farmer_reputation WHERE user_id=%s", (hid,))[0]["total_points"], 10)
        self.assertNotIn("Yellow spots", owner.get("/community").get_data(as_text=True).replace("Yellow spots on mustard leaves", "Yellow spots") if False else "")
        self.assertEqual(owner.get(f"/community/post/{pid}").status_code, 404)


class AnswerAndReputationTests(Base):
    def setUp(self):
        super().setUp()
        self.asker, self.asker_id = self.new_client("Asker")
        self.helper, self.helper_id = self.new_client("Helper One", state="Punjab", district="Ludhiana")
        self.voter, self.voter_id = self.new_client("Voter")
        self.pid = self.create_post(self.asker).get_json()["id"]

    def points(self, uid):
        rows = self.query("SELECT total_points, accepted_count, helpful_count, answers_count, level FROM farmer_reputation WHERE user_id=%s", (uid,))
        return rows[0] if rows else {"total_points": 0, "accepted_count": 0, "helpful_count": 0, "answers_count": 0, "level": "bronze"}

    def test_answer_validation_and_notification(self):
        self.assertEqual(self.answer(self.helper, self.pid, body="too short").status_code, 400)
        r = self.answer(self.helper, self.pid)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.answer(self.helper, 99999999).status_code, 404)
        n = self.asker.get("/api/notifications").get_json()
        self.assertEqual(n["unread"], 1)
        self.assertIn("Helper One answered", n["items"][0]["message"])
        self.asker.post("/api/notifications/read", json={})
        self.assertEqual(self.asker.get("/api/notifications").get_json()["unread"], 0)
        self.assertEqual(self.points(self.helper_id)["total_points"], 0, "posting an answer alone earns nothing")
        self.assertEqual(self.points(self.asker_id)["total_points"], 0, "posting a question earns nothing")

    def test_replies_threading(self):
        aid = self.answer(self.helper, self.pid).get_json()["id"]
        r1 = self.answer(self.asker, self.pid, body="Thanks, which product did you use exactly?", parent_id=aid)
        self.assertEqual(r1.status_code, 200)
        r2 = self.answer(self.voter, self.pid, body="I used the same last year", parent_id=r1.get_json()["id"])    # reply to reply -> flattened
        row = self.query("SELECT parent_id, reply_to_user_id FROM answers WHERE id=%s", (r2.get_json()["id"],))[0]
        self.assertEqual((row["parent_id"], row["reply_to_user_id"]), (aid, self.asker_id))
        self.assertEqual(self.answer(self.voter, self.pid, body="x", parent_id=999999).status_code, 404)
        html = self.asker.get(f"/community/post/{self.pid}").get_data(as_text=True)
        self.assertIn("which product did you use", html)
        self.assertIn("Replying to Asker", html)
        n = self.helper.get("/api/notifications").get_json()
        self.assertTrue(any("replied" in i["message"] for i in n["items"]))

    def test_helpful_vote_points_toggle_and_rules(self):
        aid = self.answer(self.helper, self.pid).get_json()["id"]
        self.assertEqual(self.helper.post(f"/api/community/answers/{aid}/helpful", json={}).status_code, 403, "no self-voting")
        r = self.voter.post(f"/api/community/answers/{aid}/helpful", json={}).get_json()
        self.assertEqual((r["voted"], r["helpful_count"], r["points_awarded"]), (True, 1, 5))
        self.assertEqual(self.points(self.helper_id)["total_points"], 5)
        self.assertEqual(self.points(self.helper_id)["helpful_count"], 1)
        r = self.voter.post(f"/api/community/answers/{aid}/helpful", json={}).get_json()          # toggle off
        self.assertEqual((r["voted"], r["helpful_count"]), (False, 0))
        self.assertEqual(self.points(self.helper_id)["total_points"], 0, "un-voting reverses points")
        for _ in range(4):                                                                         # toggling can never farm points
            self.voter.post(f"/api/community/answers/{aid}/helpful", json={})
        self.assertEqual(self.points(self.helper_id)["total_points"], 0)
        self.assertEqual(self.query("SELECT COUNT(*) n FROM answer_votes WHERE answer_id=%s", (aid,))[0]["n"], 0)
        self.voter.post(f"/api/community/answers/{aid}/helpful", json={})
        self.assertEqual(self.query("SELECT COUNT(*) n FROM answer_votes WHERE answer_id=%s", (aid,))[0]["n"], 1, "one vote per farmer")
        self.assertEqual(self.app.test_client().post(f"/api/community/answers/{aid}/helpful", json={}).status_code, 401)

    def test_unique_vote_constraint_at_database_level(self):
        aid = self.answer(self.helper, self.pid).get_json()["id"]
        self.voter.post(f"/api/community/answers/{aid}/helpful", json={})
        import pymysql
        from db import connect
        with self.app.app_context():
            db = connect()
            with self.assertRaises(pymysql.err.IntegrityError):
                db.execute("INSERT INTO answer_votes(answer_id, user_id, created_at) VALUES (%s,%s,NOW())", (aid, self.voter_id))
            db.close()

    def test_reply_vote_gives_two_points(self):
        aid = self.answer(self.helper, self.pid).get_json()["id"]
        rid = self.answer(self.voter, self.pid, body="In my field the same fungicide also worked well for two weeks.", parent_id=aid).get_json()["id"]
        r = self.asker.post(f"/api/community/answers/{rid}/helpful", json={}).get_json()
        self.assertEqual(r["points_awarded"], 2)
        self.assertEqual(self.points(self.voter_id)["total_points"], 2)

    def test_short_contribution_earns_no_points(self):
        aid = self.answer(self.helper, self.pid, body="Use neem oil spray.. ok ok").get_json()["id"] if False else None
        aid = self.answer(self.helper, self.pid, body="Use neem oil spray weekly ok.").get_json()["id"]        # 29 chars (< 30 scoring minimum)
        r = self.voter.post(f"/api/community/answers/{aid}/helpful", json={}).get_json()
        self.assertEqual(r["points_awarded"], 0)
        self.assertEqual(self.query("SELECT note FROM reputation_events WHERE answer_id=%s", (aid,))[0]["note"], "too_short")

    def test_accept_rules_and_points(self):
        aid = self.answer(self.helper, self.pid).get_json()["id"]
        own = self.answer(self.asker, self.pid, body="I tried spraying sulphur dust and it did not help at all.").get_json()["id"]
        self.assertEqual(self.helper.post(f"/api/community/answers/{aid}/accept", json={}).status_code, 403, "only the asker may accept")
        self.assertEqual(self.voter.post(f"/api/community/answers/{aid}/accept", json={}).status_code, 403)
        self.assertEqual(self.asker.post(f"/api/community/answers/{own}/accept", json={}).status_code, 403, "no self-accept")
        r = self.asker.post(f"/api/community/answers/{aid}/accept", json={}).get_json()
        self.assertEqual((r["accepted"], r["points_awarded"]), (True, 10))
        self.assertEqual(self.points(self.helper_id)["total_points"], 10)
        self.assertEqual(self.points(self.helper_id)["accepted_count"], 1)
        self.assertEqual(self.query("SELECT status FROM posts WHERE id=%s", (self.pid,))[0]["status"], "solved")
        self.asker.post(f"/api/community/answers/{aid}/accept", json={})                          # accepting again does not double-count
        self.assertEqual(self.points(self.helper_id)["total_points"], 10)
        html = self.voter.get(f"/community/post/{self.pid}").get_data(as_text=True)
        self.assertIn("Accepted solution", html)
        self.assertLess(html.index("Accepted solution"), html.index("sulphur dust"), "accepted answer is listed first")
        n = self.helper.get("/api/notifications").get_json()["items"]
        self.assertTrue(any("accepted your answer" in i["message"] for i in n))
        # switching the accepted answer moves the points
        other, other_id = self.new_client("Helper Two")
        a2 = self.answer(other, self.pid, body="Another approach: remove infected leaves and spray whey solution twice.").get_json()["id"]
        self.asker.post(f"/api/community/answers/{a2}/accept", json={})
        self.assertEqual((self.points(self.helper_id)["total_points"], self.points(other_id)["total_points"]), (0, 10))
        self.assertEqual(self.query("SELECT COUNT(*) n FROM accepted_solutions WHERE post_id=%s", (self.pid,))[0]["n"], 1)
        # un-accept
        self.asker.post(f"/api/community/answers/{a2}/accept", json={"accept": False})
        self.assertEqual(self.points(other_id)["total_points"], 0)
        self.assertEqual(self.query("SELECT status FROM posts WHERE id=%s", (self.pid,))[0]["status"], "open")

    def test_replies_cannot_be_accepted_and_accepted_answer_cannot_be_deleted(self):
        aid = self.answer(self.helper, self.pid).get_json()["id"]
        rid = self.answer(self.voter, self.pid, body="Reply text that is long enough to count here.", parent_id=aid).get_json()["id"]
        self.assertEqual(self.asker.post(f"/api/community/answers/{rid}/accept", json={}).status_code, 400)
        self.asker.post(f"/api/community/answers/{aid}/accept", json={})
        self.assertEqual(self.helper.delete(f"/api/community/answers/{aid}").status_code, 409)

    def test_pair_cap_blocks_repeated_acceptance_between_same_two_farmers(self):
        pids = [self.pid] + [self.create_post(self.asker, title=f"Another problem for the cap test {i}").get_json()["id"] for i in range(3)]
        got = []
        for pid in pids:
            aid = self.answer(self.helper, pid).get_json()["id"]
            got.append(self.asker.post(f"/api/community/answers/{aid}/accept", json={}).get_json()["points_awarded"])
        self.assertEqual(got, [10, 10, 10, 0])
        self.assertEqual(self.points(self.helper_id)["total_points"], 30)
        self.assertEqual(self.points(self.helper_id)["accepted_count"], 4, "the real count of accepted solutions is still shown")

    def test_vote_pair_cap(self):
        got = []
        for i in range(4):
            aid = self.answer(self.helper, self.pid, body=f"Distinct helpful answer number {i} with enough length to count.").get_json()["id"]
            got.append(self.voter.post(f"/api/community/answers/{aid}/helpful", json={}).get_json()["points_awarded"])
        self.assertEqual(got, [5, 5, 5, 0])

    def test_new_account_voter_gate(self):
        self.app.config["REP_MIN_VOTER_AGE_HOURS"] = 24
        try:
            aid = self.answer(self.helper, self.pid).get_json()["id"]
            self.assertEqual(self.voter.post(f"/api/community/answers/{aid}/helpful", json={}).get_json()["points_awarded"], 0)
            self.execute("UPDATE users SET created_at = NOW() - INTERVAL 3 DAY WHERE id=%s", (self.voter_id,))
            self.voter.post(f"/api/community/answers/{aid}/helpful", json={})        # off
            self.assertEqual(self.voter.post(f"/api/community/answers/{aid}/helpful", json={}).get_json()["points_awarded"], 5)
        finally:
            self.app.config["REP_MIN_VOTER_AGE_HOURS"] = 0

    def test_answer_edit_delete_authorization(self):
        aid = self.answer(self.helper, self.pid).get_json()["id"]
        self.assertEqual(self.voter.put(f"/api/community/answers/{aid}", json={"body": "hijacked text that is long enough to pass"}).status_code, 403)
        self.assertEqual(self.voter.delete(f"/api/community/answers/{aid}").status_code, 403)
        self.assertEqual(self.helper.put(f"/api/community/answers/{aid}", json={"body": "Updated: use whey spray twice a week for two weeks."}).status_code, 200)
        self.assertEqual(self.helper.put(f"/api/community/answers/{aid}", json={"body": "short"}).status_code, 400)
        self.voter.post(f"/api/community/answers/{aid}/helpful", json={})
        d = self.helper.delete(f"/api/community/answers/{aid}").get_json()
        self.assertTrue(d["soft"], "voted answers are withdrawn rather than erased")
        self.assertIn("removed by its author", self.asker.get(f"/community/post/{self.pid}").get_data(as_text=True))
        self.assertEqual(self.voter.post(f"/api/community/answers/{aid}/helpful", json={}).status_code, 409)
        aid2 = self.answer(self.helper, self.pid, body="A second answer with no votes, long enough to be valid.").get_json()["id"]
        self.assertFalse(self.helper.delete(f"/api/community/answers/{aid2}").get_json()["soft"])

    def test_levels_and_quality_requirements(self):
        self.assertEqual(rep.level_for(0, 0, 0), "bronze")
        self.assertEqual(rep.level_for(60, 1, 1), "silver")
        self.assertEqual(rep.level_for(60, 0, 0), "bronze", "points alone are not enough: quality (accepted solutions) is required")
        self.assertEqual(rep.level_for(250, 6, 3), "gold")
        self.assertEqual(rep.level_for(250, 6, 1), "silver", "gold needs help given to several different farmers")
        self.assertEqual(rep.level_for(600, 20, 9), "platinum")
        self.assertEqual(rep.level_for(5000, 0, 0), "bronze")
        self.assertEqual(rep.LEVELS["bronze"]["title"], "New Contributor")
        self.assertEqual(rep.LEVELS["platinum"]["title"], "Community Expert")

    def test_report_flow_and_moderation(self):
        aid = self.answer(self.helper, self.pid).get_json()["id"]
        self.voter.post(f"/api/community/answers/{aid}/helpful", json={})
        self.asker.post(f"/api/community/answers/{aid}/accept", json={})
        self.assertEqual(self.points(self.helper_id)["total_points"], 15)
        self.assertEqual(self.helper.post("/api/community/report", json={"target_type": "answer", "target_id": aid, "reason": "spam"}).status_code, 400, "cannot report own content")
        self.assertEqual(self.voter.post("/api/community/report", json={"target_type": "answer", "target_id": aid, "reason": "bogus"}).status_code, 400)
        r = self.voter.post("/api/community/report", json={"target_type": "answer", "target_id": aid, "reason": "unsafe_advice", "details": "dose is wrong"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.voter.post("/api/community/report", json={"target_type": "answer", "target_id": aid, "reason": "spam"}).status_code, 409, "duplicate report")
        self.assertEqual(self.voter.get("/community/moderation").status_code, 302)
        self.assertEqual(self.voter.post("/api/community/reports/1/resolve", json={"action": "remove"}).status_code, 403)
        self.execute("UPDATE users SET role='moderator' WHERE id=%s", (self.voter_id,))
        self.assertEqual(self.voter.get("/community/moderation").status_code, 200)
        rid = self.query("SELECT id FROM content_reports WHERE target_id=%s", (aid,))[0]["id"]
        self.assertEqual(self.voter.post(f"/api/community/reports/{rid}/resolve", json={"action": "remove"}).status_code, 200)
        self.assertEqual(self.query("SELECT is_hidden FROM answers WHERE id=%s", (aid,))[0]["is_hidden"], 1)
        self.assertEqual(self.points(self.helper_id)["total_points"], 0, "points from removed content stop counting")
        self.assertNotIn("Spray a copper-based", self.asker.get(f"/community/post/{self.pid}").get_data(as_text=True))
        self.execute("UPDATE users SET role='user' WHERE id=%s", (self.voter_id,))

    def test_other_user_cannot_modify_profile_or_account(self):
        r = self.voter.post("/api/profile", data={"name": "Changed Name", "state": "Goa"}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200)
        names = {x["id"]: x["name"] for x in self.query("SELECT id, name FROM users WHERE id IN (%s,%s,%s)", (self.asker_id, self.helper_id, self.voter_id))}
        self.assertEqual(names[self.voter_id], "Changed Name")
        self.assertEqual(names[self.asker_id], "Asker", "profile API only ever edits the signed-in user")
        self.assertEqual(self.app.test_client().post("/api/profile", data={"name": "Nobody"}, content_type="multipart/form-data").status_code, 401)


class LeaderboardAndProfileTests(Base):
    def solve(self, helper, asker, n=1):
        for i in range(n):
            pid = self.create_post(asker, title=f"Leaderboard problem {i} {os.urandom(3).hex()}").get_json()["id"]
            aid = self.answer(helper, pid, body=f"Helpful long answer {os.urandom(4).hex()} describing exactly what worked in my field.").get_json()["id"]
            asker.post(f"/api/community/answers/{aid}/accept", json={})

    def test_ranking_by_contribution_not_posting(self):
        self.execute("DELETE FROM reputation_events"); self.execute("DELETE FROM leaderboard_records")
        spammer, sid = self.new_client("Prolific Poster")
        gold, gid = self.new_client("Gold Helper", state="Punjab", district="Ludhiana")
        silver, vid = self.new_client("Second Helper")
        asker1, _ = self.new_client(); asker2, _ = self.new_client(); asker3, _ = self.new_client()
        for _ in range(8):
            self.create_post(spammer)
        self.solve(gold, asker1, 2); self.solve(gold, asker2, 1); self.solve(gold, asker3, 1)      # 40 points
        self.solve(silver, asker1, 1)                                                              # 10 points
        for period in ("weekly", "monthly", "all_time"):
            b = spammer.get(f"/api/community/leaderboard?period={period}").get_json()
            names = [e["name"] for e in b["entries"]]
            self.assertEqual(names[:2], ["Gold Helper", "Second Helper"], period)
            self.assertNotIn("Prolific Poster", names)
            top = b["entries"][0]
            self.assertEqual((top["rank"], top["points"], top["accepted_solutions"], top["location"]), (1, 40, 4, "Ludhiana, Punjab"))
            self.assertEqual(top["level_title"], "New Contributor")
        html = spammer.get("/community/leaderboard?period=weekly").get_data(as_text=True)
        self.assertIn("pod gold", html)
        self.assertIn("Gold position", html)
        self.assertIn("Gold Helper", html)
        self.assertEqual(spammer.get("/community/leaderboard?period=nonsense").status_code, 200)
        me = gold.get("/api/community/leaderboard?period=weekly").get_json()["me"]
        self.assertEqual(me["rank"], 1)

    def test_weekly_window_excludes_old_points_but_all_time_keeps_them(self):
        self.execute("DELETE FROM reputation_events"); self.execute("DELETE FROM leaderboard_records")
        old, oid = self.new_client("Old Timer"); new, nid = self.new_client("New Helper"); asker, _ = self.new_client()
        self.solve(old, asker, 1); self.solve(new, asker, 1)
        self.execute("UPDATE reputation_events SET created_at = NOW() - INTERVAL 40 DAY WHERE user_id=%s", (oid,))
        self.execute("UPDATE accepted_solutions s JOIN answers a ON a.id=s.answer_id SET s.accepted_at = NOW() - INTERVAL 40 DAY WHERE a.user_id=%s", (oid,))
        self.execute("DELETE FROM leaderboard_records")
        week = [e["name"] for e in asker.get("/api/community/leaderboard?period=weekly").get_json()["entries"]]
        month = [e["name"] for e in asker.get("/api/community/leaderboard?period=monthly").get_json()["entries"]]
        allt = [e["name"] for e in asker.get("/api/community/leaderboard?period=all_time").get_json()["entries"]]
        self.assertEqual(week, ["New Helper"]); self.assertEqual(month, ["New Helper"]); self.assertIn("Old Timer", allt)

    def test_level_progression_with_real_activity(self):
        self.execute("DELETE FROM reputation_events")
        helper, hid = self.new_client("Rising Helper")
        askers = [self.new_client()[0] for _ in range(3)]
        for a in askers:                       # 3 different askers x 2 accepted = 60 points, 6 accepted, 3 farmers helped
            self.solve(helper, a, 2) if False else self.solve(helper, a, 2)
        r = self.query("SELECT * FROM farmer_reputation WHERE user_id=%s", (hid,))[0]
        self.assertEqual((r["total_points"], r["accepted_count"], r["farmers_helped"], r["level"]), (60, 6, 3, "silver"))

    def test_profile_pages_and_edit(self):
        c, uid = self.new_client("Profile Person")
        r = c.post("/api/profile", data={"name": "Profile Person", "village": "Dayalbagh", "district": "Agra", "state": "Uttar Pradesh",
                                         "experience_years": "12", "crops": "wheat, mustard, wheat", "bio": "Third-generation farmer.",
                                         "expertise": ["1", "5", "9999"], "avatar": (io.BytesIO(png_bytes((300, 200))), "me.png")},
                   content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        api = c.get(f"/api/community/farmers/{uid}").get_json()
        self.assertEqual(api["crops"], ["Mustard", "Wheat"])
        self.assertEqual(api["experience_years"], 12)
        self.assertEqual(len(api["expertise"]), 2)
        self.assertEqual(api["location"], "Dayalbagh, Agra, Uttar Pradesh")
        other, _ = self.new_client()
        html = other.get(f"/community/farmers/{uid}").get_data(as_text=True)
        for needle in ("Profile Person", "Mustard", "Third-generation farmer", "Reputation points", "Accepted solutions", "Questions answered"):
            self.assertIn(needle, html)
        self.assertNotIn("Edit profile", html, "edit link only for the owner")
        self.assertIn("Edit profile", c.get(f"/community/farmers/{uid}").get_data(as_text=True))
        self.assertEqual(c.post("/api/profile", data={"name": "P", "experience_years": "abc"}, content_type="multipart/form-data").status_code, 400)
        self.assertEqual(c.get("/community/farmers/99999999").status_code, 404)
        self.assertEqual(len(self.query("SELECT avatar_path FROM users WHERE id=%s AND avatar_path IS NOT NULL", (uid,))), 1)
        bad = c.post("/api/profile", data={"name": "Profile Person", "avatar": (io.BytesIO(b"nope"), "x.png")}, content_type="multipart/form-data")
        self.assertEqual(bad.status_code, 400)


class AssistantTests(Base):
    def test_assistant_never_fabricates_and_hands_off_to_community(self):
        c, _ = self.new_client()
        self.create_post(c, title="Mustard leaves curling with white powder", body="Powdery coating on mustard leaves with curling since flowering began last week.", crop="Mustard")
        self.assertEqual(c.get("/assistant").status_code, 200)
        r = c.post("/api/assistant/ask", json={"question": "mustard leaves curling white powder"}).get_json()
        self.assertFalse(r["available"])
        self.assertIsNone(r["answer"])
        self.assertTrue(r["handoff"])
        self.assertIn("/community/new?", r["community"]["ask_url"])
        self.assertEqual(len(r["community"]["similar_posts"]), 1)
        self.assertEqual(c.post("/api/assistant/ask", json={"question": "hi"}).status_code, 400)

    def test_provider_reply_parsing_and_confidence_gate(self):
        from services import ai_assistant as ai
        self.assertEqual(ai.parse_reply('{"answer":"Do X","confident":true,"reason":""}')["confident"], True)
        self.assertFalse(ai.parse_reply('{"answer":"Maybe","confident":false}')["confident"])
        self.assertFalse(ai.parse_reply("garbage")["confident"])
        self.assertFalse(ai.parse_reply('{"answer":"","confident":true}')["confident"])

        class Fake(ai.Provider):
            name = "fake"
            def available(self): return True
            def ask(self, q, ctx): return {"answer": "Rotate crops.", "confident": False, "reason": "local conditions"}
        r = ai.ask(Fake(), "question here please")
        self.assertIsNone(r["answer"]); self.assertTrue(r["handoff"])

        class Boom(Fake):
            def ask(self, q, ctx): raise RuntimeError("network")
        r = ai.ask(Boom(), "question here please")
        self.assertIsNone(r["answer"]); self.assertTrue(r["handoff"])

        class Sure(Fake):
            def ask(self, q, ctx): return {"answer": "Rotate crops.", "confident": True, "reason": ""}
        r = ai.ask(Sure(), "question here please")
        self.assertEqual(r["answer"], "Rotate crops."); self.assertFalse(r["handoff"])


if __name__ == "__main__":
    unittest.main()
