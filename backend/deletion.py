"""Owner-only subtree deletion with a checked preview and transactional file GC."""
import hashlib
import hmac
import json
import re
import time
from .spaces import fail
from .validation import summary


class NodeDeletion:
    def __init__(self, files):
        self.files, self.store, self.spaces = files, files.store, files.spaces

    def collect(self, db, owner, sid):
        target = self.spaces.row(db, sid)
        if not owner or target['owner_id'] != owner:
            fail(403, '只能删除自己创建的节点。')
        # Revision covers writing edits; don't load every potentially large note.
        owned = [dict(r) for r in db.execute("SELECT id,owner_id,parent_id,kind,title,visibility,revision,legacy_key,created_at,CASE WHEN kind IN ('writing','legacy') THEN '{}' ELSE payload END AS payload FROM spaces WHERE owner_id=? ORDER BY id",(owner,))]
        children = {}
        for row in owned: children.setdefault(row['parent_id'], []).append(row)
        order, pending, seen = [], [target], set()
        while pending:
            row = pending.pop()
            if row['id'] in seen: fail(500, '空间关系异常，无法删除。')
            seen.add(row['id']); order.append(row); pending.extend(children.get(row['id'], []))
        root = target['legacy_key'] == '__root__'
        if root and len(order) != len(owned):
            fail(409, '账号存在未关联空间，请联系维护者后再删除根节点。')
        ids = {r['id'] for r in order}
        file_ids = {json.loads(r['payload']).get('fileId') for r in order}
        # Preserve a file if another surviving space references it.
        for row in owned:
            if row['id'] not in ids: file_ids.discard(json.loads(row['payload']).get('fileId'))
        files = [dict(r) for r in db.execute('SELECT * FROM space_files WHERE owner_id=? ORDER BY id',(owner,)) if root or r['id'] in file_ids]
        uploads = [dict(r) for r in db.execute('SELECT * FROM space_uploads WHERE owner_id=? ORDER BY id',(owner,)) if r['space_id'] in ids]
        entry = db.execute('SELECT * FROM nodes WHERE user_id=?',(owner,)).fetchone()
        entry = dict(entry) if entry else None
        fingerprint = json.dumps([sorted(order,key=lambda r:r['id']),files,uploads,entry],sort_keys=True,separators=(',',':')).encode()
        token = hashlib.sha256(fingerprint).hexdigest()
        return target, order, files, uploads, entry, root, token

    def preview(self, owner, sid):
        with self.store.connection() as db:
            target, rows, files, uploads, _, root, token = self.collect(db,owner,sid)
            return {'title':target['title'],'spaces':len(rows),'files':len(files),
                    'bytes':sum(r['size'] for r in files),'uploads':len(uploads),'root':root,'token':token}

    def delete(self, owner, sid, token):
        with self.store.connection(write=True) as db:
            target, rows, files, uploads, entry, root, expected = self.collect(db,owner,sid)
            if not isinstance(token,str) or not re.fullmatch(r'[a-f0-9]{64}',token) or not hmac.compare_digest(token,expected):
                fail(409,'删除范围已变化，请重新查看范围并确认。','conflict')
            names = {r['id'] for r in files}
            for upload in uploads:
                names.update((upload['id'],upload['id']+'.part'))
                db.execute('DELETE FROM space_uploads WHERE id=? AND owner_id=?',(upload['id'],owner))
            for record in files:
                db.execute('DELETE FROM space_files WHERE id=? AND owner_id=?',(record['id'],owner))
            for row in reversed(rows): db.execute('DELETE FROM spaces WHERE id=? AND owner_id=?',(row['id'],owner))
            for name in names:
                if not re.fullmatch(r'f-[a-f0-9]{32}(?:\.part)?',name): fail(500,'文件标识异常，无法删除。')
                db.execute('INSERT OR IGNORE INTO file_gc VALUES (?)',(name,))
            node = json.loads(entry['data']) if entry else None
            if root:
                if entry:
                    db.execute('INSERT INTO deleted_nodes VALUES (?,?) ON CONFLICT(user_id) DO UPDATE SET revision=max(revision,excluded.revision)',(owner,entry['revision']))
                db.execute('DELETE FROM nodes WHERE user_id=?',(owner,)); node=None
            elif entry:
                removed = {r['legacy_key'] for r in rows if r['kind']=='legacy'}
                if removed:
                    node['children'] = [c for c in node['children'] if c['id'] not in removed]
                    node['revision'] = entry['revision']+1
                    db.execute('UPDATE nodes SET data=?,summary_data=?,revision=?,updated_at=? WHERE user_id=?',
                        (json.dumps(node,ensure_ascii=False),json.dumps(summary(node),ensure_ascii=False),node['revision'],int(time.time()),owner))
            if target['parent_id']:
                db.execute('UPDATE spaces SET revision=revision+1 WHERE id=?',(target['parent_id'],))
        self.files.cleanup_deleted()
        return {'ok':True,'root':root,'parentId':target['parent_id'],'node':node}
