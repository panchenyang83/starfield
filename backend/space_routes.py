"""HTTP routes for spaces and streaming uploads; extends the existing auth API."""
import re
from urllib.parse import quote
from .security import APIError, token_hash
from .spaces import fail
from .deletion import NodeDeletion

SID=re.compile(r's-[a-f0-9]{32}\Z')
FID=re.compile(r'f-[a-f0-9]{32}\Z')


def viewer(handler):
    token=handler.bearer()
    user=handler.server.store.current_user(token_hash(token)) if token else None
    return user['id'] if user else None


def dispatch(handler,path):
    if not path.startswith(('/api/spaces/','/api/uploads/','/api/files/')):
        return False
    method=handler.command
    spaces,files=handler.server.spaces,handler.server.files
    parts=path.strip('/').split('/')
    if method=='GET':
        uid=viewer(handler)
        if len(parts)==4 and parts[:3]==['api','spaces','root']:
            handler.respond(200,{'space':spaces.root(parts[3],uid)})
        elif len(parts)==3 and parts[1]=='spaces' and SID.fullmatch(parts[2]):
            handler.respond(200,{'space':spaces.get(parts[2],uid)})
        elif len(parts)==4 and parts[1]=='spaces' and SID.fullmatch(parts[2]) and parts[3]=='delete-preview':
            if uid is None: fail(401,'请先登录。','session')
            handler.respond(200,NodeDeletion(files).preview(uid,parts[2]))
        elif len(parts)==3 and parts[1]=='uploads' and FID.fullmatch(parts[2]):
            if uid is None: fail(401,'请先登录。','session')
            handler.respond(200,{'upload':files.status(uid,parts[2])})
        elif len(parts)==3 and parts[1]=='files' and FID.fullmatch(parts[2]):
            target,record=files.read(parts[2],uid)
            handler.close_connection=True
            handler.send_response(200)
            handler.send_header('Content-Type',record['mime'])
            handler.send_header('Content-Length',str(record['size']))
            handler.send_header('Cache-Control','no-store')
            handler.send_header('X-Content-Type-Options','nosniff')
            handler.send_header('Referrer-Policy','no-referrer')
            handler.send_header('Content-Disposition',"inline; filename*=UTF-8''"+quote(record['filename']))
            handler.send_header('Content-Security-Policy',"sandbox; default-src 'none'; img-src https: data:; style-src 'unsafe-inline' https:; font-src https: data:; media-src https: data:")
            handler.send_header('Connection','close')
            handler.end_headers()
            with target.open('rb') as source:
                while True:
                    chunk=source.read(65536)
                    if not chunk: break
                    handler.wfile.write(chunk)
        else: fail(404,'空间地址无效。','not_found')
        return True
    if method=='PUT' and len(parts)==3 and parts[1]=='uploads' and FID.fullmatch(parts[2]):
        if handler.headers.get_all('Origin') != [handler.server.origin]: fail(403,'请求来源无效。','origin')
        token,user=handler.require_session()
        if handler.headers.get('Sec-Fetch-Site') not in (None,'same-origin','none'): fail(403,'请求来源无效。','origin')
        if handler.headers.get('Content-Type')!='application/octet-stream': fail(415,'分片格式无效。')
        lengths=handler.headers.get_all('Content-Length') or []
        offset=handler.headers.get('X-Upload-Offset','')
        if len(lengths)!=1 or not re.fullmatch(r'\d{1,8}',lengths[0]) or not re.fullmatch(r'\d{1,10}',offset) or handler.headers.get('Transfer-Encoding'):
            fail(400,'上传长度无效。')
        handler.respond(200,{'upload':files.chunk(user['id'],parts[2],int(offset),handler.rfile,int(lengths[0]))})
        return True
    if method not in ('POST','PUT','DELETE'): fail(405,'不支持此操作。')
    data=handler.body(1024*1024,authorize=True)
    token,user=handler.authorized_session
    owner=user['id']
    handler.limit('save',owner)
    if len(parts)==4 and parts[1]=='spaces' and SID.fullmatch(parts[2]) and parts[3]=='children' and method=='POST':
        handler.respond(201,{'space':spaces.create(owner,parts[2],data)})
    elif len(parts)==3 and parts[1]=='spaces' and SID.fullmatch(parts[2]) and method=='PUT':
        handler.respond(200,{'space':spaces.update(owner,parts[2],data)})
    elif len(parts)==4 and parts[1]=='spaces' and SID.fullmatch(parts[2]) and parts[3]=='uploads' and method=='POST':
        handler.respond(201,{'upload':files.start(owner,parts[2],data)})
    elif len(parts)==4 and parts[1]=='uploads' and FID.fullmatch(parts[2]) and parts[3]=='complete' and method=='POST':
        handler.respond(200,files.complete(owner,parts[2]))
    elif len(parts)==3 and parts[1]=='uploads' and FID.fullmatch(parts[2]) and method=='DELETE':
        files.cancel(owner,parts[2]);handler.respond(200,{'ok':True})
    elif len(parts)==3 and parts[1]=='spaces' and SID.fullmatch(parts[2]) and method=='DELETE':
        handler.respond(200,NodeDeletion(files).delete(owner,parts[2],data.get('deleteToken')))
    else: fail(404,'空间地址无效。','not_found')
    return True
