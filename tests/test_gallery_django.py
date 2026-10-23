"""The public works listing (/api/gallery), exercised through real HTTP.

The gallery is a Django-only endpoint: the legacy backend only exposed spaces
once you reached them from the map.  Every case here builds its content with
the same space endpoints a browser uses.
"""
import contextlib
import sqlite3
import unittest

from tests import test_accounts_django  # noqa: E402 - also puts tests/ on sys.path
import test_accounts  # noqa: E402


class GalleryHTTPTests(unittest.TestCase):
    FIXTURE = test_accounts_django.DjangoAccountHTTPTests

    def setUp(self):
        self.h = self.FIXTURE()
        self.h.setUp()

    def tearDown(self):
        self.h.tearDown()

    def galaxy(self, name="画廊星图", username="tester_1"):
        self.h.register(username)
        status, _, saved = self.h.save({**test_accounts.candidate(), "name": name})
        self.assertEqual(status, 200, saved)
        return saved["node"]["id"]

    def root(self, node_id):
        status, _, result = self.h.request("GET", "/api/spaces/root/" + node_id)
        self.assertEqual(status, 200, result)
        return result["space"]["id"]

    def child(self, parent, kind, title, visibility="public"):
        status, _, result = self.h.request(
            "POST", "/api/spaces/" + parent + "/children",
            {"kind": kind, "title": title, "visibility": visibility})
        self.assertEqual(status, 201, result)
        return result["space"]["id"]

    def write(self, sid, text):
        status, _, result = self.h.request("PUT", "/api/spaces/" + sid,
                                           {"revision": 1, "payload": {"text": text}})
        self.assertEqual(status, 200, result)

    def gallery(self, **params):
        query = "&".join(key + "=" + str(value) for key, value in params.items())
        status, _, body = self.h.request("GET", "/api/gallery" + ("?" + query if query else ""),
                                         cookie=False)
        return status, body

    def age(self, sid, created_at):
        """Spaces created in the same second need an explicit order."""
        with contextlib.closing(sqlite3.connect(self.h.database)) as db:
            db.execute("UPDATE spaces SET created_at = ? WHERE id = ?", (created_at, sid))
            db.commit()

    def test_a_public_writing_is_listed_with_its_preview(self):
        node = self.galaxy()
        root = self.root(node)
        sid = self.child(root, "writing", "夏夜的三角")
        self.write(sid, "织女、天津四与牛郎围成的三角在头顶。")
        status, body = self.gallery()
        self.assertEqual(status, 200, body)
        self.assertEqual(len(body["spaces"]), 1, body)
        hit = body["spaces"][0]
        self.assertEqual(hit["id"], sid)
        self.assertEqual(hit["title"], "夏夜的三角")
        self.assertEqual(hit["kind"], "writing")
        self.assertEqual(hit["kindLabel"], "文案")
        self.assertEqual(hit["owner"], "tester_1")
        self.assertTrue(hit["preview"].startswith("织女、天津四"))
        self.assertFalse(body["truncated"])
        self.assertIsNone(body["kind"])

    def test_only_public_works_on_a_public_chain_are_listed(self):
        node = self.galaxy()
        root = self.root(node)
        self.child(root, "writing", "公开文案")
        self.child(root, "writing", "秘密文案", visibility="private")
        hidden = self.child(root, "galaxy", "隐藏画廊", visibility="private")
        self.child(hidden, "writing", "隐藏画廊里的公开文案")
        status, body = self.gallery()
        self.assertEqual(status, 200, body)
        self.assertEqual([space["title"] for space in body["spaces"]], ["公开文案"])

    def test_a_container_is_not_a_work(self):
        node = self.galaxy()
        root = self.root(node)
        self.child(root, "study", "书房不是作品")
        self.child(root, "drawing", "画稿")
        status, body = self.gallery()
        self.assertEqual(status, 200, body)
        self.assertEqual([space["kind"] for space in body["spaces"]], ["drawing"])
        self.assertEqual(body["spaces"][0]["preview"], "")

    def test_the_kind_filter_is_validated_and_applied(self):
        node = self.galaxy()
        root = self.root(node)
        self.child(root, "writing", "文案一")
        self.child(root, "drawing", "画稿一")
        status, body = self.gallery(kind="drawing")
        self.assertEqual(status, 200, body)
        self.assertEqual([space["title"] for space in body["spaces"]], ["画稿一"])
        self.assertEqual(body["kind"], "drawing")
        status, body = self.gallery(kind="galaxy")
        self.assertEqual(status, 400, body)
        self.assertEqual(body["code"], "gallery")
        self.assertEqual(body["error"], "只支持文案、画稿、互动页面与笔记。")

    def test_the_limit_is_bounded_and_truncation_is_reported(self):
        node = self.galaxy()
        root = self.root(node)
        for index in range(3):
            self.child(root, "writing", "文案 %d" % index)
        for value in ("0", "21", "abc", "-1"):
            status, body = self.gallery(limit=value)
            self.assertEqual(status, 400, body)
            self.assertEqual(body["error"], "数量必须是 1 到 20 之间的整数。")
        status, body = self.gallery(limit=2)
        self.assertEqual(status, 200, body)
        self.assertEqual(len(body["spaces"]), 2)
        self.assertTrue(body["truncated"])
        status, body = self.gallery(limit=3)
        self.assertEqual(status, 200, body)
        self.assertEqual(len(body["spaces"]), 3)
        self.assertFalse(body["truncated"])

    def test_the_newest_work_comes_first(self):
        node = self.galaxy()
        root = self.root(node)
        old = self.child(root, "writing", "旧的")
        new = self.child(root, "writing", "新的")
        self.age(old, 1000)
        self.age(new, 2000)
        status, body = self.gallery()
        self.assertEqual(status, 200, body)
        self.assertEqual([space["title"] for space in body["spaces"]], ["新的", "旧的"])

    def test_only_get_is_allowed(self):
        status, _, body = self.h.request("POST", "/api/gallery", {}, cookie=False)
        self.assertEqual(status, 405, body)


if __name__ == "__main__":
    unittest.main()
