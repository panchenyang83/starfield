import http.client
import unittest
from test_accounts import AccountHTTPTests


class SpaceHTTPTests(unittest.TestCase):
    def test_nested_permissions_and_streamed_note_upload(self):
        h=AccountHTTPTests()
        h.setUp()
        try:
            h.register();status,headers,saved=h.save()
            self.assertEqual(status,200,saved)
            status,headers,result=h.request('GET','/api/spaces/root/'+saved['node']['id'])
            self.assertEqual(status,200,result);root=result['space']
            status,_,result=h.request('POST','/api/spaces/'+root['id']+'/children',{'kind':'study','title':'测试书房'})
            self.assertEqual(status,201,result);study=result['space']
            self.assertEqual(h.request('GET','/api/spaces/'+study['id'],cookie=False)[0],404)
            content=b'<h1>book</h1>'
            status,_,result=h.request('POST','/api/spaces/'+study['id']+'/uploads',{'filename':'book.html','size':len(content),'visibility':'public'})
            self.assertEqual(status,201,result);upload=result['upload']
            status,_,result=h.request('PUT','/api/uploads/'+upload['id'],raw=content,headers={'Content-Type':'application/octet-stream','X-Upload-Offset':'0'})
            self.assertEqual(status,200,result)
            status,_,result=h.request('POST','/api/uploads/'+upload['id']+'/complete',{})
            self.assertEqual(status,200,result);book=result['space'];fid=result['fileId']
            self.assertEqual(h.request('GET','/api/files/'+fid,cookie=False)[0],404)
            status,_,_=h.request('PUT','/api/spaces/'+study['id'],{'revision':1,'visibility':'public'})
            self.assertEqual(status,200)
            conn=http.client.HTTPConnection('127.0.0.1',h.server.server_port,timeout=10)
            conn.request('GET','/api/files/'+fid)
            response=conn.getresponse()
            self.assertEqual(response.status,200)
            self.assertEqual(response.read(),content)
            self.assertIn('sandbox',response.getheader('Content-Security-Policy'))
            conn.close()
            again=h.request('POST','/api/uploads/'+upload['id']+'/complete',{})
            self.assertEqual(again[2]['space']['id'],book['id'])
        finally:h.tearDown()


if __name__=='__main__':unittest.main()
