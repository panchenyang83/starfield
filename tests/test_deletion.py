import io
import unittest
import test_spaces
from backend.files import Files
from backend.security import APIError
from pathlib import Path


class DeletionTests(unittest.TestCase):
    tearDown=test_spaces.SpaceTests.tearDown

    def setUp(self):
        test_spaces.SpaceTests.setUp(self)
        from backend.deletion import NodeDeletion
        self.files=Files(self.store,self.spaces,Path(self.temp.name)/'files',reserve_free=0)
        self.deletion=NodeDeletion(self.files)
        self.root=self.spaces.root('user-alice','alice')

    def remove(self,sid):
        return self.deletion.delete('alice',sid,self.deletion.preview('alice',sid)['token'])

    def test_only_owner_can_preview_or_delete(self):
        for owner in ['bob',None]:
            with self.assertRaises(APIError):self.deletion.preview(owner,self.root['id'])
            with self.assertRaises(APIError):self.deletion.delete(owner,self.root['id'],'bad')
        self.assertEqual(self.spaces.get(self.root['id'],'alice')['id'],self.root['id'])

    def test_delete_leaf_does_not_resurrect_from_legacy_node(self):
        leaf=self.root['children'][0]['id'];self.remove(leaf)
        self.assertEqual(self.spaces.root('user-alice','alice')['children'],[])
        self.assertEqual(self.store.get_node('user-alice')['children'],[])
        with self.assertRaises(APIError):self.spaces.get(leaf,'alice')

    def test_subtree_files_pending_uploads_and_siblings(self):
        study=self.spaces.create('alice',self.root['id'],{'kind':'study','title':'书房'})
        task=self.files.start('alice',study['id'],{'filename':'note.pdf','size':10})
        self.files.chunk('alice',task['id'],0,io.BytesIO(b'%PDF-1.7\nX'),10)
        saved=self.files.complete('alice',task['id'])
        pending=self.files.start('alice',study['id'],{'filename':'pending.html','size':20})
        info=self.deletion.preview('alice',study['id'])
        self.assertEqual(info['spaces'],2);self.assertEqual(info['files'],1);self.assertEqual(info['uploads'],1)
        self.deletion.delete('alice',study['id'],info['token'])
        self.assertFalse((self.files.directory/saved['fileId']).exists())
        self.assertFalse((self.files.directory/(pending['id']+'.part')).exists())
        self.assertEqual(len(self.spaces.get(self.root['id'],'alice')['children']),1)
        with self.assertRaises(APIError):self.files.status('alice',pending['id'])

    def test_confirmation_is_invalidated_by_new_descendant_or_edit(self):
        old=self.deletion.preview('alice',self.root['id'])
        self.spaces.create('alice',self.root['id'],{'kind':'writing','title':'新笔记'})
        with self.assertRaises(APIError) as error:self.deletion.delete('alice',self.root['id'],old['token'])
        self.assertEqual(error.exception.status,409)

    def test_delete_root_removes_main_node_but_keeps_account_and_new_root_is_distinct(self):
        old=self.root['id'];self.remove(old)
        self.assertIsNone(self.store.get_node('user-alice'))
        self.assertIsNotNone(self.store.user_by_name('alice'))
        with self.assertRaises(APIError):self.spaces.root('user-alice','alice')
        with self.store.connection(write=True) as db:
            import json
            data=json.dumps({'id':'user-alice','name':'新星系','children':[]})
            db.execute('INSERT INTO nodes VALUES (?,?,?,?,?,?)',('alice','user-alice',2,data,data,0))
        self.assertNotEqual(self.spaces.root('user-alice','alice')['id'],old)

    def test_changes_to_uploaded_content_invalidate_confirmation(self):
        study=self.spaces.create('alice',self.root['id'],{'kind':'study','title':'book'})
        task=self.files.start('alice',study['id'],{'filename':'x.html','size':5})
        preview=self.deletion.preview('alice',study['id'])
        self.files.chunk('alice',task['id'],0,io.BytesIO(b'hello'),5)
        with self.assertRaises(APIError):self.deletion.delete('alice',study['id'],preview['token'])
        self.assertEqual(self.files.status('alice',task['id'])['offset'],5)

    def test_file_cleanup_failure_is_retained_and_retried(self):
        from unittest.mock import patch
        study=self.spaces.create('alice',self.root['id'],{'kind':'study','title':'book'})
        task=self.files.start('alice',study['id'],{'filename':'x.html','size':5})
        self.files.chunk('alice',task['id'],0,io.BytesIO(b'hello'),5)
        saved=self.files.complete('alice',task['id']);path=self.files.directory/saved['fileId']
        with patch.object(Path,'unlink',side_effect=PermissionError('temporary lock')):
            self.remove(study['id'])
        self.assertTrue(path.exists())
        with self.assertRaises(APIError):self.files.read(saved['fileId'],'alice')
        self.files.cleanup_deleted();self.assertFalse(path.exists())
