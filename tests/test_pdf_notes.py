import io
import pathlib
import unittest
import test_spaces
from backend.files import Files
from backend.security import APIError


class PDFNotesTests(unittest.TestCase):
    tearDown = test_spaces.SpaceTests.tearDown
    def setUp(self):
        test_spaces.SpaceTests.setUp(self)
        self.files = Files(self.store, self.spaces, pathlib.Path(self.temp.name)/'files', reserve_free=0)
        root = self.spaces.root('user-alice', 'alice')
        self.study = self.spaces.create('alice', root['id'], {'kind':'study', 'title':'书房'})

    def test_pdf_resume_retry_and_inherited_privacy(self):
        content = b'%PDF-1.7\nexample\n%%EOF'
        task = self.files.start('alice', self.study['id'], {'filename':'notes.PDF','size':len(content),'visibility':'public'})
        self.files.chunk('alice',task['id'],0,io.BytesIO(content[:8]),8)
        self.assertEqual(self.files.status('alice',task['id'])['offset'],8)
        self.files.chunk('alice',task['id'],8,io.BytesIO(content[8:]),len(content)-8)
        saved = self.files.complete('alice',task['id'])
        self.assertEqual(saved['space']['payload']['format'],'pdf')
        self.assertEqual(self.files.complete('alice',task['id'])['space']['id'],saved['space']['id'])
        path,record = self.files.read(saved['fileId'],'alice')
        self.assertEqual(path.read_bytes(),content)
        self.assertEqual(record['mime'],'application/pdf')
        with self.assertRaises(APIError): self.files.read(saved['fileId'],None)
        self.spaces.update('alice',self.study['id'],{'revision':1,'visibility':'public'})
        self.assertEqual(self.files.read(saved['fileId'],None)[0].read_bytes(),content)
        self.files.remove_book('alice',saved['space']['id'])
        self.assertFalse(path.exists())

    def test_renamed_html_is_not_committed_as_pdf(self):
        content=b'<html>not a PDF</html>'
        task=self.files.start('alice',self.study['id'],{'filename':'fake.pdf','size':len(content)})
        self.files.chunk('alice',task['id'],0,io.BytesIO(content),len(content))
        with self.assertRaises(APIError): self.files.complete('alice',task['id'])
        self.assertEqual(self.spaces.get(self.study['id'],'alice')['children'],[])
        self.files.cancel('alice',task['id'])

    def test_pdf_does_not_replace_custom_html_or_drawing(self):
        root=self.spaces.root('user-alice','alice')
        for kind in ['html','drawing']:
            space=self.spaces.create('alice',root['id'],{'kind':kind,'title':kind})
            with self.assertRaises(APIError):
                self.files.start('alice',space['id'],{'filename':'note.pdf','size':20,'revision':1})

    def test_pdf_upload_reserves_existing_account_quota(self):
        self.files.account_limit=30
        self.files.start('alice',self.study['id'],{'filename':'one.pdf','size':20})
        with self.assertRaises(APIError):
            self.files.start('alice',self.study['id'],{'filename':'two.pdf','size':20})
