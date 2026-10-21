"""Independent spaces, iterative ancestry and inherited privacy."""
import json
import time
import uuid
from .security import APIError

KINDS = {'galaxy', 'study', 'writing', 'drawing', 'html'}


def fail(status, message, code='space'):
    raise APIError(status, code, message)


def title(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 80:
        fail(400, '名称请填写 1–80 个字符。')
    if any(ord(c) < 32 for c in value):
        fail(400, '名称包含无效字符。')
    return value.strip()


def visibility(value):
    if value not in ('public', 'private'):
        fail(400, '请选择公开或私有。')
    return value


class Spaces:
    def __init__(self, store):
        self.store = store
        with store.connection() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS spaces (
                    id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES users(id),
                    parent_id TEXT REFERENCES spaces(id), kind TEXT NOT NULL,
                    title TEXT NOT NULL, visibility TEXT NOT NULL, revision INTEGER NOT NULL,
                    payload TEXT NOT NULL DEFAULT '{}', legacy_key TEXT,
                    created_at INTEGER NOT NULL, UNIQUE(owner_id,legacy_key));
                CREATE INDEX IF NOT EXISTS spaces_parent ON spaces(parent_id);
            ''')

    @staticmethod
    def row(db, sid):
        row = db.execute('SELECT * FROM spaces WHERE id=?', (sid,)).fetchone()
        if row is None:
            fail(404, '空间不存在或不可访问。', 'not_found')
        return dict(row)

    def chain(self, db, sid):
        rows, seen = [], set()
        while sid:
            if sid in seen:
                fail(500, '空间关系异常。')
            seen.add(sid)
            row = self.row(db, sid)
            rows.append(row)
            sid = row['parent_id']
        return rows

    def allowed(self, db, sid, viewer):
        chain = self.chain(db, sid)
        if chain[0]['owner_id'] != viewer and any(r['visibility'] != 'public' for r in chain):
            fail(404, '空间不存在或不可访问。', 'not_found')
        return chain

    @staticmethod
    def brief(row):
        result={key: row[key] for key in ('id','owner_id','parent_id','kind','title','visibility','revision')}
        if row['kind']=='legacy': result['legacyId']=row['legacy_key']
        return result

    def view(self, db, sid, viewer):
        chain = self.allowed(db, sid, viewer)
        row = chain[0]
        own = row['owner_id'] == viewer
        children = db.execute('SELECT * FROM spaces WHERE parent_id=? ORDER BY created_at,id LIMIT 500', (sid,)).fetchall()
        result = self.brief(row)
        result.update(payload=json.loads(row['payload']), own=own,
                      ancestors=[self.brief(r) for r in reversed(chain[1:])],
                      children=[self.brief(r) for r in children if own or r['visibility']=='public'])
        return result

    def get(self, sid, viewer):
        with self.store.connection() as db:
            return self.view(db, sid, viewer)

    def root(self, node_id, viewer):
        with self.store.connection(write=True) as db:
            entry = db.execute('SELECT user_id,data,revision FROM nodes WHERE node_id=?', (node_id,)).fetchone()
            if entry is None:
                fail(404, '请先创建主星系。', 'not_found')
            owner = entry['user_id']
            node = json.loads(entry['data'])
            deleted=db.execute('SELECT revision FROM deleted_nodes WHERE user_id=?',(owner,)).fetchone()
            generation=':'+str(deleted['revision']) if deleted else ''
            sid = 's-' + uuid.uuid5(uuid.NAMESPACE_URL, 'starfield-root:'+owner+generation).hex
            now = int(time.time())
            previous=db.execute('SELECT payload FROM spaces WHERE id=?',(sid,)).fetchone()
            migrate=not previous or json.loads(previous['payload']).get('nodeRevision')!=entry['revision']
            db.execute('INSERT OR IGNORE INTO spaces VALUES (?,?,?,?,?,?,?,?,?,?)',
                       (sid,owner,None,'galaxy',node['name'],'public',1,'{}','__root__',now))
            for child in (node.get('children',[]) if migrate else []):
                cid = 's-' + uuid.uuid5(uuid.NAMESPACE_URL, owner+':'+child['id']+generation).hex
                db.execute('INSERT INTO spaces VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(owner_id,legacy_key) DO UPDATE SET payload=excluded.payload',
                           (cid,owner,sid,'legacy',child['title'],'public',1,
                            json.dumps(child,ensure_ascii=False),child['id'],now))
            if migrate:
                db.execute('UPDATE spaces SET payload=? WHERE id=?',(json.dumps({'nodeRevision':entry['revision']}),sid))
            return self.view(db, sid, viewer)

    def create(self, owner, parent_id, data):
        kind = data.get('kind')
        if kind not in KINDS:
            fail(400, '请选择有效模板。')
        name, access = title(data.get('title')), visibility(data.get('visibility','private'))
        with self.store.connection(write=True) as db:
            parent = self.row(db,parent_id)
            if parent['owner_id'] != owner:
                fail(403,'只能在自己的星系内创建空间。')
            if parent['kind'] != 'galaxy':
                fail(400,'请在星系空间内创建子空间。')
            if db.execute('SELECT count(*) FROM spaces WHERE parent_id=?',(parent_id,)).fetchone()[0] >= 500:
                fail(400,'当前层最多 500 个空间，请另建一层星系。')
            if db.execute('SELECT count(*) FROM spaces WHERE owner_id=?',(owner,)).fetchone()[0] >= 10000:
                fail(400,'账号空间数量已达上限。')
            sid='s-'+uuid.uuid4().hex
            payload={'text':''} if kind=='writing' else {}
            db.execute('INSERT INTO spaces VALUES (?,?,?,?,?,?,?,?,?,?)',
                       (sid,owner,parent_id,kind,name,access,1,json.dumps(payload),None,int(time.time())))
            return self.view(db,sid,owner)

    def update(self, owner, sid, data):
        with self.store.connection(write=True) as db:
            row=self.row(db,sid)
            if row['owner_id'] != owner:
                fail(403,'只能修改自己的空间。')
            if type(data.get('revision')) is not int or data['revision']!=row['revision']:
                fail(409,'此空间已在其他页面更新。请保留草稿，重新打开后再保存。','conflict')
            name=title(data.get('title',row['title']))
            access=visibility(data.get('visibility',row['visibility']))
            payload=json.loads(row['payload'])
            if 'payload' in data:
                incoming=data['payload']
                if row['kind']!='writing' or not isinstance(incoming,dict) or not isinstance(incoming.get('text'),str):
                    fail(400,'此空间内容格式无效。')
                if len(incoming['text'].encode('utf-8')) > 256*1024:
                    fail(413,'文案最多 256 KiB；更大的笔记请上传至书房。')
                payload={'text':incoming['text']}
            db.execute('UPDATE spaces SET title=?,visibility=?,payload=?,revision=revision+1 WHERE id=?',
                       (name,access,json.dumps(payload,ensure_ascii=False),sid))
            return self.view(db,sid,owner)

    def filter_node(self, node, viewer=None):
        """Legacy public endpoints must respect newly set space privacy too."""
        if node is None or (viewer is not None and node.get('ownerId')==viewer):
            return node
        result={k:v for k,v in node.items() if k!='html'}
        with self.store.connection() as db:
            row=db.execute('SELECT user_id FROM nodes WHERE node_id=?',(node['id'],)).fetchone()
            if row is None: return result
            owner=row['user_id']
            root=db.execute("SELECT id FROM spaces WHERE owner_id=? AND legacy_key='__root__'",(owner,)).fetchone()
            if root:
                try: self.allowed(db,root['id'],viewer)
                except APIError:
                    result['children']=[]
                    return result
            filtered=[]
            for child in node.get('children',[]):
                entry=db.execute('SELECT id FROM spaces WHERE owner_id=? AND legacy_key=?',(owner,child['id'])).fetchone()
                if entry:
                    try: self.allowed(db,entry['id'],viewer)
                    except APIError: continue
                filtered.append(child)
            result['children']=filtered
        return result

