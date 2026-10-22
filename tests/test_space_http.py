import http.client
import unittest
from test_accounts import AccountHTTPTests


class SpaceHTTPTests(unittest.TestCase):
    FIXTURE=AccountHTTPTests

    def test_pdf_upload_and_authorized_binary_response(self):
        h=self.FIXTURE();h.setUp()
        try:
            h.register();_,_,saved=h.save()
            _,_,result=h.request('GET','/api/spaces/root/'+saved['node']['id'])
            _,_,result=h.request('POST','/api/spaces/'+result['space']['id']+'/children',{'kind':'study','title':'PDF 书房'})
            study=result['space'];content=b'%PDF-1.7\nexample\n%%EOF'
            status,_,result=h.request('POST','/api/spaces/'+study['id']+'/uploads',{'filename':'note.pdf','size':len(content),'visibility':'public'})
            self.assertEqual(status,201,result);task=result['upload']
            status,_,result=h.request('PUT','/api/uploads/'+task['id'],raw=content,headers={'Content-Type':'application/octet-stream','X-Upload-Offset':'0'})
            self.assertEqual(status,200,result)
            status,_,result=h.request('POST','/api/uploads/'+task['id']+'/complete',{})
            self.assertEqual(status,200,result);fid=result['fileId']
            self.assertEqual(result['space']['payload']['format'],'pdf')
            self.assertEqual(h.request('GET','/api/files/'+fid,cookie=False)[0],404)
            conn=http.client.HTTPConnection('127.0.0.1',h.server.server_port,timeout=10)
            conn.request('GET','/api/files/'+fid,headers={'Cookie':h.cookie})
            response=conn.getresponse()
            self.assertEqual(response.status,200)
            self.assertEqual(response.getheader('Content-Type'),'application/pdf')
            self.assertEqual(response.getheader('Cache-Control'),'no-store')
            self.assertEqual(response.getheader('X-Content-Type-Options'),'nosniff')
            self.assertEqual(response.read(),content);conn.close()
        finally:h.tearDown()

    def test_nested_permissions_and_streamed_note_upload(self):
        h=self.FIXTURE()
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
