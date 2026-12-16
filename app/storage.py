import hashlib
import json
import os
import secrets
import shutil
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from .reports import NAME, extract

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("QA_DATA", ROOT / "data")).resolve()
FILES = DATA / 'files'
TEMP = DATA / 'inbox'
ROLES = ('viewer', 'tester', 'admin')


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


def init():
    for p in (DATA, FILES, TEMP):
        p.mkdir(parents=True, exist_ok=True)
    with database() as db:
        db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS users(
          id INTEGER PRIMARY KEY, name TEXT NOT NULL, login TEXT UNIQUE COLLATE NOCASE,
          role TEXT NOT NULL, secret TEXT, active INTEGER DEFAULT 1);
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
        CREATE TABLE IF NOT EXISTS reports(
          id INTEGER PRIMARY KEY, task TEXT NOT NULL, version INTEGER NOT NULL, rev INTEGER NOT NULL,
          sha TEXT NOT NULL UNIQUE, payload TEXT NOT NULL, uid INTEGER REFERENCES users(id),
          created INTEGER NOT NULL, UNIQUE(task,version,rev));
        CREATE TABLE IF NOT EXISTS pending(
          token TEXT PRIMARY KEY, uid INTEGER, created INTEGER, payload TEXT, previous INTEGER);
        CREATE TABLE IF NOT EXISTS dismissed_issues(
          report INTEGER NOT NULL REFERENCES reports(id), item INTEGER NOT NULL,
          uid INTEGER NOT NULL REFERENCES users(id), created INTEGER NOT NULL, PRIMARY KEY(report,item));
        CREATE TABLE IF NOT EXISTS report_inbox(
          id INTEGER PRIMARY KEY, uid INTEGER NOT NULL REFERENCES users(id), fingerprint TEXT NOT NULL,
          title TEXT NOT NULL, keywords TEXT NOT NULL, task TEXT, tag TEXT, body TEXT, created INTEGER NOT NULL,
          report INTEGER REFERENCES reports(id), reviewer INTEGER REFERENCES users(id),
          UNIQUE(uid,fingerprint));
        CREATE TABLE IF NOT EXISTS inbox_receipts(
          uid INTEGER NOT NULL REFERENCES users(id), token TEXT NOT NULL,
          entry INTEGER NOT NULL REFERENCES report_inbox(id), PRIMARY KEY(uid,token));
        CREATE INDEX IF NOT EXISTS pending_inbox_by_owner ON report_inbox(uid) WHERE report IS NULL;
        CREATE TABLE IF NOT EXISTS releases(
          id INTEGER PRIMARY KEY, tag TEXT NOT NULL, status TEXT NOT NULL, items TEXT NOT NULL, synced INTEGER NOT NULL,
          error TEXT NOT NULL DEFAULT '');
        CREATE TABLE IF NOT EXISTS preferences(
          uid INTEGER PRIMARY KEY REFERENCES users(id), pinned INTEGER REFERENCES releases(id),
          compact INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS regression_docs(
          rid INTEGER NOT NULL REFERENCES releases(id), kind TEXT NOT NULL,
          rev INTEGER NOT NULL, body TEXT NOT NULL, source TEXT NOT NULL,
          plan TEXT NOT NULL, summary TEXT NOT NULL, uid INTEGER NOT NULL REFERENCES users(id),
          created INTEGER NOT NULL, PRIMARY KEY(rid,kind,rev));
        """)
        cleanup(db)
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
    item.pop('scripts', None)
    item.pop('sha', None)
    return dict(**item, id=row['id'], rev=row['rev'], created=row['created'],
                author=row['name'] or 'Импорт', uid=row['uid'])


def dismissed(db,report):
    return tuple(r[0] for r in db.execute('SELECT item FROM dismissed_issues WHERE report=? ORDER BY item',(report,)))


def catalog(db, task=None):
    sql = """SELECT r.*,u.name FROM reports r LEFT JOIN users u ON r.uid=u.id"""
    args = ()
    if task is not None:
        sql += ' WHERE r.task=?'
        args = (task,)
    sql += ' ORDER BY r.task, r.version DESC, r.rev DESC'
    groups = {}
    hidden={}
    for ident,index in db.execute('SELECT report,item FROM dismissed_issues ORDER BY report,item'):
        hidden.setdefault(ident,[]).append(index)
    for row in db.execute(sql, args):
        item = metadata(row)
        if row['id'] in hidden:
            item['dismissed']=hidden[row['id']]
            item['bugs']=max(0,item.get('bugs',0)-len(item['dismissed']))
        key = item['task']
        if key not in groups:
            groups[key] = {**item, 'history': []}
        groups[key]['history'].append(item)
    return sorted(groups.values(), key=lambda m: (m.get('day', ''), m['task']), reverse=True)


def location(sha):
    return FILES / (sha+'.html')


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


def publish(db, src, info, uid=None, revision=1, created=None):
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
      json.dumps(info, ensure_ascii=False), uid, created or int(time.time()))).lastrowid
    if revision>1:
        carry_dismissals(db,info,revision,ident,dest)
    return ident


def carry_dismissals(db,info,revision,ident,dest):
    """An unrelated edit of the same report must not restore a rejected bug."""
    from .mdreports import registry
    old=db.execute('SELECT id,sha,payload FROM reports WHERE task=? AND version=? AND rev=?',
                   (info['task'],info['version'],revision-1)).fetchone()
    if not old or json.loads(old['payload']).get('release')!=info.get('release'):
        return
    rows=db.execute('SELECT item,uid,created FROM dismissed_issues WHERE report=?',(old['id'],)).fetchall()
    if not rows:
        return
    issues=registry(location(old['sha']))['issues']
    def identity(bug):
        return str(bug['id']),bug.get('title'),bug.get('criterion')
    prior={identity(issues[row['item']-1]):row for row in rows}
    for n,bug in enumerate(registry(dest)['issues'],1):
        match=prior.get(identity(bug))
        if match and not bug.get('technical') and not bug.get('incidental'):
            db.execute('INSERT INTO dismissed_issues VALUES(?,?,?,?)',(ident,n,match['uid'],match['created']))


def import_cases(index):
    """Import regression cases, resolving only confirmed task/release associations."""
    releases = DATA / 'release-map.json'
    confirmed = {}
    if releases.is_file():
        for name, group in json.loads(releases.read_text('utf-8-sig')).items():
            for task in group['tasks']:
                key = str(task)
                if key in confirmed:
                    raise Problem(f'У задачи {key} несколько привязок в release-map.json.')
                confirmed[key] = (name, group.get('aliases', []))
    data = json.loads(index.read_text('utf-8-sig'))
    fields = ('id','title','task','taskTitle','kind','pre','actions','expected','smoke','platforms')
    cases = []
    for row in data['cases']:
        release = str(row['release']).strip() if row.get('release') is not None else ''
        entry = confirmed.get(str(row['task']))
        if entry and (not release or release in entry[1]):
            release = entry[0]
        cases.append({**{k: row.get(k) for k in fields}, 'release': release or None})
    tmp = TEMP / (secrets.token_hex(20)+'.part')
    try:
        tmp.write_text(json.dumps(cases, ensure_ascii=False), 'utf8')
        os.replace(tmp, DATA / 'cases.json')
    finally:
        tmp.unlink(missing_ok=True)


def import_local(source):
    base = source / 'Отчёты'
    if not base.is_dir():
        raise Problem('Папка отчётов не найдена.')
    added = 0
    for folder in sorted(base.iterdir()):
        if not folder.is_dir() or ' — ' not in folder.name:
            continue
        for here in (folder, folder / 'Материалы'):
            for path in sorted(here.glob('*-Report-v*.html')):
                match = NAME.fullmatch(path.name)
                if not match or match[1] != folder.name.split(' — ')[0] or path.is_symlink():
                    continue
                with database() as db:
                    if db.execute('SELECT 1 FROM reports WHERE task=? AND version=?',
                                  (match[1], int(match[2]))).fetchone():
                        continue
                    info = extract(path, path.name, archive=here != folder)
                    publish(db, path, info, created=int(path.stat().st_mtime))
                    added += 1
    index = source / 'regression' / 'index.json'
    if index.is_file():
        import_cases(index)
    return added
