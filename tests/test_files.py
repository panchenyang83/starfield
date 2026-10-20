import io
import pathlib
import unittest
from test_spaces import SpaceTests
from backend.security import APIError


class FileTests(SpaceTests):
    def files(self):
        self.assertTrue((pathlib.Path(__file__).parents[1]/'backend/files.py').exists(),'file uploads not implemented')
        from backend.files import Files
        return Files(self.store,self.spaces,pathlib.Path(self.temp.name)/'files',reserve_free=0)

    def test_chunk_retries_resume_and_private_file_permissions(self):
        files=self.files()
        root=self.spaces.root('user-alice','alice')
        study=self.spaces.create('alice',root['id'],{'kind':'study','title':'书房'})
        upload=files.start('alice',study['id'],{'filename':'note.html','size':6,'visibility':'public'})
        files.chunk('alice',upload['id'],0,io.BytesIO(b'abc'),3)
        with self.assertRaises(APIError): files.chunk('alice',upload['id'],0,io.BytesIO(b'abc'),3)
        self.assertEqual(files.status('alice',upload['id'])['offset'],3)
        files.chunk('alice',upload['id'],3,io.BytesIO(b'def'),3)
        saved=files.complete('alice',upload['id'])
        fid=saved['space']['payload']['fileId']
        self.assertEqual(files.read(fid,'alice')[0].read_bytes(),b'abcdef')
        with self.assertRaises(APIError): files.read(fid,'bob')
        self.spaces.update('alice',study['id'],{'revision':1,'visibility':'public'})
        self.assertEqual(files.read(fid,None)[0].read_bytes(),b'abcdef')

    def test_quota_counts_incomplete_reservations(self):
        files=self.files(); files.account_limit=8
        root=self.spaces.root('user-alice','alice')
        study=self.spaces.create('alice',root['id'],{'kind':'study','title':'书房'})
        files.start('alice',study['id'],{'filename':'a.html','size':6})
        with self.assertRaises(APIError): files.start('alice',study['id'],{'filename':'b.html','size':6})


if __name__=='__main__': unittest.main()
