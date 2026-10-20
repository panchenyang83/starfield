import io
import pathlib
import unittest
from test_spaces import SpaceTests
from backend.files import Files
from backend.security import APIError


class CustomHTMLTests(SpaceTests):
    def test_custom_html_space_upload_replacement_and_privacy(self):
        root=self.spaces.root('user-alice','alice')
        space=self.spaces.create('alice',root['id'],{'kind':'html','title':'我的网页'})
        files=Files(self.store,self.spaces,pathlib.Path(self.temp.name)/'files',reserve_free=0)
        def save(content,revision):
            task=files.start('alice',space['id'],{'filename':'index.html','size':len(content),'revision':revision})
            files.chunk('alice',task['id'],0,io.BytesIO(content),len(content))
            return files.complete('alice',task['id'])
        first=save(b'<h1>one</h1>',1)
        with self.assertRaises(APIError): files.read(first['fileId'],None)
        with self.assertRaises(APIError): save(b'<h1>stale</h1>',1)
        second=save(b'<h1>two</h1>',first['space']['revision'])
        self.assertEqual(second['space']['id'],space['id'])
        with self.assertRaises(APIError): files.read(first['fileId'],'alice')
        self.assertEqual(files.read(second['fileId'],'alice')[0].read_bytes(),b'<h1>two</h1>')
        self.spaces.update('alice',space['id'],{'revision':second['space']['revision'],'visibility':'public'})
        self.assertEqual(files.read(second['fileId'],None)[0].read_bytes(),b'<h1>two</h1>')


if __name__=='__main__':unittest.main()
