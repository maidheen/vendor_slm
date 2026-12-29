"""Mock tests for the Poster / Video microservice bridge (media_bridge.py) and its routing in the chat.

No database, no Ollama, no Poster / Video service is needed: every outside call is mocked, and the database
connection is patched to fail loudly if anything tries to open it.

    python -m pytest tests\\test_media_bridge.py -q        (or: python tests\\test_media_bridge.py)
"""
from __future__ import annotations

import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ["AI_FOOD_IMAGES"] = "0"          # never a real Cloudflare / Wikimedia call from these tests
os.environ.setdefault("SLM_NAMES_FILE", os.path.join(tempfile.gettempdir(), "slm_test_names_media.json"))
os.environ["SLM_UNRECOGNIZED_LOG"] = os.path.join(tempfile.gettempdir(), "slm_unrecognized_test.jsonl")   # never the real log

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import requests  # noqa: E402

import config as C  # noqa: E402
import media_bridge as MB  # noqa: E402
import secretary as S  # noqa: E402
import web  # noqa: E402


def _no_db(*a, **k):
    raise AssertionError("ziddu_db must not be touched in these tests")


def make_secretary(role: str, vendor_id: int = 2) -> S.Secretary:
    """A Secretary without a database connection (only what ask() needs before the media step)."""
    sec = S.Secretary.__new__(S.Secretary)
    sec.role, sec.allowed, sec.vendor_id, sec.vendor_name = role, set(C.ROLES[role]), vendor_id, "Test Shop"
    sec.conn, sec.schema, sec.columns, sec.history = None, "", {}, []
    sec.menu = sec.hr = sec.offer = None
    sec.last_answer = None
    sec.convo, sec.last_dish, sec.media_flow, sec._last_error = [], None, None, None
    return sec


class Resp:
    def __init__(self, status: int, data: dict | None = None):
        self.status_code, self._data = status, data
        self.content = b"{}" if data is not None else b""
        self.headers = {}

    def json(self):
        if self._data is None:
            raise ValueError("no json")
        return self._data


class FakeVideoHttp:
    """Stands in for requests.Session against the Video Service."""

    def __init__(self, generate_status=200, login_status=200, logo_url=None):
        self.calls = []
        self.generate_status, self.login_status, self.logo_url = generate_status, login_status, logo_url

    def post(self, url, **kw):
        self.calls.append(("POST", url, kw))
        if url.endswith("/api/saas/login"):
            if self.login_status != 200:
                return Resp(401, {"success": False, "error": "Invalid email or password"})
            return Resp(200, {"success": True, "csrf_token": "csrf-1",
                              "vendor": {"id": 7, "hotel_name": "Old", "address": "Old", "logo_url": self.logo_url}})
        if url.endswith("/api/saas/register"):
            return Resp(201, {"success": True, "csrf_token": "csrf-1",
                              "vendor": {"id": 7, "hotel_name": kw["json"]["hotel_name"],
                                         "address": kw["json"]["address"], "logo_url": None}})
        if url.endswith("/logo"):
            return Resp(200, {"success": True, "vendor": {"id": 7, "hotel_name": "Tawfeeq food Stall",
                                                          "address": "Sholinganallur, Chennai",
                                                          "logo_url": "/api/saas/vendors/7/logo"}})
        if url.endswith("/food-images"):
            return Resp(201, {"success": True})
        if url.endswith("/api/video-generate"):
            if self.generate_status == 200:
                return Resp(200, {"success": True, "video_url": "/api/saas/vendors/7/videos/x_cinematic_ad.mp4",
                                  "original_price": 250.0, "offer_price": 200.0})
            if self.generate_status == 422:
                return Resp(422, {"success": False, "status": "missing_vendor_data",
                                  "missing_fields": ["logo: missing"]})
            return Resp(self.generate_status, {"success": False, "error": "Authentication required."})
        raise AssertionError(url)

    def patch(self, url, **kw):
        self.calls.append(("PATCH", url, kw))
        return Resp(200, {"success": True, "vendor": {"id": 7, "hotel_name": kw["json"]["hotel_name"],
                                                      "address": kw["json"]["address"], "logo_url": self.logo_url}})


PROFILE = {"id": 2, "user_id": 2, "business_name": "Tawfeeq food Stall", "email": "x@y.z", "phone": "9876543210",
           "logo_url": "data:image/png;base64,iVBORw0KGgo=", "address": '{"text": "Sholinganallur, Chennai"}'}
DISH = {"id": 2, "product_name": "Chicken biriyani", "price": 250, "image": None}


class FakeBridge(MB.MediaBridge):
    """MediaBridge whose ziddu_db reads are replaced by fixed data."""

    def __init__(self, profile=PROFILE, dish=DISH):
        super().__init__(db_connect=_no_db)
        self._p, self._d = profile, dish

    def vendor_profile(self, vendor_id):
        return dict(self._p) if self._p else None

    def find_dish(self, vendor_id, dish_name):
        return dict(self._d) if self._d else None


class Base(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(S, "connect", _no_db)
        p.start()
        self.addCleanup(p.stop)
        p2 = mock.patch.object(MB, "_db_connect", _no_db)
        p2.start()
        self.addCleanup(p2.stop)


# ------------------------------------------------------------------ parsing
class TestParse(Base):
    def test_tanglish_poster(self):
        c = MB.parse_media_command("Chicken Biryani ku 20% offer poster podu")
        self.assertEqual((c["kind"], c["dish"], c["discount"], c["language"]), ("poster", "Chicken Biryani", 20.0, None))

    def test_english_tamil_poster(self):
        c = MB.parse_media_command("Create a Tamil poster for Masala Dosa 15% off")
        self.assertEqual((c["kind"], c["dish"], c["discount"], c["language"]), ("poster", "Masala Dosa", 15.0, "ta"))

    def test_tanglish_video(self):
        c = MB.parse_media_command("Chicken Biryani ku 20% offer video podu")
        self.assertEqual((c["kind"], c["dish"], c["discount"]), ("video", "Chicken Biryani", 20.0))

    def test_english_promo_video(self):
        c = MB.parse_media_command("Create a promo video for Mutton Biryani 10% off")
        self.assertEqual((c["kind"], c["dish"], c["discount"]), ("video", "Mutton Biryani", 10.0))

    def test_format_defaults_and_vertical_words(self):
        self.assertIsNone(MB.parse_media_command("Chicken Biryani ku 20% offer poster podu")["format"])
        self.assertIsNone(MB.parse_media_command("Create a Tamil poster for Masala Dosa 15% off")["format"])
        for q in ("Chicken Biryani ku 20% offer 9:16 poster podu", "Create a vertical poster for Masala Dosa 15% off",
                  "Masala Dosa 15% offer reels poster podu", "Create a story poster for Masala Dosa 15% off"):
            c = MB.parse_media_command(q)
            self.assertEqual((c["kind"], c["format"], c["dish"]), ("poster", "9:16", "Masala Dosa" if "Dosa" in q else "Chicken Biryani"), q)

    def test_questions_are_not_commands(self):
        for q in ("video posts evlo", "latest poster enna", "how many posters do I have", "biryani price enna"):
            self.assertIsNone(MB.parse_media_command(q), q)


# ------------------------------------------------------------------ routing in the chat
class TestRouting(Base):
    def test_poster_routing_secretary(self):
        sec = make_secretary("secretary")
        res = {"ok": True, "text": "Unga offer poster ready", "media": {"type": "poster", "url": "http://127.0.0.1:5000/output/p.png"}}
        with mock.patch.object(MB.MediaBridge, "create_offer_poster", return_value=res) as m:
            first = sec.ask("Chicken Biryani ku 20% offer poster podu")
            self.assertIn("Naan purinjadhu: Chicken Biryani - 20% OFF - poster. Create pannava? (Yes / No)", first)
            m.assert_not_called()                              # said back first, made only after Yes
            answer = sec.ask("yes")
        self.assertEqual(answer, "Unga offer poster ready")
        args = m.call_args
        self.assertEqual(args.args[:3], (2, "Chicken Biryani", 20.0))
        self.assertEqual(sec.take_media(), res["media"])
        self.assertIsNone(sec.take_media())                    # handed out once
        self.assertIsNone(sec.switch_to)

    def test_tamil_poster_keeps_english_reply(self):
        sec = make_secretary("secretary")
        res = {"ok": True, "text": "ok", "media": None}
        with mock.patch.object(MB.MediaBridge, "create_offer_poster", return_value=res) as m:
            ask_yes(sec, "Create a Tamil poster for Masala Dosa 15% off")
        self.assertEqual(m.call_args.args[3], "ta")             # the poster is in Tamil
        self.assertEqual(m.call_args.kwargs["reply_lang"], "en")  # the chat reply stays English

    def test_video_routing_secretary(self):
        sec = make_secretary("secretary")
        res = {"ok": True, "text": "Your offer video is ready", "media": {"type": "video", "url": "http://127.0.0.1:5050/v.mp4"}}
        with mock.patch.object(MB.MediaBridge, "create_offer_video", return_value=res) as m:
            answer = ask_yes(sec, "Create a promo video for Mutton Biryani 10% off")
        self.assertIn("I understood: Mutton Biryani - 10% OFF - video. Shall I create it? (Yes / No)", sec.read_back)
        self.assertEqual(answer, "Your offer video is ready")
        self.assertEqual(m.call_args.args[:3], (2, "Mutton Biryani", 10.0))
        self.assertEqual(sec.take_media()["type"], "video")

    def test_missing_discount_asks(self):
        sec = make_secretary("secretary")
        with mock.patch.object(MB.MediaBridge, "create_offer_poster") as m:
            answer = sec.ask("Chicken Biryani poster podu")
        m.assert_not_called()
        self.assertIn("discount", answer.lower())

    def test_other_roles_hand_off_to_secretary(self):
        for role in ("hr", "accounting", "admin"):
            sec = make_secretary(role)
            with mock.patch.object(MB.MediaBridge, "create_offer_poster") as mp, \
                    mock.patch.object(MB.MediaBridge, "create_offer_video") as mv:
                sec.ask("Chicken Biryani ku 20% offer video podu")
                sec_switch = sec.switch_to
                sec.ask("Create a Tamil poster for Masala Dosa 15% off")
            mp.assert_not_called()
            mv.assert_not_called()
            self.assertEqual(sec_switch, "marketing", role)
            self.assertEqual(sec.switch_to, "marketing", role)
            self.assertIsNone(sec.take_media())

    def test_web_answer_handoff_carries_media(self):
        """/api/ask and /dev/ask both use web.answer(): HR hands the poster request over and the media comes back."""
        sessions = {r: {"sec": make_secretary(r), "lock": web.threading.Lock(), "last": 0} for r in ("hr", "marketing", "secretary")}
        res = {"ok": True, "text": "poster ready", "media": {"type": "poster", "url": "http://127.0.0.1:5000/output/p.png"}}
        with mock.patch.object(web, "get_secretary", lambda src, vid, role: sessions[role]), \
                mock.patch.object(web, "log_chat", lambda *a: None), \
                mock.patch.object(MB.MediaBridge, "create_offer_poster", return_value=res):
            out = web.answer("dev", 2, "hr", "Chicken Biryani ku 20% offer poster podu")
            self.assertEqual(out["switch_to"], "marketing")
            self.assertIn("Create pannava? (Yes / No)", out["handoff_answer"])   # Marketing Manager says it back
            made = web.answer("dev", 2, "marketing", "yes")                     # the Yes, in the Marketing tab
            web.answer("api", 2, "secretary", "Chicken Biryani ku 20% offer poster podu")
            direct = web.answer("api", 2, "secretary", "yes")
        self.assertEqual(made["answer"], "poster ready")
        self.assertEqual(made["media"], res["media"])
        self.assertEqual(direct["media"], res["media"])
        self.assertNotIn("switch_to", direct)


# ------------------------------------------------------------------ the bridge itself
class TestPosterBridge(Base):
    def test_poster_call_and_full_url(self):
        b = FakeBridge()
        ok = Resp(200, {"poster_url": "/output/posters/chicken.png", "food": "Chicken biriyani",
                        "original_price": 250.0, "offer_price": 200.0})
        with mock.patch.object(MB.requests, "post", return_value=ok) as post:
            r = b.create_offer_poster(2, "Chicken Biryani", 20, "tanglish")
        url, kw = post.call_args.args[0], post.call_args.kwargs
        self.assertEqual(url, f"{C.POSTER_SERVICE_URL}/api/v1/poster")
        self.assertEqual(kw["timeout"], 30)
        form = kw["data"]                                              # multipart: the logo goes as a file
        self.assertEqual(form["vendor_id"], "2")
        self.assertEqual(form["food"], "Chicken biriyani")             # the menu's own spelling
        self.assertEqual(form["discount"], "20")
        self.assertEqual(form["language"], "tanglish")
        # Tanglish still gets the premium Studio design
        self.assertEqual((form["poster_style"], form["poster_format"], form["poster_layout"]), ("studio", "4:5", "studio_500"))
        name, data, mime = kw["files"]["logo"]
        self.assertEqual((name, mime), ("logo.png", "image/png"))
        self.assertTrue(data.startswith(b"\x89PNG"))
        self.assertTrue(r["ok"])
        self.assertEqual({k: r["media"][k] for k in ("type", "url")},
                         {"type": "poster", "url": "http://127.0.0.1:5000/output/posters/chicken.png"})
        self.assertIn("Rs.250", r["text"])
        self.assertIn("Rs.200", r["text"])

    def test_every_language_is_studio_4_5(self):
        for lang in ("en", "ta", "tanglish"):
            with mock.patch.object(MB.requests, "post", return_value=Resp(200, {"poster_url": "http://127.0.0.1:5000/static/posters/a.png"})) as post:
                r = FakeBridge().create_offer_poster(2, "Masala Dosa", 15, lang)
            form = post.call_args.kwargs["data"]
            self.assertEqual((form["poster_style"], form["poster_format"], form["poster_layout"]), ("studio", "4:5", "studio_500"), lang)
            self.assertEqual(r["media"]["url"], "http://127.0.0.1:5000/static/posters/a.png")

    def test_9_16_only_when_asked(self):
        with mock.patch.object(MB.requests, "post", return_value=Resp(200, {"poster_url": "/a.png"})) as post:
            FakeBridge().create_offer_poster(2, "Masala Dosa", 15, "ta", "9:16")
        form = post.call_args.kwargs["data"]
        self.assertEqual((form["poster_format"], form["poster_layout"]), ("9:16", "auto"))

    def test_no_logo_sends_json(self):
        b = FakeBridge(profile={**PROFILE, "logo_url": None})
        with mock.patch.object(MB.requests, "post", return_value=Resp(200, {"poster_url": "/a.png"})) as post:
            b.create_offer_poster(2, "Masala Dosa", 15, "en")
        self.assertNotIn("files", post.call_args.kwargs)
        self.assertEqual(post.call_args.kwargs["json"]["poster_layout"], "studio_500")

    def test_poster_offline(self):
        b = FakeBridge()
        for lang, word in (("en", "offline"), ("tanglish", "offline"), ("ta", "இயங்கவில்லை")):
            with mock.patch.object(MB.requests, "post", side_effect=requests.ConnectionError("refused")):
                r = b.create_offer_poster(2, "Chicken Biryani", 20, lang)
            self.assertFalse(r["ok"])
            self.assertIsNone(r["media"])
            self.assertIn(word, r["text"])
            self.assertIn("Poster" if lang != "ta" else "போஸ்டர்", r["text"])

    def test_poster_timeout_is_offline(self):
        with mock.patch.object(MB.requests, "post", side_effect=requests.Timeout()):
            r = FakeBridge().create_offer_poster(2, "Chicken Biryani", 20, "en")
        self.assertIn("offline", r["text"])

    def test_poster_db_failure_still_calls_service(self):
        b = MB.MediaBridge(db_connect=_no_db)                   # find_dish fails: the typed name is sent
        with mock.patch.object(MB.requests, "post", return_value=Resp(200, {"poster_url": "/o/p.png"})) as post:
            r = b.create_offer_poster(2, "Chicken Biryani", 20, "en")
        self.assertEqual(post.call_args.kwargs["json"]["food"], "Chicken Biryani")
        self.assertTrue(r["ok"])


class TestNoDishSwap(Base):
    """A dish that is not on the vendor's menu gets a clear message, never a poster of a similar dish."""

    MENU = [{"id": 1, "product_name": "Paneer Pulav", "price": 180, "image": None},
            {"id": 2, "product_name": "Spl. Chicken Biryani (Bone)", "price": 239, "image": None},
            {"id": 3, "product_name": "Biryani", "price": 150, "image": None},
            {"id": 4, "product_name": "Chicken 65 (6 pcs)", "price": 160, "image": None}]

    def bridge(self):
        menu = self.MENU

        class Cur:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def execute(self, *a): pass
            def fetchall(self): return [dict(r) for r in menu]

        class Conn:
            def cursor(self): return Cur()
            def close(self): pass
        b = MB.MediaBridge(db_connect=lambda: Conn())
        b.vendor_profile = lambda vid: dict(PROFILE)
        return b

    def test_same_dish_rule(self):
        self.assertTrue(MB.same_dish("Chicken Biryani", "Spl. Chicken Biryani (Bone)"))
        self.assertTrue(MB.same_dish("chiken biriyani", "Spl. Chicken Biryani (Bone)"))     # typos / spelling
        self.assertTrue(MB.same_dish("Chicken 65", "Chicken 65 (6 pcs)"))
        self.assertFalse(MB.same_dish("Paneer Butter Masala", "Paneer Pulav"))
        self.assertFalse(MB.same_dish("Mutton Biryani", "Spl. Chicken Biryani (Bone)"))
        self.assertFalse(MB.same_dish("Chicken Biryani", "Biryani"))                         # plainer dish: not it

    def test_find_dish_never_swaps(self):
        b = self.bridge()
        self.assertIsNone(b.find_dish(2, "Paneer Butter Masala"))
        self.assertIsNone(b.find_dish(2, "Mutton Biryani"))
        self.assertEqual(b.find_dish(2, "Chicken Biryani")["product_name"], "Spl. Chicken Biryani (Bone)")
        self.assertEqual(b.find_dish(2, "biryani")["product_name"], "Biryani")              # the plainest variant

    def test_poster_not_in_menu_makes_no_call(self):
        for lang, word in (("en", "not in your menu"), ("tanglish", "unga menu la illa"), ("ta", "மெனுவில் இல்லை")):
            with mock.patch.object(MB.requests, "post", side_effect=AssertionError("no poster call expected")):
                r = self.bridge().create_offer_poster(2, "Paneer Butter Masala", 15, lang)
            self.assertFalse(r["ok"])
            self.assertIsNone(r["media"])
            self.assertIn(word, r["text"])

    def test_service_says_not_in_menu(self):
        b = FakeBridge()
        resp = Resp(404, {"status": "dish_not_in_menu", "error": "'X' not found in menu for vendor 'Y'."})
        with mock.patch.object(MB.requests, "post", return_value=resp):
            r = b.create_offer_poster(2, "Chicken Biryani", 20, "en")
        self.assertIn("not in your menu", r["text"])

    def test_video_not_in_menu(self):
        with mock.patch.object(MB.requests, "Session", side_effect=AssertionError("no video call expected")):
            r = self.bridge().create_offer_video(2, "Paneer Butter Masala", 15, "en")
        self.assertIn("not in your menu", r["text"])


class TestVideoBridge(Base):
    def test_video_success_registers_syncs_and_generates(self):
        fake = FakeVideoHttp(login_status=401)
        b = FakeBridge(dish={**DISH, "image": "data:image/jpeg;base64,DB_PHONE_PHOTO"})
        hd = (b"\xff\xd8HD-STUDIO", "jpg")
        with mock.patch.object(MB.requests, "Session", return_value=fake), \
                mock.patch.object(MB, "hd_dish_photo", return_value=hd) as hd_call, \
                mock.patch.object(MB, "_image_bytes", wraps=MB._image_bytes) as img_call:
            r = b.create_offer_video(2, "Chicken Biryani", 20, "en")
        urls = [c[1].rsplit("/", 1)[-1] for c in fake.calls]
        self.assertEqual(urls, ["login", "register", "logo", "food-images", "video-generate"])
        hd_call.assert_called_once_with("Chicken biriyani", "")
        upload = next(c for c in fake.calls if c[1].endswith("/food-images"))[2]
        self.assertEqual(upload["files"]["image"][1], hd[0])           # the shared HD photo is uploaded...
        self.assertNotIn("DB_PHONE_PHOTO", str([c.args for c in img_call.call_args_list]))  # ...never the DB one
        gen = fake.calls[-1][2]
        self.assertEqual(gen["json"], {"food_name": "Chicken biriyani", "offer_text": "20% OFF", "original_price": 250.0})
        self.assertEqual(gen["timeout"], C.VIDEO_TIMEOUT_S)
        self.assertGreaterEqual(C.VIDEO_TIMEOUT_S, 300)                    # renders take 2-4 minutes
        self.assertEqual(gen["headers"]["X-CSRF-Token"], "csrf-1")
        self.assertTrue(r["ok"])
        self.assertEqual(r["media"]["type"], "video")
        self.assertEqual(r["media"]["source_url"], "http://127.0.0.1:5050/api/saas/vendors/7/videos/x_cinematic_ad.mp4")
        self.assertEqual(r["media"]["url"], MB.video_proxy_url(2, "x_cinematic_ad.mp4"))
        self.assertTrue(r["media"]["url"].startswith(C.SLM_PUBLIC_URL + "/media/video/2/x_cinematic_ad.mp4?sig="))

    def test_video_without_hd_photo_uploads_no_dish_image(self):
        fake = FakeVideoHttp(login_status=401)
        b = FakeBridge(dish={**DISH, "image": "data:image/jpeg;base64,/9j/4AAQ"})
        with mock.patch.object(MB.requests, "Session", return_value=fake), \
                mock.patch.object(MB, "hd_dish_photo", return_value=None):
            b.create_offer_video(2, "Chicken Biryani", 20, "en")
        urls = [c[1].rsplit("/", 1)[-1] for c in fake.calls]
        self.assertNotIn("food-images", urls)                         # the video service searches itself

    def test_hd_dish_photo_reads_shared_cache(self):
        fake_mod = mock.Mock()
        fake_mod.resolve.return_value = (__file__, "hd_cache")
        with mock.patch.object(MB, "_hd_module", return_value=fake_mod):
            data, ext = MB.hd_dish_photo("Paneer Butter Masala")
        self.assertTrue(data.startswith(b'"""') or data)
        fake_mod.resolve.assert_called_once_with("Paneer Butter Masala", "", allow_category=False)

    def test_video_session_is_reused(self):
        fake = FakeVideoHttp(logo_url="/api/saas/vendors/7/logo")
        b = FakeBridge()
        with mock.patch.object(MB.requests, "Session", return_value=fake) as sess:
            b.create_offer_video(2, "Chicken Biryani", 20, "en")
            b.create_offer_video(2, "Chicken Biryani", 10, "en")
        self.assertEqual(sess.call_count, 1)
        self.assertEqual(sum(c[1].endswith("/login") for c in fake.calls), 1)
        # the shop's real logo is sent once per session (it replaces a text badge), never on every video
        self.assertEqual(sum(c[1].endswith("/logo") for c in fake.calls), 1)

    def test_video_without_logo_uses_a_text_badge(self):
        # vendor 4 (Faruzi) style: no logo_url in ziddu_db (or one this server cannot read) -> never refused
        for logo_url in (None, "", "file:///data/user/0/cache/logo.png"):
            fake = FakeVideoHttp()
            b = FakeBridge(profile={**PROFILE, "business_name": "Faruzi", "logo_url": logo_url})
            with mock.patch.object(MB.requests, "Session", return_value=fake), \
                    mock.patch.object(MB, "hd_dish_photo", return_value=None):
                r = b.create_offer_video(4, "Chicken Biryani", 20, "tanglish")
            self.assertTrue(r["ok"], logo_url)
            self.assertNotIn("logo venum", r["text"])
            up = [c for c in fake.calls if c[1].endswith("/logo")]
            self.assertEqual(len(up), 1, logo_url)
            name, data, mime = up[0][2]["files"]["logo"]
            self.assertEqual((name, mime), ("logo.png", "image/png"))
            self.assertTrue(data.startswith(b"\x89PNG"))

    def test_text_badge_is_a_real_image(self):
        from io import BytesIO
        from PIL import Image
        data, ext = MB.text_badge_logo("Faruzi")
        self.assertEqual(ext, "png")
        with Image.open(BytesIO(data)) as img:
            self.assertEqual(img.size, (512, 512))
            self.assertGreater(len(img.convert("RGBA").getcolors(maxcolors=100000) or [0, 0]), 1)   # not a flat square
        self.assertNotEqual(MB.text_badge_logo("Faruzi"), MB.text_badge_logo("Sri Krishna Bhavan"))
        self.assertIsNone(MB.text_badge_logo(""))

    def test_real_logo_replaces_an_earlier_badge(self):
        fake = FakeVideoHttp(logo_url="/api/saas/vendors/7/logo")        # the service already has the badge
        with mock.patch.object(MB.requests, "Session", return_value=fake), \
                mock.patch.object(MB, "hd_dish_photo", return_value=None):
            FakeBridge().create_offer_video(2, "Chicken Biryani", 20, "en")     # PROFILE has a real logo
        self.assertEqual(sum(c[1].endswith("/logo") for c in fake.calls), 1)

    def test_video_missing_address_is_polite(self):
        b = FakeBridge(profile={**PROFILE, "address": '{"text": ""}'})
        with mock.patch.object(MB.requests, "Session", side_effect=AssertionError("no call expected")):
            r = b.create_offer_video(2, "Chicken Biryani", 20, "en")
        self.assertIn("shop address", r["text"])

    def test_video_service_says_branding_missing(self):
        with mock.patch.object(MB.requests, "Session", return_value=FakeVideoHttp(generate_status=422)):
            r = FakeBridge().create_offer_video(2, "Chicken Biryani", 20, "en")
        self.assertFalse(r["ok"])
        self.assertIn("shop logo", r["text"])

    def test_dish_not_in_menu(self):
        r = FakeBridge(dish=None).create_offer_video(2, "Pizza", 20, "en")
        self.assertIn("not in your menu", r["text"])

    def test_video_offline(self):
        class Down:
            def post(self, *a, **k):
                raise requests.ConnectionError("refused")
        for lang, word in (("en", "offline"), ("tanglish", "offline"), ("ta", "இயங்கவில்லை")):
            with mock.patch.object(MB.requests, "Session", return_value=Down()):
                r = FakeBridge().create_offer_video(2, "Chicken Biryani", 20, lang)
            self.assertFalse(r["ok"])
            self.assertIsNone(r["media"])
            self.assertIn(word, r["text"])
            self.assertIn("Video" if lang != "ta" else "வீடியோ", r["text"])

    def test_expired_session_signs_in_again(self):
        first, second = FakeVideoHttp(generate_status=401), FakeVideoHttp(logo_url="/x")
        with mock.patch.object(MB.requests, "Session", side_effect=[first, second]):
            r = FakeBridge().create_offer_video(2, "Chicken Biryani", 20, "en")
        self.assertTrue(r["ok"])

    def test_chat_offline_end_to_end(self):
        """The whole chat path with both services down: a polite reply, never an error."""
        sec = make_secretary("secretary")
        with mock.patch.object(MB, "_default", FakeBridge()), \
                mock.patch.object(MB.requests, "post", side_effect=requests.ConnectionError()):
            a = ask_yes(sec, "Chicken Biryani ku 20% offer poster podu")
        self.assertIn("Poster generator service", a)
        self.assertIsNone(sec.take_media())


class StreamResp:
    def __init__(self, status, body=b"", headers=None):
        self.status_code, self._body, self.headers, self.closed = status, body, headers or {}, False

    def iter_content(self, n):
        for i in range(0, len(self._body), n):
            yield self._body[i:i + n]

    def close(self):
        self.closed = True


class TestVideoProxy(Base):
    """GET /media/video/<vendor>/<file>?sig=... on a real local server (mocked Video Service)."""

    @classmethod
    def setUpClass(cls):
        cls.srv = web.ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        web.threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def path(self, vid=2, name="x_cinematic_ad.mp4"):
        return MB.video_proxy_url(vid, name).replace(C.SLM_PUBLIC_URL, self.base)

    def test_streams_video(self):
        body = b"\x00\x00\x00 ftypmp42" * 100
        resp = StreamResp(200, body, {"Content-Type": "video/mp4", "Content-Length": str(len(body))})
        with mock.patch.object(MB.MediaBridge, "open_video", return_value=resp) as ov:
            r = requests.get(self.path(), timeout=5)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["Content-Type"], "video/mp4")
        self.assertEqual(r.content, body)
        self.assertEqual(ov.call_args.args[:2], (2, "x_cinematic_ad.mp4"))
        import time
        for _ in range(50):                    # the server closes the upstream just after the last byte is sent
            if resp.closed:
                break
            time.sleep(0.02)
        self.assertTrue(resp.closed)

    def test_range_request_for_seeking(self):
        resp = StreamResp(206, b"abcd", {"Content-Type": "video/mp4", "Content-Length": "4",
                                         "Content-Range": "bytes 0-3/1000", "Accept-Ranges": "bytes"})
        with mock.patch.object(MB.MediaBridge, "open_video", return_value=resp) as ov:
            r = requests.get(self.path(), headers={"Range": "bytes=0-3"}, timeout=5)
        self.assertEqual(r.status_code, 206)
        self.assertEqual(r.headers["Content-Range"], "bytes 0-3/1000")
        self.assertEqual(ov.call_args.args[2], "bytes=0-3")

    def test_bad_signature_is_refused(self):
        with mock.patch.object(MB.MediaBridge, "open_video", side_effect=AssertionError("must not stream")):
            bad = requests.get(self.path().split("?")[0] + "?sig=0000", timeout=5)
            other_vendor = requests.get(self.path().replace("/media/video/2/", "/media/video/3/"), timeout=5)
            traversal = requests.get(self.base + "/media/video/2/..%2Fsecret.mp4?sig=x", timeout=5)
        self.assertEqual((bad.status_code, other_vendor.status_code, traversal.status_code), (403, 403, 403))

    def test_service_offline(self):
        with mock.patch.object(MB.MediaBridge, "open_video", side_effect=requests.ConnectionError()):
            r = requests.get(self.path(), timeout=5)
        self.assertEqual(r.status_code, 503)
        self.assertIn("offline", r.json()["error"])

    def test_open_video_uses_session(self):
        class Http(FakeVideoHttp):
            def get(self, url, **kw):
                self.calls.append(("GET", url, kw))
                return StreamResp(200, b"v")
        fake = Http(logo_url="/x")
        with mock.patch.object(MB.requests, "Session", return_value=fake):
            r = FakeBridge().open_video(2, "a.mp4", "bytes=0-")
        get = fake.calls[-1]
        self.assertEqual(get[1], "http://127.0.0.1:5050/api/saas/vendors/7/videos/a.mp4")
        self.assertEqual(get[2]["headers"], {"Range": "bytes=0-"})
        self.assertEqual(r.status_code, 200)


# ---------------------------------------------------------------- guided, step-by-step offer poster / video
GUIDED_MENU = [{"id": 2, "product_name": "Chicken biriyani", "price": 250},
               {"id": 5, "product_name": "Mutton Biryani", "price": 320},
               {"id": 7, "product_name": "Veg Biryani", "price": 180},
               {"id": 9, "product_name": "Chicken 65", "price": 160}]
OK_POSTER = {"ok": True, "text": "Unga offer poster ready", "media": {"type": "poster", "url": "http://p/x.png"}}
OK_VIDEO = {"ok": True, "text": "Unga offer video ready", "media": {"type": "video", "url": "http://v/x.mp4"}}


READ_BACK = re.compile(r"Create pannava\? \(Yes / No\)|Shall I create it\? \(Yes / No\)|உருவாக்கவா\?")


def ask_yes(sec, text):
    """Secretary.ask, answering "yes" to the read-back before anything is made (the read-back is kept on sec)."""
    a = sec.ask(text)
    if READ_BACK.search(a or ""):
        sec.read_back = a
        a = sec.ask("yes")
    return a


class MenuBridge(MB.MediaBridge):
    """MediaBridge reading a fixed menu instead of ziddu_db (menu_matches / find_dish run for real on it)."""

    def __init__(self, menu=GUIDED_MENU):
        super().__init__(db_connect=_no_db)
        self.menu = menu

    def menu_items(self, vendor_id):
        return [dict(r) for r in self.menu]


class GuidedBase(Base):
    def setUp(self):
        super().setUp()
        self.mb = MenuBridge()
        p = mock.patch.object(MB, "bridge", return_value=self.mb)
        p.start()
        self.addCleanup(p.stop)
        self.poster = mock.patch.object(self.mb, "create_offer_poster", return_value=dict(OK_POSTER)).start()
        self.video = mock.patch.object(self.mb, "create_offer_video", return_value=dict(OK_VIDEO)).start()
        self.addCleanup(mock.patch.stopall)
        self.sec = make_secretary("secretary")
        self.sec.media_flow = MB.OfferMediaFlow(2, mb=self.mb)
        self.sec.offer = None

    def say(self, text, confirm=True):
        """One message. A read-back ("Naan purinjadhu: ... Create pannava? (Yes / No)") is checked - nothing made
        yet - and answered "yes" (confirm=False leaves it waiting), as the vendor does."""
        made = (self.poster.call_count, self.video.call_count)
        a = self.sec.ask(text)
        if confirm and READ_BACK.search(a or ""):
            self.assertEqual((self.poster.call_count, self.video.call_count), made, "made before the Yes")
            self.read_back = a
            a = self.sec.ask("yes")
        return a, self.sec.form_data, self.sec.take_media()


class TestGuidedOfferFlow(GuidedBase):
    def test_full_guided_flow_oru_offer_podu_to_bogo_poster(self):
        a, f, m = self.say("oru offer podu")
        self.assertIn("Endha dish", a)
        self.assertIn("cancel", a.lower())                                  # how to stop, said once
        self.assertEqual((f["form_type"], f["step"], f["completed"]), ("offer_media", "dish", False))
        self.assertIsNone(m)

        a, f, m = self.say("Chicken Biryani")
        self.assertIn("Poster create pannava illa Offer Video create pannava", a)
        self.assertEqual((f["step"], f["fields"]["dish"]), ("kind", "Chicken biriyani"))   # the menu's own spelling

        a, f, m = self.say("poster")
        self.assertIn("Enna offer poda poringa", a)
        self.assertIn("Buy 1 Get 1", a)
        self.assertEqual((f["step"], f["fields"]["media_type"]), ("offer", "poster"))
        self.poster.assert_not_called()

        a, f, m = self.say("Buy 1 Get 1", confirm=False)                     # the read-back, nothing made yet
        self.assertIn("Naan purinjadhu: Chicken biriyani - BUY 1 GET 1 - poster. Create pannava? (Yes / No)", a)
        self.assertEqual((f["step"], f["completed"], f["fields"]["offer"]), ("confirm", True, "BUY 1 GET 1"))
        self.poster.assert_not_called()
        a, f, m = self.say("yes")
        self.poster.assert_called_once()
        args, kw = self.poster.call_args
        self.assertEqual(args[:3], (2, "Chicken biriyani", None))           # no percentage...
        self.assertEqual(kw["offer_text"], "BUY 1 GET 1")                  # ...the offer goes as text
        self.assertEqual(m, OK_POSTER["media"])                             # shown in the chat
        self.assertIsNone(f)                                                # made: no form left open
        self.video.assert_not_called()

        self.say("thank you")                                               # the finished form is not shown again
        self.assertIsNone(self.sec.form_data)

    def test_partial_offer_poster_podu_skips_the_format_question(self):
        a, f, _ = self.say("offer poster podu")
        self.assertIn("Endha dish", a)
        self.assertEqual((f["step"], f["fields"]["media_type"]), ("dish", "poster"))
        a, f, _ = self.say("Chicken Biryani")
        self.assertIn("Enna offer poda poringa", a)                        # poster already known: no step 2
        self.assertNotIn("Offer Video create pannava", a)
        a, f, m = self.say("20%")
        args, kw = self.poster.call_args
        self.assertEqual(args[:3], (2, "Chicken biriyani", 20.0))
        self.assertIsNone(kw["offer_text"])
        self.assertEqual(m["type"], "poster")

    def test_offer_video_podu_then_number_choices(self):
        a, f, _ = self.say("offer video podu")
        self.assertEqual(f["fields"]["media_type"], "video")
        a, f, _ = self.say("biryani")                                       # three biryanis on the menu
        self.assertIn("1. Chicken biriyani", a)
        self.assertIn("3. Veg Biryani", a)
        self.assertEqual(f["step"], "dish")
        a, f, _ = self.say("9")
        self.assertIn("number", a.lower())                                  # not one of the options
        a, f, _ = self.say("poster")                                        # no number: the options stay open
        self.assertIn("2. Mutton Biryani", a)
        a, f, _ = self.say("2")
        self.assertEqual(f["fields"]["dish"], "Mutton Biryani")
        a, f, m = self.say("Rs.50 off")
        args, kw = self.video.call_args
        self.assertEqual(args[:3], (2, "Mutton Biryani", None))
        self.assertEqual(kw["offer_text"], "RS.50 OFF")
        self.assertEqual(m["type"], "video")

    def test_choose_video_by_number_and_all_details_in_one_reply(self):
        self.say("offer create pannanum")
        a, f, _ = self.say("Chicken 65")
        self.assertIn("1. Poster", a)
        a, f, m = self.say("2")
        self.assertEqual(f["step"], "offer")
        a, f, m = self.say("bogo")
        self.assertEqual(self.video.call_args.kwargs["offer_text"], "BUY 1 GET 1")
        self.video.reset_mock()
        self.say("oru offer podu")
        a, f, m = self.say("Veg Biryani video 15%")                         # everything at once: made straight away
        args, kw = self.video.call_args
        self.assertEqual(args[:3], (2, "Veg Biryani", 15.0))

    def test_dish_not_in_menu_is_asked_again(self):
        self.say("oru offer podu")
        a, f, _ = self.say("Paneer Butter Masala")
        self.assertIn("menu la illa", a)
        self.assertIn("Add pannava? (Yes / No)", a)                         # offers to add it (no dead end)
        self.assertEqual((f["step"], f["fields"]["dish"]), ("add_confirm", None))
        a, f, _ = self.say("Chicken Biryani")                               # ...or another dish that IS on the menu
        self.assertEqual(f["step"], "kind")

    def test_cancel_at_any_step(self):
        for steps in (["oru offer podu"], ["oru offer podu", "Chicken Biryani"],
                      ["oru offer podu", "Chicken Biryani", "poster"]):
            self.sec.media_flow.cancel()
            for s in steps:
                self.say(s)
            a, f, m = self.say("cancel")
            self.assertIn("cancel", a.lower())
            self.assertIsNone(f)
            self.assertIsNone(m)
        self.poster.assert_not_called()
        self.video.assert_not_called()

    def test_app_offer_only_goes_to_the_offer_editor(self):
        self.sec.offer = mock.Mock(pending=None)
        self.sec.offer.start.return_value = "Percentage ah fixed amount ah?"
        self.say("oru offer podu")
        self.say("Chicken Biryani")
        a, f, m = self.say("3")
        self.sec.offer.start.assert_called_once()
        self.assertIn("Chicken biriyani", self.sec.offer.start.call_args.args[0])
        self.assertEqual(a, "Percentage ah fixed amount ah?")
        self.poster.assert_not_called()

    def test_whole_menu_goes_to_the_offer_editor(self):
        self.sec.offer = mock.Mock(pending=None)
        self.sec.offer.start.return_value = "Percentage ah fixed amount ah?"
        self.say("create an offer")
        a, f, m = self.say("all")
        self.assertIn("ellaa items", self.sec.offer.start.call_args.args[0])
        self.assertIsNone(self.sec.media_flow.pending)

    def test_other_roles_hand_off_guided_offer_to_secretary(self):
        sec = make_secretary("admin")
        sec.ask("oru offer podu")
        self.assertEqual(sec.switch_to, "marketing")


class TestAddToMenuThenMedia(GuidedBase):
    """A dish not on the menu: offer to add it -> Yes -> price -> category -> the poster / video is made at once."""

    def setUp(self):
        super().setUp()
        self.mb.menu = [dict(r) for r in GUIDED_MENU]                      # this test adds to its own copy
        self.added = []

        def adder(name, price, category):
            self.added.append((name, price, category))
            row = {"id": 100 + len(self.added), "product_name": name, "price": price}
            self.mb.menu.append(row)
            return row

        self.sec.media_flow.adder = adder
        self.sec.media_flow.categories = lambda: ["Starters", "Main Course", "Desserts"]

    def test_single_shot_poster_add_yes_price_category_then_auto_poster(self):
        a, f, m = self.say("Peking Duck ku 20% offer poster podu")
        self.poster.assert_not_called()
        self.assertIn("'Peking Duck' unga menu la illa", a)
        self.assertIn("menu la add pannittu, udane offer poster create panni tharen! Add pannava? (Yes / No)", a)
        self.assertTrue(self.sec.awaiting_confirm)                         # the app shows Yes / No
        self.assertEqual((f["form_type"], f["step"]), ("offer_media", "add_confirm"))
        self.assertEqual(f["fields"]["new_dish"]["name"], "Peking Duck")

        a, f, m = self.say("yes")
        self.assertIn("price evlo", a)
        self.assertEqual(f["step"], "add_price")

        a, f, m = self.say("450")
        self.assertIn("category", a.lower())
        self.assertIn("2. Main Course", a)                                 # the vendor's own categories
        self.assertEqual((f["step"], f["fields"]["new_dish"]["price"]), ("add_category", 450.0))
        self.poster.assert_not_called()

        a, f, m = self.say("2")
        self.assertEqual(self.added, [("Peking Duck", 450.0, "Main Course")])   # inserted once
        args, kw = self.poster.call_args                                    # ...and the poster made at once,
        self.assertEqual(args[:3], (2, "Peking Duck", 20.0))               # nothing asked again
        self.assertIn("ippo unga menu la irukku", self.read_back)          # said with the read-back
        self.assertIn("Unga offer poster ready", a)
        self.assertEqual(m["type"], "poster")
        self.assertIsNone(f)                                                # made: no form left open

    def test_single_shot_video_with_custom_offer_and_new_category(self):
        a, f, m = self.say("Karupatti Halwa ku Buy 1 Get 1 offer video podu")
        self.assertIn("offer video create panni tharen", a)
        self.say("yes 120")                                                 # the price in the same reply
        a, f, m = self.say("Sweets")                                       # a new category name
        self.assertEqual(self.added, [("Karupatti Halwa", 120.0, "Sweets")])
        args, kw = self.video.call_args
        self.assertEqual(args[:3], (2, "Karupatti Halwa", None))
        self.assertEqual(kw["offer_text"], "BUY 1 GET 1")
        self.assertEqual(m["type"], "video")

    def test_no_cancels_cleanly(self):
        self.say("Peking Duck ku 20% offer poster podu")
        a, f, m = self.say("no")
        self.assertIn("add pannala", a)
        self.assertIsNone(f)
        self.assertFalse(self.sec.awaiting_confirm)
        self.assertEqual(self.added, [])
        self.poster.assert_not_called()

    def test_guided_flow_dish_not_in_menu_offers_add_then_resumes(self):
        self.say("oru offer podu")
        a, f, _ = self.say("Ramen")
        self.assertIn("Add pannava? (Yes / No)", a)
        self.say("yes")
        self.say("Rs.300")
        a, f, _ = self.say("1")
        self.assertEqual(self.added, [("Ramen", 300.0, "Starters")])
        self.assertIn("Poster create pannava illa Offer Video", a)          # back in the flow where it left off
        self.say("poster")
        self.say("10%")
        self.assertEqual(self.poster.call_args.args[:3], (2, "Ramen", 10.0))

    def test_bad_price_and_bad_category_number_are_asked_again(self):
        self.say("Peking Duck ku 20% offer poster podu")
        self.say("yes")
        a, f, _ = self.say("konjam costly")
        self.assertEqual(f["step"], "add_price")
        self.say("450")
        a, f, _ = self.say("9")
        self.assertEqual(f["step"], "add_category")
        self.assertEqual(self.added, [])

    def test_menu_write_failure_is_polite(self):
        def broken(*a):
            raise RuntimeError("db down")
        self.sec.media_flow.adder = broken
        self.say("Peking Duck ku 20% offer poster podu")
        self.say("yes")
        self.say("450")
        a, f, m = self.say("2")
        self.assertIn("menu la add panna mudiyala", a)
        self.assertIsNone(f)
        self.poster.assert_not_called()

    def test_existing_dish_typed_at_yes_no_switches_to_it(self):
        self.say("Chiken Briyani Special ku 20% offer poster podu".replace("Special", "Royal"))
        a, f, m = self.say("Chicken Biryani")                               # meant a dish that is on the menu
        self.assertEqual(self.added, [])
        self.assertEqual(self.poster.call_args.args[:3], (2, "Chicken biriyani", 20.0))


class TestCuisinePrompt(unittest.TestCase):
    def setUp(self):
        self.HD = MB._hd_module()

    def test_local_and_international_dishes(self):
        cases = {"Nattu Kozhi Curry": "Tamil Chettinad", "Karupatti Halwa": "palm-jaggery", "Parotta": "salna",
                 "Kari Dosa": "Madurai", "Peking Duck": "Chinese", "Ramen": "Japanese", "Sushi": "nigiri",
                 "Tacos": "Mexican", "Paella": "saffron", "Kothu Parotta": "shredded"}
        for dish, word in cases.items():
            p = self.HD.build_food_prompt(dish)
            self.assertTrue(p.startswith(f"Authentic {dish}"), p)
            self.assertIn(word, p, dish)
            self.assertIn("ultra-realistic 4k commercial restaurant food photography", p)
            self.assertIn("no text, no watermark", p)

    def test_unknown_dish_still_gets_authentic_prompt(self):
        p = self.HD.build_food_prompt("Grandma Special Curry (Bone)")
        self.assertTrue(p.startswith("Authentic Grandma Special Curry cuisine dish"), p)

    def test_cloudflare_receives_the_cuisine_prompt(self):
        with mock.patch.dict("os.environ", {"CLOUDFLARE_ACCOUNT_ID": "acc", "CLOUDFLARE_API_TOKEN": "tok",
                                            "HD_SIMULATE_CF_EXHAUSTED": ""}), \
                mock.patch("requests.post", return_value=Resp(429, {"errors": [{"message": "daily neurons"}]})) as post:
            data, why = self.HD.cloudflare_photo("Peking Duck")
        self.assertEqual((data, why), (None, "quota"))
        self.assertIn("Chinese (Beijing)", post.call_args.kwargs["json"]["prompt"])


class TestNicknameCheckIn(Base):
    """'un name bro' saves 'Bro'; afterwards 'bro irrukiya' / 'hey bro' / 'bro' is a friendly check-in."""

    def setUp(self):
        super().setUp()
        import nicknames
        self.nn = nicknames
        nicknames.set_name(2, "secretary", "Bro")
        self.addCleanup(nicknames.set_name, 2, "secretary", None)

    def test_detector(self):
        for t in ["bro irrukiya", "Bro", "hey bro", "bro irukiya?", "dei bro irukkiya", "bro are you there", "irukiya bro"]:
            self.assertTrue(self.nn.is_check_in(t, "Bro"), t)
        for t in ["bro biryani price enna", "brother", "hey", "irukiya", "bro add masala dosa"]:
            self.assertFalse(self.nn.is_check_in(t, "Bro"), t)
        self.assertFalse(self.nn.is_check_in("bro irrukiya", None))

    def test_tanglish_check_in(self):
        for t in ["bro irrukiya", "bro irukiya?", "dei bro irukkiya"]:
            self.assertEqual(make_secretary("secretary").ask(t), "Irukken Bro! Sollunga, enna help venum?", t)

    def test_hey_bro_is_not_the_plain_greeting(self):
        a = make_secretary("secretary").ask("hey bro")
        self.assertTrue(a.startswith(("Irukken Bro!", "I'm right here!")), a)     # a check-in, not "Vanakkam! Naan Bro..."

    def test_english_and_tamil(self):
        self.assertEqual(make_secretary("secretary").ask("Bro are you there?"), "I'm right here! How can I help you?")
        self.nn.set_name(2, "secretary", "லவ்")
        self.assertEqual(make_secretary("secretary").ask("லவ் இருக்கியா"), "இருக்கேன்! சொல்லுங்க, என்ன உதவி வேணும்?")   # spoken Tamil

    def test_saving_the_name_still_works(self):
        self.nn.set_name(2, "secretary", None)
        a = make_secretary("secretary").ask("un name bro")
        self.assertIn("Bro", a)
        self.assertEqual(self.nn.get(2, "secretary"), "Bro")


class TestPriceClauseAndBoth(GuidedBase):
    def test_price_clauses_never_reach_the_dish_name(self):
        cases = {"mutton biriyani poster venum offer buy 1 get 1 at 600 poster and video create pannu": "Mutton Biriyani",
                 "Chicken Biryani for Rs.600 20% offer poster podu": "Chicken Biryani",
                 "Mutton Biryani @ 550 buy 1 get 1 video podu": "Mutton Biryani",
                 "Veg Biryani 150 rs ku 10% poster podu": "Veg Biryani",
                 "Biryani ku Rs.50 off poster podu": "Biryani",
                 "Chicken 65 ku 20% poster podu": "Chicken 65"}             # a number that IS the name stays
        for text, dish in cases.items():
            self.assertEqual(MB.parse_media_command(text)["dish"], dish, text)
        self.assertEqual(MB.parse_media_command("Biryani ku Rs.50 off poster podu")["offer_text"], "RS.50 OFF")

    def test_live_case_matches_the_menu_and_makes_both(self):
        a, f, m = self.say("mutton biriyani poster venum offer buy 1 get 1 at 600 poster and video create pannu")
        self.assertNotIn("menu la illa", a)                                 # no "Mutton Biryani At 600" offered
        self.assertIsNone(self.sec.media_flow.pending)
        p_args, p_kw = self.poster.call_args
        v_args, v_kw = self.video.call_args
        self.assertEqual((p_args[1], p_kw["offer_text"]), ("Mutton Biryani", "BUY 1 GET 1"))   # the menu's spelling
        self.assertEqual((v_args[1], v_kw["offer_text"]), ("Mutton Biryani", "BUY 1 GET 1"))
        self.assertIn("Unga offer poster ready", a)
        self.assertIn("Unga offer video ready", a)
        self.assertEqual(m["type"], "poster")                               # media = the first
        self.assertEqual([x["type"] for x in self.sec.take_media_items()], ["poster", "video"])   # both, poster first

    def test_web_answer_returns_both_media_items(self):
        sec = self.sec
        with mock.patch.object(web, "get_secretary", return_value={"sec": sec, "lock": __import__("threading").Lock()}), \
                mock.patch.object(web, "log_chat"):
            web.answer("dev", 2, "secretary", "Veg Biryani ku 10% poster and video podu")
            out = web.answer("dev", 2, "secretary", "yes")
        self.assertEqual([x["type"] for x in out["media_items"]], ["poster", "video"])
        self.assertEqual(out["media"]["type"], "poster")

    def test_guided_flow_accepts_both(self):
        self.say("oru offer podu")
        a, f, _ = self.say("Chicken 65")
        self.assertIn("both", a)
        a, f, _ = self.say("both")
        self.assertEqual(f["fields"]["media_type"], "both")
        self.say("15%")
        self.assertEqual(self.poster.call_args.args[1], "Chicken 65")
        self.assertEqual(self.video.call_args.args[1], "Chicken 65")


class TestWhyFailed(GuidedBase):
    def fail_video(self, reason, text="Sorry, video ready panna mudiyala."):
        self.video.return_value = {"ok": False, "text": text, "media": None, "reason": reason}

    def test_enna_problem_explains_no_photo(self):
        self.fail_video("no_photo")
        self.say("Mutton Biryani ku Buy 1 Get 1 video podu")
        a, f, m = self.say("enna problem")
        self.assertIn("Mutton Biryani video la nadandhadhu", a)
        self.assertIn("HD photo", a)
        self.assertIn("Marupadi kelunga", a)

    def test_english_and_tamil_follow_ups(self):
        self.fail_video("offline")
        self.say("Create an offer video for Mutton Biryani 20% off")
        a, _, _ = self.say("what happened?")
        self.assertIn("engine was not running", a)
        a, _, _ = self.say("என்ன பிரச்சனை")
        self.assertIn("இயங்கவில்லை", a)

    def test_service_error_detail_is_passed_on(self):
        self.fail_video("service_error:Cannot render video without verified local visual assets.")
        self.say("Mutton Biryani ku 20% offer video podu")
        a, _, _ = self.say("why failed")
        self.assertIn("Cannot render video without verified local visual assets", a)

    def test_success_clears_the_error(self):
        self.fail_video("offline")
        self.say("Mutton Biryani ku 20% offer video podu")
        self.video.return_value = dict(OK_VIDEO)
        self.say("Mutton Biryani ku 20% offer video podu")
        self.assertIsNone(self.sec._last_error)

    def test_bridge_tags_the_no_photo_failure(self):
        class NoPhotoVideoHttp(FakeVideoHttp):
            def post(self, url, **kw):
                if url.endswith("/api/video-generate"):
                    self.calls.append(("POST", url, kw))
                    return Resp(422, {"success": False,
                                      "error": "Cannot render video without verified local visual assets."})
                return super().post(url, **kw)

        fake = NoPhotoVideoHttp(login_status=401)
        with mock.patch.object(MB.requests, "Session", return_value=fake), \
                mock.patch.object(MB, "hd_dish_photo", return_value=None):
            r = FakeBridge().create_offer_video(2, "Chicken Biryani", 20, "tanglish")
        self.assertFalse(r["ok"])
        self.assertEqual(r["reason"], "no_photo")
        self.assertIn("photo kidaikkala", r["text"])

    def test_slow_render_is_a_timeout_not_offline(self):
        class SlowVideoHttp(FakeVideoHttp):
            def post(self, url, **kw):
                if url.endswith("/api/video-generate"):
                    raise requests.Timeout("read timed out")
                return super().post(url, **kw)

        with mock.patch.object(MB.requests, "Session", return_value=SlowVideoHttp(login_status=401)), \
                mock.patch.object(MB, "hd_dish_photo", return_value=None):
            r = FakeBridge().create_offer_video(2, "Chicken Biryani", 20, "tanglish")
        self.assertEqual(r["reason"], "timeout")
        self.assertNotIn("offline", r["text"])
        self.assertIn("still rendering", MB.explain_error({"kind": "video", "reason": "timeout"}, "en"))

    def test_web_process_has_the_shared_photo_keys(self):
        """Root cause of ref 146d9329: web.py had no Cloudflare keys, so no HD photo was uploaded for a new dish."""
        import importlib
        env = {k: v for k, v in os.environ.items() if not k.startswith("CLOUDFLARE_")}
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, env, clear=True):
            Path(d, ".env").write_text("DB_PASSWORD=secret\nCLOUDFLARE_ACCOUNT_ID=acc1\nCLOUDFLARE_API_TOKEN=tok1\n",
                                       encoding="utf-8")
            C._load_shared_photo_keys(str(Path(d, ".env")))
            self.assertEqual((os.environ.get("CLOUDFLARE_ACCOUNT_ID"), os.environ.get("CLOUDFLARE_API_TOKEN")),
                             ("acc1", "tok1"))
            self.assertNotIn("DB_PASSWORD", os.environ)                  # never the poster service's DB settings


class TestSingleShotStillDirect(GuidedBase):
    """One sentence with everything: one read-back and one Yes, no step-by-step questions."""
    def test_percent_poster_made_at_once(self):
        a, f, m = self.say("Chicken Biryani ku 20% offer poster create pannu")
        args, kw = self.poster.call_args
        self.assertEqual(args[:3], (2, "Chicken biriyani", 20.0))                  # one Yes, then the menu's spelling
        self.assertIsNone(f)                                                # no questions, no form
        self.assertEqual(m["type"], "poster")

    def test_bogo_video_made_at_once(self):
        a, f, m = self.say("Mutton Biryani ku Buy 1 Get 1 video podu")
        args, kw = self.video.call_args
        self.assertEqual(args[:3], (2, "Mutton Biryani", None))
        self.assertEqual(kw["offer_text"], "BUY 1 GET 1")
        self.assertIsNone(f)
        self.assertEqual(m["type"], "video")

    def test_value_without_media_word_stays_an_app_offer(self):
        self.assertFalse(MB.starts_guided_offer("biryani ku 10% discount podu"))
        self.assertIsNone(MB.parse_media_command("biryani ku 10% discount podu"))
        self.assertFalse(MB.starts_guided_offer("active offers enna"))


class TestOfferText(Base):
    def test_parse_offer(self):
        cases = {"20%": (20.0, None), "15 percent off": (15.0, None), "Buy 1 Get 1": (None, "BUY 1 GET 1"),
                 "buy 2 get 1 free": (None, "BUY 2 GET 1"), "BOGO": (None, "BUY 1 GET 1"), "1+1": (None, "BUY 1 GET 1"),
                 "Rs.50 off": (None, "RS.50 OFF"), "₹40": (None, "RS.40 OFF"), "30 rupees off": (None, "RS.30 OFF"),
                 "combo": (None, "COMBO OFFER")}
        for text, (d, t) in cases.items():
            o = MB.parse_offer(text)
            self.assertEqual((o["discount"], o["offer_text"]), (d, t), text)
        self.assertIsNone(MB.parse_offer("Chicken Biryani"))

    def test_bogo_poster_sends_offer_text_without_crashing(self):
        b = FakeBridge()
        ok = Resp(200, {"poster_url": "/static/posters/x.png", "food": "Chicken biriyani", "offer_text": "BUY 1 GET 1",
                        "original_price": 250.0, "offer_price": 250.0})
        with mock.patch.object(MB.requests, "post", return_value=ok) as post:
            r = b.create_offer_poster(2, "Chicken Biryani", None, "tanglish", offer_text="BUY 1 GET 1")
        form = post.call_args.kwargs["data"]
        self.assertEqual((form["offer_text"], form["discount"]), ("BUY 1 GET 1", "0"))
        self.assertTrue(r["ok"])
        self.assertIn("BUY 1 GET 1", r["text"])
        self.assertNotIn("→", r["text"])                                    # the price does not change

    def test_bogo_video_sends_offer_text_without_crashing(self):
        fake = FakeVideoHttp(login_status=401)
        with mock.patch.object(MB.requests, "Session", return_value=fake), \
                mock.patch.object(MB, "hd_dish_photo", return_value=None):
            r = FakeBridge().create_offer_video(2, "Chicken Biryani", None, "en", offer_text="BUY 1 GET 1")
        gen = fake.calls[-1][2]["json"]
        self.assertEqual(gen["offer_text"], "BUY 1 GET 1")
        self.assertTrue(r["ok"])
        self.assertIn("BUY 1 GET 1", r["text"])

    def test_tamil_reply_keeps_custom_offer_text(self):
        self.assertEqual(MB._ta_label("20% OFF"), "20% தள்ளுபடி")
        self.assertEqual(MB._ta_label("BUY 1 GET 1"), "BUY 1 GET 1")


# ------------------------------------------------------------------ menu edit: field first, value next
import menu_editor as ME  # noqa: E402

BIRYANI_ROW = {"id": 31, "product_name": "Mutton Biryani", "price": 259.0, "category_name": "Biryani",
               "is_available": 1, "is_bestseller": 0}


class FieldEditor(ME.MenuEditor):
    def __init__(self):
        super().__init__(2, chat_fn=lambda *a, **k: "{}")

    def _categories(self):
        return [{"id": 1, "category_name": "Biryani"}, {"id": 2, "category_name": "Starters"}]

    def _find_items(self, name):
        return [dict(BIRYANI_ROW)], []


class TestFieldOnlyEdit(unittest.TestCase):
    def editor(self):
        e = FieldEditor()
        e.pending = ME.Pending(action="edit", data={"item": "Mutton Biryani"})
        first = e._advance("tanglish")
        self.assertEqual(e.pending.waiting, "change")
        self.assertIn("enna maathanum", first)
        return e

    def test_price_alone_asks_the_new_price_then_confirms(self):
        e = self.editor()
        a = e.reply("price", "price", "tanglish")
        self.assertEqual(a, "Mutton Biryani-ku pudhu price evlo vaikkanum?")
        self.assertEqual(e.pending.waiting, "change_value")
        a = e.reply("600", "600", "tanglish")
        self.assertEqual(e.pending.waiting, "confirm")
        self.assertIn("600", a)

    def test_english_question(self):
        e = self.editor()
        self.assertEqual(e.reply("price", "price", "en"), "What should the new price be for Mutton Biryani?")

    def test_direct_styles_unchanged(self):
        for said in ("price 600", "600"):
            e = self.editor()
            e.reply(said, said, "tanglish")
            self.assertEqual(e.pending.waiting, "confirm", said)
            self.assertEqual(e.pending.data["price"], 600.0)

    def test_other_fields(self):
        e = self.editor()
        self.assertIn("pudhu peyar", e.reply("peyar", "name", "tanglish"))
        e.reply("Hyderabadi Mutton Biryani", "Hyderabadi Mutton Biryani", "tanglish")
        self.assertEqual(e.pending.data["new_name"], "Hyderabadi Mutton Biryani")
        self.assertEqual(e.pending.waiting, "confirm")

        e = self.editor()
        self.assertIn("Starters", e.reply("category", "category", "en"))
        e.reply("starters", "starters", "en")
        self.assertEqual(e.pending.data["category"], "Starters")

        e = self.editor()
        e.reply("description", "description", "en")
        e.reply("Slow-cooked dum biryani", "Slow-cooked dum biryani", "en")
        self.assertEqual(e.pending.data["description"], "Slow-cooked dum biryani")

        e = self.editor()
        self.assertIn("out of stock", e.reply("availability", "availability", "en"))
        e.reply("no", "no", "en")                       # "no" here = out of stock, not cancel
        self.assertIsNotNone(e.pending)
        self.assertIs(e.pending.data["available"], False)

    def test_bad_price_asks_again(self):
        e = self.editor()
        e.reply("price", "price", "en")
        e.reply("abc", "abc", "en")
        self.assertEqual(e.pending.waiting, "change_value")
        e.reply("600", "600", "en")
        self.assertEqual(e.pending.waiting, "confirm")

    def test_field_only_detection(self):
        self.assertEqual(ME._field_only("price"), "price")
        self.assertEqual(ME._field_only("price change pannu"), "price")
        self.assertEqual(ME._field_only("விலை"), "price")
        self.assertIsNone(ME._field_only("price 600"))
        self.assertIsNone(ME._field_only("mutton biryani"))


# ------------------------------------------------------------------ poster refresh + chat page buttons
class TestPosterRefresh(Base):
    def ok_resp(self, url="/static/posters/p2.jpg"):
        return Resp(200, {"poster_url": url, "food": "Mutton Biryani", "original_price": 259, "offer_price": 259,
                          "offer_text": "BUY 1 GET 1"})

    def test_poster_result_carries_what_refresh_needs(self):
        with mock.patch.object(MB, "_image_bytes", return_value=None), \
                mock.patch.object(MB.requests, "post", return_value=self.ok_resp()):
            r = FakeBridge().create_offer_poster(2, "Chicken Biryani", None, "tanglish", offer_text="BUY 1 GET 1")
        self.assertEqual(r["media"]["refresh"]["offer_text"], "BUY 1 GET 1")
        self.assertEqual(r["media"]["refresh"]["format"], "4:5")
        self.assertTrue(r["media"]["refresh"]["dish"])

    def test_refresh_replays_same_dish_and_offer(self):
        with mock.patch.object(MB, "_image_bytes", return_value=None), \
                mock.patch.object(MB.requests, "post", return_value=self.ok_resp("/static/posters/new.jpg")) as post:
            r = FakeBridge().refresh_poster(2, {"dish": "Chicken Biryani", "offer_text": "BUY 1 GET 1",
                                                "discount": None, "language": "en", "format": "4:5"})
        body = post.call_args.kwargs["json"]
        self.assertEqual((body["offer_text"], body["poster_layout"], body["vendor_id"]), ("BUY 1 GET 1", "studio_500", 2))
        self.assertTrue(r["ok"])
        self.assertTrue(r["media"]["url"].endswith("/static/posters/new.jpg"))

    def test_refresh_endpoint(self):
        fake = mock.Mock()
        fake.refresh_poster.return_value = {"ok": True, "text": "ready", "media": {"type": "poster", "url": "u"},
                                            "reason": None}
        with mock.patch.object(MB, "bridge", return_value=fake):
            out = web.refresh_poster({"vendor_id": "2", "dish": "Mutton Biryani", "offer_text": "BUY 1 GET 1"})
        self.assertTrue(out["ok"])
        self.assertEqual(fake.refresh_poster.call_args.args[0], 2)
        with self.assertRaises(ValueError):
            web.refresh_poster({"vendor_id": 2})
        with self.assertRaises(ValueError):
            web.refresh_poster({"vendor_id": "x", "dish": "a"})

    def test_chat_page_has_links_and_buttons(self):
        page = (ROOT / "chat.html").read_text(encoding="utf-8")
        for needle in ("function linkify", "target = '_blank'", "rel = 'noopener'", "Open", "Download",
                       "dl.download", "Change Color / Refresh Design", "/api/poster/refresh", "/media/poster?url="):
            self.assertIn(needle, page)
        self.assertNotIn("b.textContent = text", page)       # reply text goes through linkify


class TestPosterDownloadGuard(unittest.TestCase):
    """GET /media/poster only fetches the Poster service's own static files."""

    def call(self, url):
        h = web.Handler.__new__(web.Handler)
        from urllib.parse import quote
        h.path = "/media/poster?url=" + quote(url, safe="") + "&name=x.jpg"
        sent = {}
        h._send = lambda code, body, *a: sent.update(code=code)
        with mock.patch("requests.get") as get:
            get.return_value = mock.Mock(status_code=200, headers={"Content-Type": "image/jpeg"}, content=b"jpg")
            h.send_response = lambda c: sent.update(code=c)
            h.send_header = lambda *a: None
            h.end_headers = lambda: None
            h.wfile = mock.Mock()
            h._poster_download()
            return sent["code"], get.called

    def test_only_poster_service_static(self):
        base = C.POSTER_SERVICE_URL.rstrip("/")
        self.assertEqual(self.call(base + "/static/posters/a.jpg"), (200, True))
        self.assertEqual(self.call(base + "/output/posters/a.png"), (200, True))
        self.assertEqual(self.call("http://example.com/static/a.jpg"), (403, False))
        self.assertEqual(self.call(base + "/api/v1/poster"), (403, False))
        self.assertEqual(self.call(base + "/static/../.env"), (403, False))


# ------------------------------------------------------------------ filler words, phonetic match, last dish
PANI_MENU = [{"id": 70, "product_name": "pani poori", "price": 70},
             {"id": 71, "product_name": "Chicken Biryani", "price": 220},
             {"id": 72, "product_name": "Paneer Pulav", "price": 180}]


class TestFillerAndPhonetic(unittest.TestCase):
    def test_conversational_filler_is_stripped(self):
        for said in ("ippo ennukuu panipuri video create panni tha", "ippo dhaan enaku panipuri video podu",
                     "bro pls panipuri video create pannu", "naa oru panipuri video venum thaa"):
            self.assertEqual(MB.parse_media_command(said)["dish"].lower(), "panipuri", said)
        self.assertEqual(MB.parse_media_command("ippo ennukuu pani puri video create panni tha")["dish"].lower(),
                         "pani puri")
        self.assertEqual(MB.parse_media_command("ippo ennukuu panipuri video create panni tha")["kind"], "video")

    def test_space_and_vowel_insensitive(self):
        for q in ("panipuri", "pani puri", "paani poori", "Pani Poori", "paanipuri", "panipori"):
            self.assertTrue(MB.same_dish(q, "pani poori"), q)
        self.assertFalse(MB.same_dish("Paneer Butter Masala", "Paneer Pulav"))    # still no swap
        self.assertFalse(MB.same_dish("dosa", "dose"))                            # short words: no 1-letter fuzz
        self.assertFalse(MB.same_dish("Mutton Biryani", "Chicken Biryani"))

    def test_menu_lookup_finds_the_saved_dish(self):
        b = MenuBridge(PANI_MENU)
        cmd = MB.parse_media_command("ippo ennukuu panipuri video create panni tha")
        self.assertEqual(b.find_dish(2, cmd["dish"])["product_name"], "pani poori")
        for q in ("pani puri", "paani poori", "panipuri"):
            self.assertEqual(b.find_dish(2, q)["product_name"], "pani poori", q)

    def test_poster_service_uses_the_same_rule(self):
        hd = MB._hd_module()
        self.assertTrue(hd.same_dish("panipuri", "pani poori"))
        self.assertTrue(hd.phonetic_same("paani poori", "Pani Puri"))
        self.assertFalse(hd.same_dish("Paneer Butter Masala", "Paneer Pulav"))


class TestLastDishSuggestion(GuidedBase):
    def setUp(self):
        super().setUp()
        self.mb.menu = PANI_MENU

    def test_video_without_dish_offers_last_dish_then_yes(self):
        self.sec.last_dish = "pani poori"
        a, f, m = self.say("video create pannu")
        self.assertIn("Neenga kadaisiya 'pani poori' pannirukkinga", a)
        self.assertIn("adhukku video create pannava, illa vera dish name sollunga?", a)
        self.assertIsNone(m)
        a, f, m = self.say("adhukke")
        self.assertEqual(f["fields"]["dish"], "pani poori")
        self.assertEqual(f["fields"]["media_type"], "video")

    def test_same_and_yes_and_english_and_tamil(self):
        for reply in ("yes", "same", "adhukke podu"):
            self.sec.media_flow.cancel()
            self.sec.last_dish = "pani poori"
            self.say("offer video podu")
            a, f, m = self.say(reply)
            self.assertEqual(f["fields"]["dish"], "pani poori", reply)
        self.sec.media_flow.cancel()
        self.assertIn("You just worked on 'pani poori'",
                      self.sec.media_flow.start("", "en", {"kind": "video"}, last_dish="pani poori")["text"])
        self.assertIn("நீங்கள் கடைசியாக 'pani poori' செய்திருக்கிறீர்கள்",
                      self.sec.media_flow.start("", "ta", {"kind": "video"}, last_dish="pani poori")["text"])

    def test_tanglish_confirmations_never_become_a_dish(self):
        for reply in ("adhukey", "adhukey pannu", "Adhukey", "adhuke", "adhukke", "athuke", "athukey", "same",
                      "same dish", "yes", "yes pannu", "pannu", "ok", "seri", "sari adhuke pannu", "ok pannu"):
            self.sec.media_flow.cancel()
            self.sec.last_dish = "pani poori"
            self.say("video create pannu")
            a, f, m = self.say(reply)
            self.assertEqual(f["fields"]["dish"], "pani poori", reply)
            self.assertNotIn("Adhukey", a)
            self.assertNotIn("menu la illa", a, reply)
        for not_yes in ("chicken biryani", "panipuri", "dosa"):
            self.assertFalse(MB.is_same_dish_reply(not_yes), not_yes)

    def test_another_dish_name_is_used(self):
        self.sec.last_dish = "pani poori"
        self.say("idhukku video podu")
        a, f, m = self.say("Chicken Biryani")
        self.assertEqual(f["fields"]["dish"], "Chicken Biryani")

    def test_no_last_dish_asks_normally(self):
        self.sec.last_dish = None
        a, f, m = self.say("video create pannu")
        self.assertNotIn("kadaisiya", a)
        self.assertEqual(f["step"], "dish")

    def test_made_media_is_remembered(self):
        self.sec.last_dish = None
        self.say("pani puri ku 20% offer poster podu")
        self.assertEqual(self.sec.last_dish, "pani poori")


class TestMenuRemembersDish(unittest.TestCase):
    def test_add_and_edit_set_last_dish(self):
        e = FieldEditor()
        e.pending = ME.Pending(action="add", data={"item": "Pani Poori", "price": 70, "category": "Starters"})

        class Cur:
            def __enter__(s): return s
            def __exit__(s, *a): return False
            def execute(s, *a): pass
            def fetchone(s): return (1,)

        class Conn:
            def __enter__(s): return s
            def __exit__(s, *a): return False
            def cursor(s): return Cur()
            def commit(s): pass
        e._conn = lambda: Conn()
        e._category_id = lambda cur, name: 1
        e._execute("tanglish")
        self.assertEqual(e.last_dish, "Pani Poori")


if __name__ == "__main__":
    unittest.main(verbosity=2)
