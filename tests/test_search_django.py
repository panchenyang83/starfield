"""Search over galaxies and public spaces, exercised through real HTTP.

Search is a Django-only endpoint (the legacy backend never had it), so this
module runs in the Django CI job only and reuses the account fixture for
registration, node saves and space creation.
"""
import unittest
from urllib.parse import quote

from tests import test_accounts_django  # noqa: E402 - also puts tests/ on sys.path
import test_accounts  # noqa: E402


class SearchHTTPTests(unittest.TestCase):
    # Held as a module attribute so this module does not re-run the account suite.
    FIXTURE = test_accounts_django.DjangoAccountHTTPTests

    def setUp(self):
        self.h = self.FIXTURE()
        self.h.setUp()

    def tearDown(self):
        self.h.tearDown()

    def galaxy(self, name, username="tester_1"):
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

    def search(self, query, cookie=False):
        status, _, body = self.h.request("GET", "/api/search?q=" + quote(query, safe=""),
                                         cookie=cookie)
        return status, body

    def test_anonymous_search_rejects_an_empty_or_overlong_query(self):
        for query in ("", "   "):
            status, body = self.search(query)
            self.assertEqual(status, 400, body)
            self.assertEqual(body["code"], "search")
            self.assertEqual(body["error"], "请输入要搜索的内容。")
        status, body = self.search("观" * 61)
        self.assertEqual(status, 400, body)
        self.assertEqual(body["error"], "搜索内容最多 60 个字符。")

    def test_a_public_galaxy_is_found_without_a_session(self):
        self.galaxy("夜间观星台")
        status, body = self.search("观星")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["query"], "观星")
        names = [node["name"] for node in body["nodes"]]
        self.assertIn("夜间观星台", names)
        hit = body["nodes"][names.index("夜间观星台")]
        self.assertEqual(hit["owner"], "tester_1")
        self.assertEqual(hit["cluster"], "math")
        self.assertIn("tags", hit)
        self.assertFalse(body["truncated"])
        self.assertEqual(body["spaces"], [])

    def test_only_public_spaces_on_a_public_chain_are_returned(self):
        node_id = self.galaxy("可见性星图")
        root = self.root(node_id)
        self.child(root, "writing", "公开观星文案")
        self.child(root, "writing", "秘密观星文案", visibility="private")
        hidden = self.child(root, "galaxy", "隐藏画廊", visibility="private")
        self.child(hidden, "writing", "隐藏画廊里的公开文案")
        status, body = self.search("观星文案")
        self.assertEqual(status, 200, body)
        titles = [space["title"] for space in body["spaces"]]
        self.assertEqual(titles, ["公开观星文案"])
        self.assertEqual(body["spaces"][0]["kindLabel"], "文案")
        self.assertEqual(body["spaces"][0]["match"], "title")
        status, body = self.search("隐藏画廊里的公开文案")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["spaces"], [])

    def test_writing_body_text_is_searchable_and_labelled(self):
        node_id = self.galaxy("文案星图")
        root = self.root(node_id)
        sid = self.child(root, "writing", "今晚的记录")
        status, _, result = self.h.request(
            "PUT", "/api/spaces/" + sid,
            {"revision": 1, "payload": {"text": "猎户座在东南方升起"}})
        self.assertEqual(status, 200, result)
        status, body = self.search("猎户座")
        self.assertEqual(status, 200, body)
        self.assertEqual(len(body["spaces"]), 1, body)
        self.assertEqual(body["spaces"][0]["match"], "text")
        self.assertEqual(body["nodes"], [])

    def test_like_wildcards_are_escaped(self):
        self.galaxy("百分号百分百星系")
        self.h.register("tester_2")
        self.h.save({"name": "百分号100%星系", "bio": "x", "tags": [], "cluster": "math",
                     "children": []})
        status, body = self.search("%")
        self.assertEqual(status, 200, body)
        names = [node["name"] for node in body["nodes"]]
        self.assertEqual(names, ["百分号100%星系"])
        status, body = self.search("100%")
        self.assertEqual(status, 200, body)
        self.assertEqual([node["name"] for node in body["nodes"]], ["百分号100%星系"])
        status, body = self.search("百")
        self.assertEqual(status, 200, body)
        self.assertEqual(len(body["nodes"]), 2)

    def test_only_get_is_allowed(self):
        status, _, body = self.h.request("POST", "/api/search", {"q": "观星"}, cookie=False)
        self.assertEqual(status, 405, body)


if __name__ == "__main__":
    unittest.main()
