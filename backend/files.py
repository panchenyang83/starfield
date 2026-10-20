"""Disk-backed uploads, transactional quota reservations and authorized reads."""
import json
import os
from pathlib import Path
import shutil
import time
import uuid
from .spaces import fail, title, visibility

MIB=1024*1024


class Files:
    chunk_size=MIB
    file_limit=50*MIB
    account_limit=500*MIB

    def __init__(self,store,spaces,directory,reserve_free=1024*MIB):
        self.store,self.spaces=store,spaces
        self.directory=Path(directory).resolve()
        self.directory.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.reserve_free=reserve_free
        with store.connection() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS file_gc (name TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS space_files (
                    id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES users(id),
                    filename TEXT NOT NULL, size INTEGER NOT NULL, mime TEXT NOT NULL, created_at INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS space_uploads (
                    id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES users(id), space_id TEXT NOT NULL REFERENCES spaces(id),
                    filename TEXT NOT NULL, size INTEGER NOT NULL, offset INTEGER NOT NULL, mime TEXT NOT NULL,
                    visibility TEXT NOT NULL, revision INTEGER NOT NULL, created_at INTEGER NOT NULL);
            ''')

    def cleanup_deleted(self):
        with self.store.connection(write=True) as db:
            for row in db.execute('SELECT name FROM file_gc').fetchall():
                try: (self.directory/row['name']).unlink(missing_ok=True)
                except OSError: continue
                db.execute('DELETE FROM file_gc WHERE name=?',(row['name'],))

    def disk(self,additional=0):
        if shutil.disk_usage(self.directory).free < self.reserve_free+additional:
            fail(507,'服务器剩余磁盘不足，请先清理文件或扩容。','disk_full')

    def start(self,owner,sid,data):
        self.cleanup_deleted()
        name=data.get('filename')
        if not isinstance(name,str) or len(name)>200 or '/' in name or '\\' in name or any(ord(c)<32 for c in name):
            fail(400,'文件名无效。')
        size=data.get('size')
        if type(size) is not int or not 1<=size<=self.file_limit:
            fail(413,'单个文件需为 1 字节到 50 MiB。')
        access=visibility(data.get('visibility','private'))
        now=int(time.time())
        with self.store.connection(write=True) as db:
            stale=db.execute('SELECT id FROM space_uploads WHERE created_at<?',(now-86400,)).fetchall()
            for row in stale:
                (self.directory/(row['id']+'.part')).unlink(missing_ok=True)
                if db.execute('SELECT 1 FROM space_files WHERE id=?',(row['id'],)).fetchone() is None:
                    (self.directory/row['id']).unlink(missing_ok=True)
            db.execute('DELETE FROM space_uploads WHERE created_at<?',(now-86400,))
            space=self.spaces.row(db,sid)
            if space['owner_id']!=owner: fail(403,'只能上传到自己的空间。')
            if space['kind'] in ('study','html') and name.lower().endswith(('.html','.htm')):
                mime='text/html; charset=utf-8'
                if space['kind']=='html' and (type(data.get('revision')) is not int or data['revision']!=space['revision']):
                    fail(409,'HTML 空间已在其他页面更新，请重新进入后再上传。','conflict')
                if space['kind']=='study' and db.execute('SELECT count(*) FROM spaces WHERE parent_id=?',(sid,)).fetchone()[0]>=500:
                    fail(400,'当前书房最多 500 本书，请新建书房。')
            elif space['kind']=='study' and name.lower().endswith('.pdf'):
                mime='application/pdf'
                if db.execute('SELECT count(*) FROM spaces WHERE parent_id=?',(sid,)).fetchone()[0]>=500:
                    fail(400,'当前书房最多 500 本书，请新建书房。')
            elif space['kind']=='drawing' and name.lower().endswith('.png'):
                mime='image/png'
                if type(data.get('revision')) is not int or data['revision']!=space['revision']:
                    fail(409,'画稿已在其他页面更新，请先导出再重新打开。','conflict')
            else: fail(400,'书房支持 HTML 或 PDF；自定义空间支持 HTML；画稿支持 PNG。')
            used=db.execute('SELECT coalesce(sum(size),0) FROM space_files WHERE owner_id=?',(owner,)).fetchone()[0]
            reserved=db.execute('SELECT coalesce(sum(size),0) FROM space_uploads WHERE owner_id=?',(owner,)).fetchone()[0]
            if used+reserved+size>self.account_limit:
                fail(413,'账号文件空间已满（500 MiB），请删除不需要的书或画稿。','quota')
            pending=db.execute('SELECT coalesce(sum(size-offset),0) FROM space_uploads').fetchone()[0]
            self.disk(size+pending)
            uid='f-'+uuid.uuid4().hex
            (self.directory/(uid+'.part')).touch(mode=0o600)
            db.execute('INSERT INTO space_uploads VALUES (?,?,?,?,?,?,?,?,?,?)',
                       (uid,owner,sid,name,size,0,mime,access,space['revision'],now))
            return {'id':uid,'offset':0,'size':size,'chunkSize':self.chunk_size}

    def upload(self,db,owner,uid):
        row=db.execute('SELECT * FROM space_uploads WHERE id=? AND owner_id=?',(uid,owner)).fetchone()
        if row is None: fail(404,'上传任务不存在或已过期，请重新上传。','not_found')
        return dict(row)

    def status(self,owner,uid):
        with self.store.connection() as db:
            row=self.upload(db,owner,uid)
            return {k:row[k] for k in ('id','size','offset')} | {'chunkSize':self.chunk_size}

    def chunk(self,owner,uid,offset,stream,length):
        with self.store.connection(write=True) as db:
            row=self.upload(db,owner,uid)
            if type(offset) is not int or offset!=row['offset']:
                fail(409,'上传进度已改变，请恢复上传。','offset')
            if not 1<=length<=self.chunk_size or offset+length>row['size']:
                fail(400,'上传分片大小无效。')
            self.disk(length)
            path=self.directory/(uid+'.part')
            try:
                with path.open('r+b') as target:
                    target.seek(offset)
                    remaining=length
                    while remaining:
                        data=stream.read(min(65536,remaining))
                        if not data: fail(400,'分片不完整，请重试。','incomplete')
                        target.write(data); remaining-=len(data)
                    target.truncate(offset+length);target.flush();os.fsync(target.fileno())
                db.execute('UPDATE space_uploads SET offset=? WHERE id=?',(offset+length,uid))
            except BaseException:
                with path.open('r+b') as target: target.truncate(offset)
                raise
            return {'id':uid,'size':row['size'],'offset':offset+length,'chunkSize':self.chunk_size}

    def complete(self,owner,uid):
        with self.store.connection(write=True) as db:
            # Retrying after a lost success response must not create a second book.
            completed=db.execute('SELECT 1 FROM space_files WHERE id=? AND owner_id=?',(uid,owner)).fetchone()
            if completed:
                ref=db.execute("SELECT id FROM spaces WHERE owner_id=? AND json_extract(payload,'$.fileId')=?",(owner,uid)).fetchone()
                if ref: return {'space':self.spaces.view(db,ref['id'],owner),'fileId':uid}
            row=self.upload(db,owner,uid)
            path=self.directory/(uid+'.part')
            if row['offset']!=row['size'] or not path.is_file() or path.stat().st_size!=row['size']:
                fail(409,'文件尚未上传完整。','incomplete')
            space=self.spaces.row(db,row['space_id'])
            if space['kind'] in ('drawing','html') and space['revision']!=row['revision']:
                fail(409,'空间已被其他页面更新，请重新打开后再上传。','conflict')
            if row['mime']=='image/png':
                with path.open('rb') as source:
                    if source.read(8)!=b'\x89PNG\r\n\x1a\n': fail(400,'画稿不是有效的 PNG 文件。')
            if row['mime']=='application/pdf':
                with path.open('rb') as source:
                    if not source.read(8).startswith(b'%PDF-'):
                        fail(400,'文件不是有效的 PDF，请选择原始 PDF 文件。')
            final=self.directory/uid
            # Preserve the resumable source until the database transaction commits.
            self.disk(row['size'])
            shutil.copyfile(path,final)
            db.execute('INSERT INTO space_files VALUES (?,?,?,?,?,?)',
                       (uid,owner,row['filename'],row['size'],row['mime'],int(time.time())))
            old_file=None
            if space['kind']=='study':
                if db.execute('SELECT count(*) FROM spaces WHERE parent_id=?',(space['id'],)).fetchone()[0]>=500:
                    fail(400,'当前书房已满，请在其他书房上传。')
                sid='s-'+uuid.uuid4().hex
                db.execute('INSERT INTO spaces VALUES (?,?,?,?,?,?,?,?,?,?)',
                           (sid,owner,space['id'],'book',title(Path(row['filename']).stem[:80] or '笔记'),row['visibility'],1,
                            json.dumps({'fileId':uid,**({'format':'pdf'} if row['mime']=='application/pdf' else {})}),None,int(time.time())))
            else:
                sid=space['id'];old_file=json.loads(space['payload']).get('fileId')
                db.execute('UPDATE spaces SET payload=?,revision=revision+1 WHERE id=?',(json.dumps({'fileId':uid}),sid))
            db.execute('DELETE FROM space_uploads WHERE id=?',(uid,))
            if old_file: db.execute('DELETE FROM space_files WHERE id=? AND owner_id=?',(old_file,owner))
            result={'space':self.spaces.view(db,sid,owner),'fileId':uid}
        path.unlink(missing_ok=True)
        if old_file: (self.directory/old_file).unlink(missing_ok=True)
        return result

    def read(self,fid,viewer):
        with self.store.connection() as db:
            row=db.execute('SELECT * FROM space_files WHERE id=?',(fid,)).fetchone()
            if row is None: fail(404,'文件不存在或不可访问。','not_found')
            if row['owner_id']!=viewer:
                references=db.execute("SELECT id FROM spaces WHERE json_extract(payload,'$.fileId')=?",(fid,)).fetchall()
                for ref in references:
                    try: self.spaces.allowed(db,ref['id'],viewer);break
                    except Exception: continue
                else: fail(404,'文件不存在或不可访问。','not_found')
            path=self.directory/fid
            if not path.is_file(): fail(404,'文件尚未恢复，请联系站点维护者。','not_found')
            return path,dict(row)

    def remove_book(self,owner,sid):
        with self.store.connection(write=True) as db:
            row=self.spaces.row(db,sid)
            if row['owner_id']!=owner or row['kind']!='book': fail(403,'只能删除自己的书。')
            fid=json.loads(row['payload']).get('fileId')
            db.execute('DELETE FROM spaces WHERE id=?',(sid,))
            db.execute('DELETE FROM space_files WHERE id=? AND owner_id=?',(fid,owner))
        if fid: (self.directory/fid).unlink(missing_ok=True)

    def cancel(self,owner,uid):
        with self.store.connection(write=True) as db:
            self.upload(db,owner,uid)
            db.execute('DELETE FROM space_uploads WHERE id=?',(uid,))
        (self.directory/(uid+'.part')).unlink(missing_ok=True)
