"""Explicit reference edges between spaces, over real HTTP."""
import contextlib
import sqlite3
import unittest

from tests import test_accounts_django  # noqa: E402 - also puts tests/ on sys.path
import test_accounts  # noqa: E402


class EdgeHTTPTests(unittest.TestCase):
    FIXTURE = test_accounts_django.DjangoAccountHTTPTests

    def setUp(self):
        self.h = self.FIXTURE()
        self.h.setUp()

    def tearDown(self):
        self.h.tearDown()

    def node(self):
        """One account and one root space per test; reused by every helper."""
        if getattr(self, "_node", None) is None:
            self.h.register("tester_1")
            status, _, saved = self.h.save({**test_accounts.candidate(), "name": "引用星图"})
            self.assertEqual(status, 200, saved)
            self._node = saved["node"]["id"]
        return self._node

    def root(self, node_id=None):
        if node_id is not None:
            status, _, result = self.h.request("GET", "/api/spaces/root/" + node_id)
            self.assertEqual(status, 200, result)
            return result["space"]["id"]
        if getattr(self, "_root", None) is None:
            status, _, result = self.h.request("GET", "/api/spaces/root/" + self.node())
            self.assertEqual(status, 200, result)
            self._root = result["space"]["id"]
        return self._root

    def child(self, parent, kind, title, visibility="public", session=None):
        status, _, result = (session or self.h).request(
            "POST", "/api/spaces/" + parent + "/children",
            {"kind": kind, "title": title, "visibility": visibility})
        self.assertEqual(status, 201, result)
        return result["space"]["id"]

    def own_space(self, **kwargs):
        return self.child(self.root(), "writing", **kwargs)

    def link(self, source, target, label=None, session=None):
        body = {"to": target}
        if label is not None:
            body["label"] = label
        return (session or self.h).request("POST", "/api/spaces/" + source + "/edges", body)

    def listing(self, source, session=None, cookie=True):
        return (session or self.h).request("GET", "/api/spaces/" + source + "/edges", cookie=cookie)

    def test_an_edge_is_visible_from_both_ends(self):
        mine = self.own_space(title="引用者")
        other = self.own_space(title="被引用")
        status, _, body = self.link(mine, other, "同一片星空")
        self.assertEqual(status, 201, body)
        self.assertEqual(body["edge"]["space"]["title"], "被引用")
        self.assertEqual(body["edge"]["label"], "同一片星空")
        status, _, body = self.listing(mine)
        self.assertEqual(status, 200, body)
        self.assertTrue(body["own"])
        self.assertEqual([item["space"]["id"] for item in body["outgoing"]], [other])
        self.assertEqual(body["incoming"], [])
        status, _, body = self.listing(other)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["outgoing"], [])
        self.assertEqual([item["space"]["id"] for item in body["incoming"]], [mine])

    def test_the_same_pair_cannot_be_cited_twice(self):
        mine = self.own_space(title="引用者")
        other = self.own_space(title="被引用")
        self.assertEqual(self.link(mine, other)[0], 201)
        status, _, body = self.link(mine, other)
        self.assertEqual(status, 409, body)
        self.assertEqual(body["code"], "edge")
        self.assertEqual(body["error"], "这个引用已经存在。")

    def test_a_space_cannot_cite_itself(self):
        mine = self.own_space(title="自恋")
        status, _, body = self.link(mine, mine)
        self.assertEqual(status, 400, body)
        self.assertEqual(body["error"], "不能引用空间本身。")

    def test_only_the_owner_states_and_withdraws_references(self):
        mine = self.own_space(title="引用者")
        other = self.own_space(title="被引用")
        edge_id = self.link(mine, other)[2]["edge"]["id"]
        # A second account shares the fixture (and therefore the database) but
        # can only reach the space because it is public.
        self.h.register("tester_2", "correct horse battery")
        status, _, body = self.link(mine, other)
        self.assertEqual(status, 403, body)
        self.assertEqual(body["error"], "只有空间主人可以添加引用。")
        status, _, body = self.h.request("DELETE", "/api/spaces/" + mine + "/edges/" + edge_id, {})
        self.assertEqual(status, 403, body)
        self.assertEqual(body["error"], "只有空间主人可以移除引用。")

    def test_a_private_target_cannot_be_cited_by_someone_else(self):
        self.own_space(title="引用者")
        hidden = self.child(self.root(), "writing", "秘密", visibility="private")
        self.h.register("tester_2", "correct horse battery")
        status, _, saved = self.h.save({**test_accounts.candidate(), "name": "第二星图"})
        self.assertEqual(status, 200, saved)
        second = self.child(self.root(saved["node"]["id"]), "writing", "第二个人的引用者")
        status, _, body = self.link(second, hidden)
        self.assertEqual(status, 404, body)
        self.assertEqual(body["code"], "not_found")

    def test_unknown_and_malformed_targets_are_rejected(self):
        mine = self.own_space(title="引用者")
        status, _, body = self.link(mine, "not-a-space")
        self.assertEqual(status, 400, body)
        self.assertEqual(body["error"], "请选择要引用的空间。")
        status, _, body = self.link(mine, "s-" + "0" * 32)
        self.assertEqual(status, 404, body)

    def test_a_label_is_bounded_and_optional(self):
        mine = self.own_space(title="引用者")
        other = self.own_space(title="被引用")
        status, _, body = self.link(mine, other, "长" * 41)
        self.assertEqual(status, 400, body)
        self.assertEqual(body["error"], "引用说明最多 40 个字符。")
        status, _, body = self.link(mine, other)
        self.assertEqual(status, 201, body)
        self.assertEqual(body["edge"]["label"], "")

    def test_public_edges_can_be_read_anonymously_but_private_ones_cannot(self):
        mine = self.own_space(title="引用者")
        other = self.own_space(title="被引用")
        self.assertEqual(self.link(mine, other)[0], 201)
        status, _, body = self.listing(mine, cookie=False)
        self.assertEqual(status, 200, body)
        self.assertEqual(len(body["outgoing"]), 1)
        secret = self.child(self.root(), "writing", "私密引用者", visibility="private")
        status, _, body = self.listing(secret, cookie=False)
        self.assertEqual(status, 404, body)
        status, _, body = self.listing(secret)
        self.assertEqual(status, 200, body)

    def test_removing_an_edge_empties_the_listing(self):
        mine = self.own_space(title="引用者")
        other = self.own_space(title="被引用")
        edge_id = self.link(mine, other)[2]["edge"]["id"]
        status, _, body = self.h.request("DELETE", "/api/spaces/" + mine + "/edges/" + edge_id, {})
        self.assertEqual(status, 200, body)
        self.assertEqual(self.listing(mine)[2]["outgoing"], [])
        status, _, body = self.h.request("DELETE", "/api/spaces/" + mine + "/edges/" + edge_id, {})
        self.assertEqual(status, 404, body)

    def test_deleting_a_space_removes_its_edges(self):
        mine = self.own_space(title="引用者")
        other = self.own_space(title="被引用")
        self.assertEqual(self.link(mine, other)[0], 201)
        with contextlib.closing(sqlite3.connect(self.h.database)) as db:
            rows = db.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
            self.assertEqual(rows, 1)
            self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone()[0], 0)
        status, _, body = self.h.request("DELETE", "/api/spaces/" + other,
                                         {"deleteToken": self.token_for(other)})
        self.assertEqual(status, 200, body)
        with contextlib.closing(sqlite3.connect(self.h.database)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM edges").fetchone()[0], 0)

    def token_for(self, sid):
        status, _, preview = self.h.request("GET", "/api/spaces/" + sid + "/delete-preview")
        self.assertEqual(status, 200, preview)
        return preview["token"]


if __name__ == "__main__":
    unittest.main()
