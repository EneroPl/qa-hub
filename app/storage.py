import hashlib
import json
import os
import secrets
import shutil
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("QA_DATA", ROOT / "data")).resolve()
FILES = DATA / 'files'
TEMP = DATA / 'inbox'
TEST_ROLES = ('tester','admin')
ROLES = ('viewer', *TEST_ROLES)


class Problem(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


@contextmanager
def database():
    db = sqlite3.connect(DATA / 'catalog.sqlite3', timeout=10)
    db.row_factory = sqlite3.Row
    db.execute('pragma foreign_keys=on')
    try:
        with db:
            yield db
    finally:
        db.close()


# Access is tied to users. Historical documents only need an author's ID and display name.
AUTHOR_TABLES = {
    'users': """
          id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, login TEXT UNIQUE COLLATE NOCASE,
          role TEXT NOT NULL, secret TEXT, active INTEGER DEFAULT 1""",
    'reports': """
          id INTEGER PRIMARY KEY AUTOINCREMENT, task TEXT NOT NULL, version INTEGER NOT NULL, rev INTEGER NOT NULL,
          sha TEXT NOT NULL UNIQUE, payload TEXT NOT NULL, uid INTEGER REFERENCES authors(id),
          created INTEGER NOT NULL, UNIQUE(task,version,rev)""",
    'dismissed_issues': """
          report INTEGER NOT NULL REFERENCES reports(id), item INTEGER NOT NULL,
          uid INTEGER NOT NULL REFERENCES authors(id), created INTEGER NOT NULL, PRIMARY KEY(report,item)""",
    'report_inbox': """
          id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER NOT NULL REFERENCES authors(id), fingerprint TEXT NOT NULL,
          title TEXT NOT NULL, keywords TEXT NOT NULL, task TEXT, tag TEXT, body TEXT, created INTEGER NOT NULL,
          report INTEGER REFERENCES reports(id), reviewer INTEGER REFERENCES authors(id),
          UNIQUE(uid,fingerprint)""",
    'regression_docs': """
          rid INTEGER NOT NULL REFERENCES releases(id), kind TEXT NOT NULL,
          rev INTEGER NOT NULL, body TEXT NOT NULL, source TEXT NOT NULL,
          plan TEXT NOT NULL, summary TEXT NOT NULL, uid INTEGER NOT NULL REFERENCES authors(id),
          created INTEGER NOT NULL, PRIMARY KEY(rid,kind,rev)"""
}


def init_authors(db):
    # Replace the old foreign keys atomically. Preserve IDs, including the highest
    # issued account ID, so a recreated login cannot inherit any author rights.
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA foreign_keys=OFF')
    db.execute('BEGIN IMMEDIATE')
    existing = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if 'authors' not in existing:
        db.execute('CREATE TABLE authors(id INTEGER PRIMARY KEY, name TEXT NOT NULL)')
        for table, columns in AUTHOR_TABLES.items():
            if table not in existing:
                db.execute(f'CREATE TABLE {table} ({columns})')
                continue
            db.execute(f'CREATE TABLE new_{table} ({columns})')
            db.execute(f'INSERT INTO new_{table} SELECT * FROM {table}')
            db.execute(f'DROP TABLE {table}')
            db.execute(f'ALTER TABLE new_{table} RENAME TO {table}')
        db.execute('INSERT INTO authors SELECT id,name FROM users')
        if db.execute('PRAGMA foreign_key_check').fetchone():
            raise RuntimeError('Cannot migrate QA Hub authors without losing referenced records')
    db.execute("""CREATE TRIGGER IF NOT EXISTS add_author AFTER INSERT ON users
                  BEGIN INSERT INTO authors VALUES (NEW.id,NEW.name); END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS rename_author AFTER UPDATE OF name ON users
                  BEGIN UPDATE authors SET name=NEW.name WHERE id=NEW.id; END""")
    db.commit()
    db.execute('PRAGMA foreign_keys=ON')


def init():
    for p in (DATA, FILES, TEMP, DATA/'media'):
        p.mkdir(parents=True, exist_ok=True)
    with database() as db:
        init_authors(db)
        db.executescript("""
        INSERT OR IGNORE INTO users(id,name,login,role) VALUES (1,'Administrator','admin','admin');
        CREATE TABLE IF NOT EXISTS sessions(
          key TEXT PRIMARY KEY, uid INTEGER REFERENCES users(id), expires INTEGER);
        CREATE TABLE IF NOT EXISTS codex_keys(
          uid INTEGER PRIMARY KEY REFERENCES users(id), digest TEXT UNIQUE NOT NULL, created INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS codex_pending(
          request TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL, code TEXT NOT NULL, expires INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS codex_devices(
          id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER NOT NULL REFERENCES users(id),
          digest TEXT UNIQUE NOT NULL, code TEXT NOT NULL, created INTEGER NOT NULL);
        CREATE TRIGGER IF NOT EXISTS revoke_codex_devices AFTER UPDATE OF secret,role,active ON users
        WHEN NEW.secret IS NOT OLD.secret OR NEW.active!=1 OR NEW.role='viewer'
        BEGIN DELETE FROM codex_devices WHERE uid=NEW.id; END;
        CREATE TABLE IF NOT EXISTS invitations(
          id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT UNIQUE NOT NULL,
          login TEXT UNIQUE COLLATE NOCASE NOT NULL, name TEXT NOT NULL, role TEXT NOT NULL,
          issuer INTEGER REFERENCES users(id), expires INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS pending(
          token TEXT PRIMARY KEY, uid INTEGER, created INTEGER, payload TEXT, previous INTEGER);
        CREATE TABLE IF NOT EXISTS inbox_receipts(
          uid INTEGER NOT NULL REFERENCES users(id), token TEXT NOT NULL,
          entry INTEGER NOT NULL REFERENCES report_inbox(id), PRIMARY KEY(uid,token));
        CREATE INDEX IF NOT EXISTS pending_inbox_by_owner ON report_inbox(uid) WHERE report IS NULL;
        CREATE TABLE IF NOT EXISTS releases(
          id INTEGER PRIMARY KEY, tag TEXT NOT NULL, status TEXT NOT NULL, items TEXT NOT NULL, synced INTEGER NOT NULL,
          error TEXT NOT NULL DEFAULT '');
        CREATE TABLE IF NOT EXISTS kit_requests(
          uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          rid INTEGER NOT NULL REFERENCES releases(id) ON DELETE CASCADE,
          task TEXT NOT NULL, tag TEXT NOT NULL, bugs TEXT NOT NULL, context INTEGER NOT NULL,
          device TEXT NOT NULL DEFAULT 'all',
          PRIMARY KEY(uid,rid,task));
        CREATE TRIGGER IF NOT EXISTS clear_kit_requests AFTER UPDATE OF active,role,secret ON users
        WHEN NEW.active!=1 OR NEW.role='viewer' OR NEW.secret IS NOT OLD.secret
        BEGIN DELETE FROM kit_requests WHERE uid=NEW.id; END;
        CREATE TABLE IF NOT EXISTS kit_sets(
          ref TEXT PRIMARY KEY, uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          rid INTEGER NOT NULL REFERENCES releases(id) ON DELETE CASCADE,
          task TEXT NOT NULL, tag TEXT NOT NULL, expires INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS kit_expiration ON kit_sets(expires);
        CREATE TABLE IF NOT EXISTS kit_images(
          ref TEXT NOT NULL REFERENCES kit_sets(ref) ON DELETE CASCADE, id TEXT NOT NULL,
          name TEXT NOT NULL, mime TEXT NOT NULL, size INTEGER NOT NULL, sha256 TEXT NOT NULL,
          PRIMARY KEY(ref,id));
        CREATE INDEX IF NOT EXISTS kit_file ON kit_images(sha256);
        CREATE TABLE IF NOT EXISTS bug_media(
          ref TEXT PRIMARY KEY REFERENCES kit_sets(ref) ON DELETE CASCADE,
          bug TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS preferences(
          uid INTEGER PRIMARY KEY REFERENCES users(id), pinned INTEGER REFERENCES releases(id),
          compact INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS subscriptions(
          uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          rid INTEGER NOT NULL REFERENCES releases(id) ON DELETE CASCADE,
          task TEXT NOT NULL, created INTEGER NOT NULL, PRIMARY KEY(uid,rid,task));
        CREATE INDEX IF NOT EXISTS subscriptions_by_task ON subscriptions(rid,task);
        CREATE TABLE IF NOT EXISTS paused_releases(
          rid INTEGER PRIMARY KEY REFERENCES releases(id) ON DELETE CASCADE, signals TEXT NOT NULL);
        CREATE VIEW IF NOT EXISTS active_subscriptions AS
          SELECT s.* FROM subscriptions s WHERE NOT EXISTS
          (SELECT 1 FROM paused_releases p WHERE p.rid=s.rid);
        CREATE VIEW IF NOT EXISTS active_chronicle AS
          SELECT c.* FROM chronicle c WHERE NOT EXISTS
          (SELECT 1 FROM paused_releases p WHERE p.rid=c.rid);
        CREATE TABLE IF NOT EXISTS planfix_accounts(
          uid INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
          employee TEXT NOT NULL UNIQUE, enabled INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS auto_follows(
          uid INTEGER NOT NULL, rid INTEGER NOT NULL, task TEXT NOT NULL,
          PRIMARY KEY(uid,rid,task),
          FOREIGN KEY(uid,rid,task) REFERENCES subscriptions(uid,rid,task) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS test_starts(
          uid INTEGER NOT NULL, rid INTEGER NOT NULL, task TEXT NOT NULL, test TEXT NOT NULL,
          PRIMARY KEY(uid,rid,task,test),
          FOREIGN KEY(uid,rid,task) REFERENCES auto_follows(uid,rid,task) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS unfollowed(
          uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          rid INTEGER NOT NULL REFERENCES releases(id) ON DELETE CASCADE,
          task TEXT NOT NULL, PRIMARY KEY(uid,rid,task));
        CREATE TABLE IF NOT EXISTS taskbook_schedule(
          singleton INTEGER PRIMARY KEY CHECK(singleton=1), checked INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS media_uploads(
          ref TEXT NOT NULL, uid INTEGER NOT NULL, created INTEGER NOT NULL, used INTEGER NOT NULL DEFAULT 0,
          PRIMARY KEY(ref,uid));
        CREATE TABLE IF NOT EXISTS tested_tasks(
          rid INTEGER NOT NULL REFERENCES releases(id) ON DELETE CASCADE, task TEXT NOT NULL,
          PRIMARY KEY(rid,task));
        CREATE TABLE IF NOT EXISTS chronicle(
          id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER NOT NULL, rid INTEGER NOT NULL,
          task TEXT NOT NULL, kind TEXT NOT NULL, reason TEXT NOT NULL,
          created INTEGER NOT NULL, viewed INTEGER,
          FOREIGN KEY(uid,rid,task) REFERENCES subscriptions(uid,rid,task) ON DELETE CASCADE);
        CREATE INDEX IF NOT EXISTS chronicle_by_reader ON chronicle(uid,viewed,id);
        CREATE INDEX IF NOT EXISTS chronicle_by_task ON chronicle(uid,rid,task);
        """)
        if 'device' not in {row[1] for row in db.execute('PRAGMA table_info(kit_requests)')}:
            db.execute("ALTER TABLE kit_requests ADD COLUMN device TEXT NOT NULL DEFAULT 'all'")
        from . import quality
        quality.init(db)
        cleanup(db)
        from . import kitmaterials
        kitmaterials.cleanup(db)
    for f in TEMP.glob("*.part"):
        if f.stat().st_mtime < time.time()-3600:
            f.unlink(missing_ok=True)


def cleanup(db):
    db.execute("DELETE FROM codex_pending WHERE expires<=?", (int(time.time()),))
    db.execute("DELETE FROM sessions WHERE expires<=?", (int(time.time()),))
    db.execute("DELETE FROM invitations WHERE expires<=?", (int(time.time()),))
    for row in db.execute("SELECT token FROM pending WHERE created<?", (time.time()-1800,)):
        (TEMP / (row['token']+'.part')).unlink(missing_ok=True)
    db.execute("DELETE FROM pending WHERE created<?", (time.time()-1800,))


def password(value, salt=None):
    if not isinstance(value, str) or not 10 <= len(value) <= 256:
        raise Problem('Пароль должен содержать от 10 до 256 символов.')
    salt = salt or secrets.token_hex(16)
    return salt + ':' + hashlib.pbkdf2_hmac('sha256', value.encode(), bytes.fromhex(salt), 600000).hex()


def matches(value, encoded):
    if not encoded or not isinstance(value, str) or not 10 <= len(value) <= 256:
        return False
    return secrets.compare_digest(password(value, encoded.split(':')[0]), encoded)


def public_user(row):
    return {k: row[k] for k in ('id', 'login', 'name', 'role', 'active')}


def metadata(row):
    item = json.loads(row['payload'])
    item.pop('sha', None)
    return dict(**item, id=row['id'], rev=row['rev'], created=row['created'],
                author=row['name'] or 'Без автора', uid=row['uid'])


def dismissed(db,report):
    return tuple(r[0] for r in db.execute('SELECT item FROM dismissed_issues WHERE report=? ORDER BY item',(report,)))


def history(db, task=None, paths=None):
    """Read selected histories in one query. Filesystem paths stay off the wire."""
    sql = """SELECT r.*,u.name,
             (SELECT group_concat(d.item) FROM dismissed_issues d WHERE d.report=r.id) AS hidden
             FROM reports r LEFT JOIN authors u ON r.uid=u.id
             WHERE json_extract(r.payload,'$.format')='md'"""
    args = ()
    if isinstance(task,str):
        sql += ' AND r.task=?'
        args = (task,)
    elif task is not None:
        sql += ' AND r.task IN (SELECT value FROM json_each(?))'
        args = (json.dumps(list(task)),)
    sql += ' ORDER BY r.task, r.version DESC, r.rev DESC'
    for row in db.execute(sql, args):
        item = metadata(row)
        if row['hidden']:
            item['dismissed']=sorted(map(int,row['hidden'].split(',')))
            item['bugs']=max(0,item.get('bugs',0)-len(item['dismissed']))
        if paths is not None:
            paths[row['id']]=location(row['sha'])
        yield item


def catalog(db, task=None, paths=None):
    groups = {}
    for item in history(db,task,paths):
        key = item['task']
        if key not in groups:
            groups[key] = {**item, 'history': []}
        groups[key]['history'].append(item)
    return sorted(groups.values(), key=lambda m: (m.get('day', ''), m['task']), reverse=True)


def location(sha):
    return FILES / (sha+'.md')


def latest(db, task):
    return db.execute("SELECT * FROM reports WHERE task=? ORDER BY version DESC,rev DESC LIMIT 1",
                      (task,)).fetchone()


def plan(db, info, user):
    same = db.execute("SELECT id FROM reports WHERE sha=?", (info['sha'],)).fetchone()
    old = latest(db, info['task'])
    if same:
        return 'duplicate', same['id']
    if not old:
        return 'new', 0
    if info['version'] == old['version']:
        if old['uid'] != user['id'] and user['role'] != 'admin':
            raise Problem('Править эту версию может только её автор или администратор.', 403)
        return 'revision', old['id']
    if info['version'] != old['version'] + 1:
        raise Problem(f"Сейчас опубликована v{old['version']}. Для ретеста нужна v{old['version']+1}.", 409)
    return 'retest', old['id']


def publish(db, src, info, uid, revision=1):
    from . import media, mdreports
    media.attach(db,uid,mdreports.decode(src.read_bytes()),True)
    dest = location(info['sha'])
    if not dest.exists():
        tmp = TEMP / (secrets.token_hex(20)+'.part')
        try:
            shutil.copyfile(src, tmp)
            with tmp.open('rb') as f:
                digest = hashlib.sha256()
                for block in iter(lambda: f.read(131072), b''):
                    digest.update(block)
                if digest.hexdigest() != info['sha']:
                    raise Problem('Файл изменился во время обработки. Повторите загрузку.', 409)
            os.replace(tmp, dest)
        finally:
            tmp.unlink(missing_ok=True)
    ident=db.execute("""INSERT INTO reports(task,version,rev,sha,payload,uid,created)
      VALUES(?,?,?,?,?,?,?)""", (info['task'], info['version'], revision, info['sha'],
      json.dumps(info, ensure_ascii=False), uid, int(time.time()))).lastrowid
    if revision>1:
        carry_dismissals(db,info,revision,ident,dest)
    from . import quality
    quality.published(db,info['task'],info['release'])
    return ident


def carry_dismissals(db,info,revision,ident,dest):
    """An unrelated edit of the same report must not restore a rejected bug."""
    from .mdreports import read
    old=db.execute('SELECT id,sha,payload FROM reports WHERE task=? AND version=? AND rev=?',
                   (info['task'],info['version'],revision-1)).fetchone()
    if not old or json.loads(old['payload']).get('release')!=info.get('release'):
        return
    rows=db.execute('SELECT item,uid,created FROM dismissed_issues WHERE report=?',(old['id'],)).fetchall()
    if not rows:
        return
    issues=read(location(old['sha']))['issues']
    def identity(bug):
        return str(bug['id']),bug.get('title'),bug.get('criterion')
    prior={identity(issues[row['item']-1]):row for row in rows}
    for n,bug in enumerate(read(dest)['issues'],1):
        match=prior.get(identity(bug))
        if match and not bug.get('technical') and not bug.get('incidental'):
            db.execute('INSERT INTO dismissed_issues VALUES(?,?,?,?)',(ident,n,match['uid'],match['created']))
