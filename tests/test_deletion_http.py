import contextlib
import sqlite3
import unittest
import test_accounts


class DeletionHTTPTests(unittest.TestCase):
    FIXTURE=test_accounts.AccountHTTPTests

    def test_last_legacy_leaf_can_be_deleted_then_main_node_edited(self):
        h=self.FIXTURE();h.setUp()
        try:
            h.register();_,_,saved=h.save()
            _,_,root=h.request('GET','/api/spaces/root/'+saved['node']['id'])
            leaf=root['space']['children'][0]['id'];path='/api/spaces/'+leaf
            _,_,preview=h.request('GET',path+'/delete-preview')
            status,_,result=h.request('DELETE',path,{'deleteToken':preview['token']})
            self.assertEqual(status,200,result);node=result['node'];self.assertEqual(node['children'],[])
            node['name']='删完子节点后改名'
            status,_,saved=h.save(node,node['revision'])
            self.assertEqual(status,200,saved);self.assertEqual(saved['node']['children'],[])
            _,_,root=h.request('GET','/api/spaces/root/'+node['id'])
            self.assertEqual(root['space']['children'],[])
        finally:h.tearDown()

    def test_root_deletion_never_lowers_the_tombstone_revision(self):
        h=self.FIXTURE();h.setUp()
        try:
            h.register();_,_,saved=h.save();node=saved['node']
            _,_,result=h.request('GET','/api/spaces/root/'+node['id']);sid=result['space']['id']
            _,_,preview=h.request('GET','/api/spaces/'+sid+'/delete-preview')
            higher=node['revision']+100
            with contextlib.closing(sqlite3.connect(h.database)) as db:
                db.execute("INSERT INTO deleted_nodes(user_id,revision) VALUES(?,?) "
                           "ON CONFLICT(user_id) DO UPDATE SET revision=excluded.revision",
                           (node['id'],higher))
                db.commit()
            status,_,_=h.request('DELETE','/api/spaces/'+sid,{'deleteToken':preview['token']})
            self.assertEqual(status,200)
            with contextlib.closing(sqlite3.connect(h.database)) as db:
                stored=db.execute("SELECT revision FROM deleted_nodes WHERE user_id=?",
                                  (node['id'],)).fetchone()[0]
            # Legacy: ON CONFLICT DO UPDATE SET revision=max(revision, excluded).
            self.assertGreaterEqual(stored,higher)
        finally:h.tearDown()

    def test_owner_csrf_preview_root_deletion_and_stale_recreate(self):
        h=self.FIXTURE();h.setUp()
        try:
            h.register();_,_,saved=h.save();old=saved['node']
            _,_,result=h.request('GET','/api/spaces/root/'+old['id']);sid=result['space']['id']
            path='/api/spaces/'+sid
            self.assertEqual(h.request('GET',path+'/delete-preview',cookie=False)[0],401)
            owner_cookie,owner_csrf=h.cookie,h.csrf
            h.register('second_owner')
            self.assertEqual(h.request('GET',path+'/delete-preview')[0],403)
            self.assertEqual(h.request('DELETE',path,{'deleteToken':'0'*64})[0],403)
            h.cookie,h.csrf=owner_cookie,owner_csrf
            status,_,preview=h.request('GET',path+'/delete-preview');self.assertEqual(status,200)
            self.assertEqual(h.request('DELETE',path,{'deleteToken':preview['token']},csrf=False)[0],403)
            status,_,deleted=h.request('DELETE',path,{'deleteToken':preview['token']})
            self.assertEqual(status,200,deleted);self.assertIsNone(deleted['node'])
            self.assertEqual(h.request('GET','/api/nodes/'+old['id'])[0],404)
            _,_,session=h.request('GET','/api/session');self.assertIsNotNone(session['user']);self.assertIsNone(session['node'])
            self.assertEqual(h.save(old,old['revision'])[0],409)
            status,_,new=h.save();self.assertEqual(status,200,new)
            self.assertGreater(new['node']['revision'],old['revision'])
            self.assertEqual(h.save(old,old['revision'])[0],409)
            _,_,root=h.request('GET','/api/spaces/root/'+new['node']['id'])
            self.assertNotEqual(root['space']['id'],sid)
            self.assertEqual(h.request('DELETE',path,{'deleteToken':preview['token']})[0],404)
        finally:h.tearDown()
