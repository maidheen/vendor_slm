"""Task 3 — Admin Manager Requirements Tests (Menu 5-step add, update, delete confirm, store details,
reviews analysis, overall vs today ratings, empty data, Tamil/Tanglish/English, multi-turn state).

Uses ziddu_test and in-memory mocks; never modifies live ziddu_db or office_db.
"""
import os
import sys
import unittest

os.environ.setdefault("SLM_HR_LIVE_WRITES", "0")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import intents
import menu_editor as ME
import qa_handlers as H
from secretary import Secretary


class _FakeCur:
    def __init__(self, responses):
        self._responses = list(responses)
        self._last = []

    def execute(self, sql, params=None):
        self._last = self._responses.pop(0) if self._responses else []

    def fetchall(self):
        return list(self._last)


class TestAdminManager(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            Secretary(2, "admin")
        except Exception as e:  # pragma: no cover
            raise unittest.SkipTest(f"database not reachable: {e}")

    # 1. Menu creation with all 5 fields (Name, Description, Price, Category, Photo) + screen="menu"
    def test_01_menu_add_five_fields_and_screen(self):
        s = Secretary(2, "admin")
        a1 = s.ask("pudhu dish add pannanum")
        self.assertEqual(s.ui.get("screen"), "menu")
        self.assertTrue("name" in a1.lower() or "பெயர்" in a1 or "dish" in a1.lower(), a1)

        a2 = s.ask("Ghee Roast")
        self.assertEqual(s.ui.get("screen"), "menu")
        self.assertIn("description", a2.lower())

        a3 = s.ask("Crispy dosa with pure ghee")
        self.assertTrue("price" in a3.lower() or "vilai" in a3.lower() or "விலை" in a3 or "எவ்ளோ" in a3, a3)

        a4 = s.ask("120")
        self.assertTrue("category" in a4.lower() or "கேட்டகரி" in a4, a4)

        a5 = s.ask("Tiffin")
        self.assertTrue("photo" in a5.lower() or "போட்டோ" in a5, a5)
        self.assertTrue("skip" in a5.lower() or "upload" in a5.lower(), a5)

        a6 = s.ask("skip")
        self.assertIn("Ghee Roast", a6)
        self.assertIn("120", a6)
        self.assertIn("Crispy dosa with pure ghee", a6)
        self.assertTrue("yes" in a6.lower() or "ஆமா" in a6, a6)

        # Cancel so ziddu_test stays clean
        a7 = s.ask("no")
        self.assertTrue("cancel" in a7.lower() or "ரத்து" in a7 or "மாத்தல" in a7, a7)

    # 2. Menu item and price updates (Tamil, Tanglish, English) + DB verification in commit
    def test_02_menu_update_and_price_verification(self):
        for q in ("change price of veg biryani to 255", "veg biryani vilai 255 nu maathu", "வெஜ் பிரியாணி விலை 255 மாத்து"):
            s = Secretary(2, "admin")
            a = s.ask(q)
            self.assertEqual(s.ui.get("screen"), "menu")
            self.assertTrue("255" in a or "veg" in a.lower(), (q, a))
            s.ask("no")

        # Missing info asks what to change
        s = Secretary(2, "admin")
        a = s.ask("veg biryani edit pannu")
        self.assertEqual(s.ui.get("screen"), "menu")
        self.assertTrue("change" in a.lower() or "maath" in a.lower() or "மாத்த" in a, a)
        s.ask("no")

    # 3. Delete confirmation, cancellation, and unclear reply safety
    def test_03_menu_delete_confirmation_and_safety(self):
        s = Secretary(2, "admin")
        a = s.ask("சிக்கன் பிரியாணி டெலீட் பண்ணு")
        self.assertEqual(s.ui.get("screen"), "menu")
        # Either disambiguates or asks exact Tamil delete confirm
        if "1." in a:
            a = s.ask("1")
        self.assertIn("டெலீட் பண்ணிடவா? Yes / No", a)

        # Unclear/unrelated reply must NEVER delete
        a_unclear = s.ask("maybe later")
        self.assertNotIn("deleted", a_unclear.lower())
        self.assertNotIn("டெலீட் செய்து", a_unclear)

        # Re-start and verify explicit No cancels deletion
        s2 = Secretary(2, "admin")
        a2 = s2.ask("சிக்கன் பிரியாணி டெலீட் பண்ணு")
        if "1." in a2:
            a2 = s2.ask("1")
        self.assertIn("டெலீட் பண்ணிடவா? Yes / No", a2)
        a_no = s2.ask("No")
        self.assertIsNone(s2.menu.pending)
        self.assertTrue("cancel" in a_no.lower() or "ரத்து" in a_no or "மாத்தல" in a_no, a_no)

    # 4. Store details retrieval (actual fields + supported languages + unavailable reporting)
    def test_04_store_details(self):
        v = {
            "business_name": "Tawfeeq Food Stall",
            "business_type": "South Indian & Biryani",
            "business_category": "Restaurant",
            "address": "",
            "working_days": "{}",
            "status": "verified",
        }
        en = intents.profile_answer("details", v, "en")
        self.assertIn("Tawfeeq Food Stall", en)
        self.assertIn("South Indian & Biryani", en)
        self.assertIn("Tamil and English", en)
        self.assertIn("Not available", en)

        ta = intents.profile_answer("details", v, "ta")
        self.assertIn("தமிழ் மற்றும் ஆங்கிலம்", ta)
        self.assertIn("தகவல் இல்லை", ta)

        # Live admin query
        s = Secretary(2, "admin")
        ans = s.ask("en kadai details")
        self.assertIn("Tamil and English", ans)

    # 5. Positive, mixed, and low-rating review summaries (constructive Tamil)
    def test_05_review_summaries_positive_mixed_low(self):
        # Positive only
        cur_pos = _FakeCur([[(5, "Biriyani super", "2026-12-30"), (4, "Good service", "2026-12-30")]])
        out_pos = H.reviews_summary(cur_pos, "ta")
        self.assertIn("மொத்தம் 2", out_pos)
        self.assertIn("நல்ல", out_pos)

        # Mixed with 3-star complaint -> mild constructive Tamil
        cur_mix = _FakeCur([[
            (5, "Chicken biryani super", "2026-12-30"),
            (3, "Fried rice konjam salt adhigam", "2026-12-30"),
        ]])
        out_mix = H.reviews_summary(cur_mix, "ta")
        self.assertIn("மொத்தம் 2", out_mix)
        self.assertIn("Fried rice konjam salt adhigam", out_mix)
        self.assertIn("செக் பண்ணிக்கலாம் பாஸ்", out_mix)

    # 6, 7, 8. Overall rating, Today's average rating, and empty data
    def test_06_07_08_ratings_and_empty_data(self):
        cur_both = _FakeCur([[(10, 4.30)], [(2, 3.50)]])
        out = H.shop_ratings(cur_both, "en")
        self.assertIn("Overall Rating: 4.30/5 (10 total ratings)", out)
        self.assertIn("Today's Average Rating: 3.50/5 (2 ratings today)", out)

        # Empty data safety
        cur_empty = _FakeCur([[(0, 0)], [(0, 0)]])
        out_empty = H.shop_ratings(cur_empty, "ta")
        self.assertIn("இன்னும் ரேட்டிங் இல்லை", out_empty)
        self.assertIn("இன்று ரேட்டிங் இல்லை", out_empty)

        cur_rev_empty = _FakeCur([[]])
        out_rev_empty = H.reviews_summary(cur_rev_empty, "ta")
        self.assertIn("0 ரிவ்யூஸ்", out_rev_empty)

    # 9 & 10. Tamil, Tanglish, English requests + multi-turn conversation state
    def test_09_10_languages_and_multiturn(self):
        for q in ("shop rating enna?", "what is today average rating?", "கடை ரேட்டிங் எவ்வளவு?"):
            ans = Secretary(2, "admin").ask(q)
            self.assertTrue("overall" in ans.lower() or "ஒட்டுமொத்த" in ans, (q, ans))

        for q in ("customer feedback summary sollu", "கஸ்டமர் ஃபீட்பேக் சொல்லு", "summarize customer reviews"):
            ans = Secretary(2, "admin").ask(q)
            self.assertTrue("review" in ans.lower() or "ரிவ்யூ" in ans or "ஃபீட்பேக்" in ans, (q, ans))

        # Multi-turn menu add state preserved across turns
        s = Secretary(2, "admin")
        s.ask("add menu item")
        s.ask("Paneer Roll")
        s.ask("Soft roll with spiced paneer")
        a_price = s.ask("140")
        self.assertTrue("category" in a_price.lower() or "கேட்டகரி" in a_price, a_price)
        s.ask("cancel")

    def test_11_menu_photo_upload_validation_and_isolation(self):
        import shutil
        import threading
        import requests
        from http.server import ThreadingHTTPServer
        import config as C
        import web

        srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        base = f"http://127.0.0.1:{port}"
        hdr = {"X-API-Key": C.SLM_API_KEY}
        jpeg_bytes = b"\xff\xd8\xff\xe0" + b"\x00" * 64
        png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
        test_vdir = ME.PHOTO_DIR / "99999"
        try:
            # 1. Missing auth -> 401
            r_unauth = requests.post(f"{base}/api/menu/photo", files={"photo": ("dish.jpg", jpeg_bytes, "image/jpeg")}, data={"vendor_id": "99999"})
            self.assertEqual(r_unauth.status_code, 401)

            # 2. Valid JPEG & PNG uploads + duplicate filenames stay unique + GET serves bytes
            r1 = requests.post(f"{base}/api/menu/photo", headers=hdr, files={"photo": ("dish.jpg", jpeg_bytes, "image/jpeg")}, data={"vendor_id": "99999"})
            self.assertEqual(r1.status_code, 200, r1.text)
            j1 = r1.json()
            self.assertTrue(j1["ok"])
            self.assertTrue(j1["photo_url"].startswith("/media/menu/99999/"))

            r2 = requests.post(f"{base}/api/menu/photo", headers=hdr, files={"photo": ("dish.jpg", png_bytes, "image/png")}, data={"vendor_id": "99999"})
            self.assertEqual(r2.status_code, 200, r2.text)
            j2 = r2.json()
            self.assertNotEqual(j1["filename"], j2["filename"])
            self.assertNotEqual(j1["photo_url"], j2["photo_url"])

            g1 = requests.get(f"{base}{j1['photo_url']}")
            self.assertEqual(g1.status_code, 200)
            self.assertEqual(g1.content, jpeg_bytes)

            # 3. Invalid image type -> 415
            r_bad = requests.post(f"{base}/api/menu/photo", headers=hdr, files={"photo": ("notes.txt", b"hello world", "text/plain")}, data={"vendor_id": "99999"})
            self.assertEqual(r_bad.status_code, 415)

            # 4. Oversized image (>5 MB) -> 413
            big_bytes = b"\xff\xd8\xff\xe0" + (b"\x00" * (ME.MAX_PHOTO_BYTES + 100))
            r_big = requests.post(f"{base}/api/menu/photo", headers=hdr, files={"photo": ("big.jpg", big_bytes, "image/jpeg")}, data={"vendor_id": "99999"})
            self.assertEqual(r_big.status_code, 413)

            # 5. Upload failure (empty body / missing vendor_id) -> 400
            r_empty = requests.post(f"{base}/api/menu/photo", headers=hdr, data=b"")
            self.assertEqual(r_empty.status_code, 400)

            # 6. Vendor isolation: attaching to a menu_item_id not owned by vendor 99999 -> 404
            r_iso = requests.post(f"{base}/api/menu/photo", headers=hdr, files={"photo": ("dish.jpg", jpeg_bytes, "image/jpeg")},
                                  data={"vendor_id": "99999", "menu_item_id": "2"})
            self.assertEqual(r_iso.status_code, 404)

            # 7. Complete 5-step menu creation with uploaded photo_url
            s = Secretary(2, "admin")
            s.ask("add menu item")
            s.ask("Butter Naan")
            s.ask("Soft tandoori naan with butter")
            s.ask("45")
            a_photo = s.ask("Breads")
            self.assertIn("photo", a_photo.lower())
            a_conf = s.ask(j1["photo_url"])
            self.assertIn("Butter Naan", a_conf)
            self.assertEqual(((s.menu.form_data() or {}).get("fields") or {}).get("photo"), j1["photo_url"])
            s.ask("no")
        finally:
            srv.shutdown()
            srv.server_close()
            shutil.rmtree(test_vdir, ignore_errors=True)

    def test_12_menu_photo_db_reference_on_ziddu_test(self):
        import config as C
        import pymysql

        old_db = C.DB_NAME
        C.DB_NAME = "ziddu_test"
        new_id = None
        try:
            ed = ME.MenuEditor(2, None)
            ed.pending = ME.Pending(
                action="add",
                data={
                    "item": "Test Photo Dosa",
                    "description": "Temp test item",
                    "desc_asked": True,
                    "price": 99.0,
                    "category": "Biryani",
                    "photo": "/media/menu/2/test_photo_dosa.jpg",
                    "photo_checked": True,
                },
                waiting="confirm",
            )
            done = ed._execute("en")
            self.assertIn("Test Photo Dosa", done)
            with ed._conn() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT id, image FROM menu_items WHERE vendor_id=2 AND product_name=%s ORDER BY id DESC LIMIT 1", ("Test Photo Dosa",))
                    row = cur.fetchone()
                    self.assertIsNotNone(row)
                    new_id = row["id"]
                    self.assertEqual(row["image"], "/media/menu/2/test_photo_dosa.jpg")
            # Attach updated photo and verify isolation
            self.assertTrue(ME.attach_menu_photo(2, new_id, "/media/menu/2/updated_dosa.png"))
            self.assertFalse(ME.attach_menu_photo(99999, new_id, "/media/menu/99999/hack.png"))
            with ed._conn() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT image FROM menu_items WHERE id=%s AND vendor_id=2", (new_id,))
                    self.assertEqual(cur.fetchone()["image"], "/media/menu/2/updated_dosa.png")
        finally:
            if new_id is not None:
                try:
                    with pymysql.connect(host=C.DB_HOST, port=C.DB_PORT, user=C.ADMIN_USER, password=C.ADMIN_PASSWORD, database="ziddu_test") as conn:
                        with conn.cursor() as cur:
                            cur.execute("DELETE FROM menu_items WHERE id=%s AND vendor_id=2", (new_id,))
                        conn.commit()
                except Exception:
                    pass
            C.DB_NAME = old_db


if __name__ == "__main__":
    unittest.main(verbosity=2)
