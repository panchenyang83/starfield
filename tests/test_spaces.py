import json
import pathlib
import tempfile
import unittest

from backend.storage import Store
from backend.security import APIError


class SpaceTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue((pathlib.Path(__file__).parents[1] / 'backend/spaces.py').exists(), 'space storage not implemented')
        from backend.spaces import Spaces
        self.temp = tempfile.TemporaryDirectory(dir=pathlib.Path(__file__).parent)
        self.store = Store(pathlib.Path(self.temp.name)/'test.sqlite3')
        with self.store.connection(write=True) as db:
            for uid in ('alice','bob'):
                db.execute('INSERT INTO users VALUES (?,?,?,?,?)',(uid,uid,uid,'unused',0))
            node={'id':'user-alice','name':'Alice星系','children':[{'id':'old-1','title':'旧笔记','template':'journal','html':'<h1>old</h1>'}]}
            db.execute('INSERT INTO nodes VALUES (?,?,?,?,?,?)',('alice','user-alice',1,json.dumps(node),json.dumps(node),0))
        self.spaces=Spaces(self.store)

    def tearDown(self):
        if hasattr(self,'temp'): self.temp.cleanup()

    def test_migration_idempotent_and_legacy_html_retained(self):
        a=self.spaces.root('user-alice','alice')
        b=self.spaces.root('user-alice','alice')
        self.assertEqual(a['id'],b['id'])
        self.assertEqual(len(a['children']),1)
        child=self.spaces.get(a['children'][0]['id'],None)
        self.assertIn('old',child['payload']['html'])

    def test_private_ancestor_protects_public_child(self):
        root=self.spaces.root('user-alice','alice')
        private=self.spaces.create('alice',root['id'],{'kind':'galaxy','title':'private'})
        child=self.spaces.create('alice',private['id'],{'kind':'writing','title':'public child','visibility':'public'})
        with self.assertRaises(APIError): self.spaces.get(child['id'],None)
        self.assertEqual(self.spaces.get(child['id'],'alice')['title'],'public child')
        self.assertNotIn(private['id'],[x['id'] for x in self.spaces.get(root['id'],None)['children']])

    def test_owner_and_version_enforced(self):
        root=self.spaces.root('user-alice','alice')
        child=self.spaces.create('alice',root['id'],{'kind':'writing','title':'draft'})
        with self.assertRaises(APIError): self.spaces.update('bob',child['id'],{'revision':1,'title':'hacked'})
        saved=self.spaces.update('alice',child['id'],{'revision':1,'payload':{'text':'draft saved'}})
        self.assertEqual(saved['revision'],2)
        with self.assertRaises(APIError): self.spaces.update('alice',child['id'],{'revision':1,'title':'stale'})

    def test_nesting_does_not_depend_on_json_recursion_limit(self):
        root=self.spaces.root('user-alice','alice')
        parent=root['id']
        for i in range(45):
            parent=self.spaces.create('alice',parent,{'kind':'galaxy','title':str(i)})['id']
        self.assertEqual(len(self.spaces.get(parent,'alice')['ancestors']),45)


if __name__=='__main__': unittest.main()
