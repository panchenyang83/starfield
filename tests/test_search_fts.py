"""The trigram index behind /api/search.

The endpoint contract lives in test_search_django.py and is unchanged.  What
this module covers is the index itself: that migration 0005 builds it, that the
triggers keep it in step with every write, and that a query of three characters
or more actually goes through MATCH while a shorter one still takes the LIKE
scan (a trigram cannot match one or two characters).

The tests skip themselves on a SQLite build without FTS5/trigram, because the
migration is a no-op there and search stays correct, just slower.
"""
import unittest
from unittest import mock
from urllib.parse import quote

from tests import test_accounts_django  # noqa: E402 - also puts tests/ on sys.path
import test_accounts  # noqa: E402

TRIGGERS = {
    "node_search_ai", "node_search_au", "node_search_ad",
    "space_search_ai", "space_search_au", "space_search_ad",
}


class IndexedSearchTests(unittest.TestCase):
    FIXTURE = test_accounts_django.DjangoAccountHTTPTests

    def setUp(self):
        self.h = self.FIXTURE()
        self.h.setUp()

    def tearDown(self):
        self.h.tearDown()

    # -- helpers -----------------------------------------------------------
    def galaxy(self, name, username="tester_1", revision=None):
        if revision is None:
            self.h.register(username)
        status, _, saved = self.h.save({**test_accounts.candidate(), "name": name},
                                       revision=revision)
        self.assertEqual(status, 200, saved)
        return saved["node"]

    def root(self, node_id):
        status, _, result = self.h.request("GET", "/api/spaces/root/" + node_id)
        self.assertEqual(status, 200, result)
        return result["space"]["id"]

    def child(self, parent, kind, title):
        status, _, result = self.h.request(
            "POST", "/api/spaces/" + parent + "/children",
            {"kind": kind, "title": title, "visibility": "public"})
        self.assertEqual(status, 201, result)
        return result["space"]["id"]

    def remove(self, sid):
        status, _, preview = self.h.request(
            "GET", "/api/spaces/" + sid + "/delete-preview")
        self.assertEqual(status, 200, preview)
        status, _, body = self.h.request("DELETE", "/api/spaces/" + sid,
                                        {"deleteToken": preview["token"]})
        self.assertEqual(status, 200, body)

    def search(self, query):
        status, _, body = self.h.request(
            "GET", "/api/search?q=" + quote(query, safe=""), cookie=False)
        self.assertEqual(status, 200, body)
        return body

    def tables(self):
        from django.db import connection
        with connection.cursor() as cursor:
            cursor.execute("SELECT name, type FROM sqlite_master "
                           "WHERE name LIKE 'node_search%' OR name LIKE 'space_search%'")
            return {name for name, kind in cursor.fetchall()
                    if kind in ("table", "trigger")}

    def require_index(self):
        if not {"node_search", "space_search"} <= self.tables():
            self.skipTest("this SQLite build has no FTS5 trigram; migration 0005 skipped")

    # -- the index exists and moves with the data --------------------------
    def test_the_migration_creates_both_indexes_and_their_triggers(self):
        self.require_index()
        self.assertEqual(self.tables() & TRIGGERS, TRIGGERS)

    def test_saving_a_galaxy_writes_its_summary_into_the_index(self):
        self.require_index()
        node = self.galaxy("索引观星台")
        from django.db import connection
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT body FROM node_search JOIN nodes "
                "ON nodes.rowid = node_search.rowid WHERE nodes.node_id = %s",
                [node["id"]])
            body = cursor.fetchone()[0]
        self.assertIn("索引观星台", body)

    def test_renaming_a_galaxy_replaces_its_index_entry(self):
        self.require_index()
        node = self.galaxy("旧名字观星台")
        self.assertEqual(len(self.search("旧名字观星台")["nodes"]), 1)
        self.galaxy("新名字望星台", revision=node["revision"])
        self.assertEqual(self.search("旧名字观星台")["nodes"], [])
        self.assertEqual([n["name"] for n in self.search("新名字望星台")["nodes"]],
                         ["新名字望星台"])

    # -- queries of three characters or more take MATCH --------------------
    def test_a_long_query_is_answered_by_the_index(self):
        self.require_index()
        self.galaxy("索引长查询台")
        from api import search as search_module
        with mock.patch.object(search_module, "phrase",
                               side_effect=search_module.phrase) as spy:
            body = self.search("索引长查询")
        self.assertTrue(spy.called, "a 5 character query must use the FTS path")
        self.assertEqual([n["name"] for n in body["nodes"]], ["索引长查询台"])

    def test_a_short_query_falls_back_to_the_like_scan(self):
        self.require_index()
        self.galaxy("索引观星台")
        from api import search as search_module
        with mock.patch.object(search_module, "phrase",
                               side_effect=search_module.phrase) as spy:
            body = self.search("观星")
        self.assertFalse(spy.called, "a trigram cannot match two characters")
        self.assertEqual([n["name"] for n in body["nodes"]], ["索引观星台"])

    # -- spaces: title, body and delete all keep the index honest ----------
    def test_renaming_a_space_moves_the_index(self):
        self.require_index()
        node = self.galaxy("索引文案星图")
        sid = self.child(self.root(node["id"]), "writing", "旧标记文案")
        self.assertEqual([s["title"] for s in self.search("旧标记文案")["spaces"]],
                         ["旧标记文案"])
        status, _, result = self.h.request("PUT", "/api/spaces/" + sid,
                                           {"revision": 1, "title": "新标记文案"})
        self.assertEqual(status, 200, result)
        self.assertEqual(self.search("旧标记文案")["spaces"], [])
        self.assertEqual([s["title"] for s in self.search("新标记文案")["spaces"]],
                         ["新标记文案"])

    def test_editing_a_body_moves_the_index(self):
        self.require_index()
        node = self.galaxy("索引正文星图")
        sid = self.child(self.root(node["id"]), "writing", "今晚的记录")
        status, _, result = self.h.request("PUT", "/api/spaces/" + sid,
                                           {"revision": 1,
                                            "payload": {"text": "仙女座在西北方"}})
        self.assertEqual(status, 200, result)
        self.assertEqual(len(self.search("仙女座在西北方")["spaces"]), 1)
        status, _, result = self.h.request("PUT", "/api/spaces/" + sid,
                                           {"revision": 2,
                                            "payload": {"text": "天鹅座在东北方"}})
        self.assertEqual(status, 200, result)
        self.assertEqual(self.search("仙女座在西北方")["spaces"], [])
        self.assertEqual([s["match"] for s in self.search("天鹅座在东北方")["spaces"]],
                         ["text"])

    def test_deleting_a_space_removes_it_from_the_index(self):
        self.require_index()
        node = self.galaxy("索引删除星图")
        sid = self.child(self.root(node["id"]), "writing", "即将删除的文案")
        self.assertEqual(len(self.search("即将删除的文案")["spaces"]), 1)
        self.remove(sid)
        self.assertEqual(self.search("即将删除的文案")["spaces"], [])

    def test_deleting_the_root_removes_its_galaxy_from_the_index(self):
        self.require_index()
        node = self.galaxy("索引根删除星系")
        root = self.root(node["id"])
        self.assertEqual(len(self.search("索引根删除星系")["nodes"]), 1)
        status, _, preview = self.h.request(
            "GET", "/api/spaces/" + root + "/delete-preview")
        self.assertEqual(status, 200, preview)
        status, _, body = self.h.request(
            "DELETE", "/api/spaces/" + root, {"deleteToken": preview["token"]})
        self.assertEqual(status, 200, body)
        self.assertEqual(self.search("索引根删除星系")["nodes"], [])


if __name__ == "__main__":
    unittest.main()
