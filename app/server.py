import json
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
from collections import deque
from hashlib import sha256
from http.cookies import SimpleCookie
from http import HTTPStatus
from urllib.parse import parse_qs, urlsplit, unquote
from wsgiref.util import FileWrapper

from .storage import (ROOT, TEMP, ROLES, TEST_ROLES, database, public_user, matches, password, plan,
                      latest, publish, cleanup, catalog, location, Problem)
from .mdreports import TASK
from . import attachments, media, kitmaterials, kitresume
from . import board, planfix, mdreports as md, regression, storage, compact, inbox, quality, taskbook, follows, taskcontext

WEB = ROOT / 'web'
PORT = int(os.getenv('QA_PORT', '8180'))
EXTERNAL = os.getenv('QA_ORIGIN', '').rstrip('/')
ORIGIN = EXTERNAL or f'http://127.0.0.1:{PORT}'
ALT_ORIGIN = os.getenv('QA_ALT_ORIGIN', '').rstrip('/') if EXTERNAL else ''
PLANFIX = os.getenv('QA_PLANFIX_ORIGIN', '').rstrip('/')
LINK_BASE = os.getenv('QA_LINK_BASE', '').rstrip('/') if EXTERNAL else ''
REVISION = os.getenv('QA_REVISION', 'local')
AUTH_COOKIE = '__Host-ygqa' if EXTERNAL else 'ygqa'
LIVE_PORT = 18180 if EXTERNAL else (PORT+10000 if PORT<55536 else PORT-10000)
PUBLIC = {'/task.js', '/testrequest.js', '/attachments.js', '/ui.js', '/ui.css', '/brand.svg', '/board.js','/board.css','/markdown.js','/markdown.css',
          '/quality.js','/quality.css','/taskbook.js','/taskbook.css'}
MARKDOWN = 'text/markdown; charset=utf-8'
PLAIN = 'text/plain; charset=utf-8'
attempts = deque()
guard = threading.Lock()
upload_slot = threading.BoundedSemaphore(1)
APP_CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; "
           "frame-ancestors 'none'; base-uri 'none'; form-action 'self'; connect-src 'self'")
APP_CSP += (' '+' '.join('wss://'+urlsplit(o).netloc for o in (ORIGIN,ALT_ORIGIN) if o)
            if EXTERNAL else f' ws://127.0.0.1:{LIVE_PORT}')
log = logging.getLogger('ygqa')


def check_origin():
    if PLANFIX and not re.fullmatch(r'https://[a-zA-Z0-9.-]+', PLANFIX):
        raise SystemExit('Invalid QA_PLANFIX_ORIGIN')
    if LINK_BASE and not re.fullmatch(r'https://[a-zA-Z0-9.-]+(?:/[a-zA-Z0-9_.-]+)*', LINK_BASE):
        raise SystemExit('Invalid QA_LINK_BASE')
    if not EXTERNAL:
        return
    if not re.fullmatch(r'https://[A-Za-z0-9.-]+(:[0-9]+)?', EXTERNAL):
        raise SystemExit('QA_ORIGIN must be an HTTPS origin.')
    if ALT_ORIGIN and ALT_ORIGIN != 'https://' + urlsplit(EXTERNAL).hostname:
        raise SystemExit('QA_ALT_ORIGIN must use HTTPS on the same host at port 443.')
    with database() as db:
        if not db.execute('SELECT secret FROM users WHERE id=1').fetchone()[0]:
            raise SystemExit('Set the owner password on localhost before enabling QA_ORIGIN.')


def check_role(user, *roles):
    if user['role'] not in roles:
        raise Problem('Недостаточно прав для этого действия.', 403)


def uid_key(token):
    return sha256(token.encode()).hexdigest()


def start_pair(db,args,origin):
    digest=args.get('digest')
    if not isinstance(digest,str) or not re.fullmatch('[a-f0-9]{64}',digest):
        raise Problem('Нужен SHA-256 одноразового ключа устройства.')
    db.execute('BEGIN IMMEDIATE')
    now=int(time.time())
    db.execute('DELETE FROM codex_pending WHERE expires<=?',(now,))
    if db.execute('SELECT COUNT(*) FROM codex_pending').fetchone()[0]>=128:
        raise Problem('Слишком много запросов подключения. Повторите позже.',429)
    request=secrets.token_urlsafe(24)
    code=secrets.token_hex(4).upper()
    try:
        db.execute('INSERT INTO codex_pending VALUES(?,?,?,?)',(request,digest,code,now+180))
    except sqlite3.IntegrityError:
        raise Problem('Для каждой попытки нужен новый ключ.',409) from None
    return dict(url=origin+'/#codex='+request,code=code,expiresIn=180,interval=3)


def pair_device(db,user,args):
    action=args.get('action')
    if action=='disconnect':
        if type(args.get('id'))!=int or not db.execute(
                'DELETE FROM codex_devices WHERE uid=? AND id=?',(user['id'],args['id'])).rowcount:
            raise Problem('Устройство не найдено.',404)
        return {'ok':True}
    request=args.get('request')
    if not isinstance(request,str) or not re.fullmatch('[A-Za-z0-9_-]{32}',request):
        raise Problem('Некорректная ссылка подключения.')
    now=int(time.time())
    pending=db.execute('SELECT * FROM codex_pending WHERE request=? AND expires>?',(request,now)).fetchone()
    if not pending:
        raise Problem('Ссылка уже использована или истекла. Запустите подключение в QA Kit ещё раз.',410)
    if action=='inspect':
        return dict(code=pending['code'],expires=pending['expires'])
    db.execute('DELETE FROM codex_pending WHERE request=?',(request,))
    if action=='approve':
        if args.get('code')!=pending['code']:
            raise Problem('Код подключения изменился.',409)
        if db.execute('SELECT 1 FROM codex_keys WHERE digest=? UNION ALL SELECT 1 FROM codex_devices WHERE digest=?',
                      (pending['digest'],pending['digest'])).fetchone():
            raise Problem('Ключ уже используется. Начните новое подключение.',409)
        db.execute('INSERT INTO codex_devices(uid,digest,code,created) VALUES(?,?,?,?)',
                   (user['id'],pending['digest'],pending['code'],now))
    return {'ok':True}


def codex_key(db,user,args):
    check_role(user,*TEST_ROLES)
    if not user['secret']:
        raise Problem('Сначала задайте пароль учётной записи.',403)
    if args.get('action') in ('inspect','approve','decline','disconnect'):
        return pair_device(db,user,args)
    if args.get('action')=='revoke':
        db.execute('DELETE FROM codex_keys WHERE uid=?',(user['id'],))
        return {'ok':True}
    if args.get('action')!='create':
        raise Problem('Выберите создание или отзыв ключа.')
    token='codex_'+secrets.token_urlsafe(32)
    created=int(time.time())
    try:
        db.execute('INSERT INTO codex_keys VALUES(?,?,?)',(user['id'],uid_key(token),created))
    except sqlite3.IntegrityError:
        raise Problem('Ключ уже создан. Для замены сначала отзовите его.',409) from None
    return dict(token=token,created=created)


def codex_user(db,token):
    if re.fullmatch(r'codex_[A-Za-z0-9_-]{43}',token):
        row=db.execute("""SELECT u.id FROM (SELECT digest,uid FROM codex_keys UNION ALL
                          SELECT digest,uid FROM codex_devices) k JOIN users u ON u.id=k.uid
                          WHERE k.digest=? AND u.active=1 AND u.role IN ('tester','admin')""",
                       (uid_key(token),)).fetchone()
        if row:
            # A document key never grants administrative privileges.
            return dict(id=row['id'],role='tester')
    raise Problem('Ключ Codex недействителен или отозван.',401)


def validate_login(value):
    if not isinstance(value, str) or not re.fullmatch('[a-zA-Z0-9._-]{2,40}', value):
        raise Problem('Для логина используйте от 2 до 40 латинских букв, цифры, точку, дефис или подчёркивание.')
    return value.lower()


def edit_users(db, user, args):
    check_role(user, 'admin')
    if not db.execute('SELECT secret FROM users WHERE id=1').fetchone()[0]:
        raise Problem('Сначала задайте пароль владельца в настройках.')
    role = args.get('role')
    if role not in ROLES:
        raise Problem('Выберите роль.')
    if 'id' in args:
        target = args['id']
        if type(target) is not int or target in (1, user['id']):
            raise Problem('Нельзя изменить эту учётную запись.', 403)
        active = args.get('active')
        if active is not None and type(active) is not bool:
            raise Problem('Некорректный статус пользователя.')
        result = db.execute('UPDATE users SET active=COALESCE(?,active), role=? WHERE id=?',
                            (active, role, target))
        if not result.rowcount:
            raise Problem('Пользователь не найден.', 404)
        if args.get('password'):
            db.execute('UPDATE users SET secret=? WHERE id=?', (password(args['password']), target))
        db.execute('DELETE FROM sessions WHERE uid=?', (target,))
        if args.get('password') or role=='viewer' or active is False:
            db.execute('DELETE FROM codex_keys WHERE uid=?',(target,))
        if role=='viewer' or active is False:
            follows.unlink(db,target)
        if role != 'admin' or active is False:
            db.execute('DELETE FROM invitations WHERE issuer=?', (target,))
    else:
        name = args.get('name')
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60:
            raise Problem('Укажите имя длиной до 60 символов.')
        login = validate_login(args.get('login'))
        if db.execute('SELECT 1 FROM invitations WHERE login=? AND expires>?', (login,time.time())).fetchone():
            raise Problem('Для этого логина уже есть приглашение.', 409)
        try:
            db.execute('INSERT INTO users(login,name,role,secret) VALUES(?,?,?,?)',
                       (login, name.strip(), role, password(args.get('password'))))
        except sqlite3.IntegrityError:
            raise Problem('Такой логин уже используется.', 409)
    return {'ok': True}


def delete_user(db, user, args):
    check_role(user,'admin')
    target=args.get('id')
    if type(target) is not int or not 0 < target < 2**63 or target in (1,user['id']):
        raise Problem('Нельзя удалить владельца или собственную учётную запись.',403)
    if args.get('confirmed') is not True:
        raise Problem('Подтвердите удаление пользователя.')
    row=db.execute('SELECT login FROM users WHERE id=?',(target,)).fetchone()
    if not row:
        raise Problem('Пользователь уже удалён.',404)
    if row['login']!=args.get('login'):
        raise Problem('Данные пользователя изменились. Обновите список.',409)
    uploads=[TEMP/(r[0]+'.part') for r in db.execute('SELECT token FROM pending WHERE uid=?',(target,))]
    for table in ('sessions','codex_keys','codex_devices','preferences','inbox_receipts','pending'):
        db.execute(f'DELETE FROM {table} WHERE uid=?',(target,))
    db.execute('DELETE FROM invitations WHERE issuer=?',(target,))
    db.execute('DELETE FROM users WHERE id=?',(target,))
    # Keep only a byline when a contribution still refers to it. Unassigned
    # submissions remain in the admin queue and cannot be claimed by a new login.
    db.execute('''DELETE FROM authors WHERE id=:uid
                  AND NOT EXISTS (SELECT 1 FROM reports WHERE uid=:uid)
                  AND NOT EXISTS (SELECT 1 FROM regression_docs WHERE uid=:uid)
                  AND NOT EXISTS (SELECT 1 FROM dismissed_issues WHERE uid=:uid)
                  AND NOT EXISTS (SELECT 1 FROM report_inbox WHERE uid=:uid OR reviewer=:uid)''',dict(uid=target))
    db.commit()
    for path in uploads:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            log.warning('Temporary upload cleanup deferred until next startup')
    return {'ok':True}


def invitations(db, user, args=None, origin=ORIGIN):
    check_role(user, 'admin')
    if args is None:
        return [dict(row) for row in db.execute(
            'SELECT id,name,login,role,expires FROM invitations WHERE expires>? ORDER BY expires DESC',
            (time.time(),))]
    if not user['secret']:
        raise Problem('Сначала задайте пароль владельца.')
    if 'revoke' in args:
        if type(args['revoke']) is not int:
            raise Problem('Неизвестное приглашение.')
        db.execute('DELETE FROM invitations WHERE id=?',(args['revoke'],))
        return {'ok':True}
    name, role = args.get('name'), args.get('role')
    if role not in ROLES or not isinstance(name, str) or not 1 <= len(name.strip()) <= 60:
        raise Problem('Проверьте имя и роль.')
    login = validate_login(args.get('login'))
    cleanup(db)
    if db.execute('SELECT 1 FROM users WHERE login=? UNION ALL SELECT 1 FROM invitations WHERE login=?',
                  (login, login)).fetchone():
        raise Problem('Логин уже занят или приглашение создано.',409)
    token = secrets.token_urlsafe(32)
    db.execute('INSERT INTO invitations(key,login,name,role,issuer,expires) VALUES(?,?,?,?,?,?)',
               (uid_key(token), login, name.strip(), role, user['id'], int(time.time())+86400))
    return {'url': origin+'/#join='+token}


def redeem(db, args):
    token = args.get('token')
    if not isinstance(token, str) or len(token) != 43:
        raise Problem('Ссылка недействительна.',410)
    db.execute('BEGIN IMMEDIATE')
    row = db.execute('SELECT * FROM invitations WHERE key=? AND expires>?', (uid_key(token),time.time())).fetchone()
    if row is None:
        raise Problem('Ссылка истекла, отозвана или уже использована.',410)
    if 'password' not in args:
        return {k:row[k] for k in ('login','name','role')}
    secret = password(args['password'])
    uid = db.execute('INSERT INTO users(login,name,role,secret) VALUES(?,?,?,?)',
                     (row['login'], row['name'], row['role'], secret)).lastrowid
    db.execute('DELETE FROM invitations WHERE id=?', (row['id'],))
    return {'id':uid}


def preview(db, user, env, lock):
    check_role(user,*TEST_ROLES)
    length = int(env.get('CONTENT_LENGTH') or 0)
    if not 1 <= length <= md.LIMIT:
        raise Problem('Поддерживаются Markdown-файлы до 2 МиБ.', 413)
    filename = unquote(env.get('HTTP_X_REPORT_NAME', ''))
    if not filename.lower().endswith('.md'):
        raise Problem('Загрузите отчёт в формате .md.')
    token = secrets.token_hex(24)
    temp = TEMP / (token+'.part')
    if not upload_slot.acquire(blocking=False):
        raise Problem('Сейчас идёт другая загрузка. Повторите чуть позже.', 429)
    try:
        with temp.open('xb') as f:
            while length:
                block = env['wsgi.input'].read(min(length, 131072))
                if not block:
                    raise Problem('Загрузка прервалась.')
                f.write(block)
                length -= len(block)
        info = md.extract(temp.read_bytes())
        lock()
        cleanup(db)
        action, prev = plan(db, info, user)
        if action == 'duplicate':
            temp.unlink()
        else:
            if db.execute('SELECT count(*) FROM pending WHERE uid=?', (user['id'],)).fetchone()[0] >= 4:
                raise Problem('Есть незавершённые загрузки. Закройте их или подождите до 30 минут.', 429)
            db.execute('INSERT INTO pending VALUES(?,?,?,?,?)',
                       (token, user['id'], int(time.time()), json.dumps(info), prev))
        return dict(action=action, token=token, **{k:v for k,v in info.items() if k!='sha'})
    except Exception:
        temp.unlink(missing_ok=True)
        raise
    finally:
        upload_slot.release()


def finish(db, user, args, cancel=False):
    check_role(user,*TEST_ROLES)
    token = args.get('token')
    if not isinstance(token, str) or not re.fullmatch('[a-f0-9]{48}', token):
        raise Problem('Неизвестная загрузка.')
    row = db.execute('SELECT * FROM pending WHERE token=? AND uid=?', (token, user['id'])).fetchone()
    if not row or row['created'] < time.time()-1800:
        raise Problem('Загрузка истекла. Снова выберите файл.', 410)
    src = TEMP / (token+'.part')
    info = json.loads(row['payload'])
    if not cancel:
        action, previous = plan(db, info, user)
        if row['previous'] != previous or action != args.get('action') or action == 'duplicate':
            raise Problem('Другая публикация уже изменила отчёт. Снова выберите файл.', 409)
        if action == 'retest' and args.get('confirmed') is not True:
            raise Problem('Подтвердите завершённый ретест.')
        rev = latest(db, info['task'])['rev']+1 if action == 'revision' else 1
        publish(db, src, info, user['id'], rev)
    db.execute('DELETE FROM pending WHERE token=?', (token,))
    db.commit()
    src.unlink(missing_ok=True)
    return {'ok': True}


def report_etag(db,row):
    hidden=storage.dismissed(db,row['id'])
    suffix='-'+uid_key(str(hidden))[:16] if hidden else ''
    return f'"report-{row["id"]}{suffix}"'


def new_report(db,user,task,raw,confirmed,match=None,create=None,*,lock=None):
    info=md.extract(raw,task)
    if lock:
        lock()
    if not db.in_transaction:
        db.execute('BEGIN IMMEDIATE')
    current=latest(db,task)
    if (match is not None and (not current or match!=report_etag(db,current))) or (
            create is not None and (create!='*' or current)):
        raise Problem('Отчёт уже изменился. Получите последнюю редакцию и сверьте изменения.',409)
    action,previous=plan(db,info,user)
    if action=='duplicate':
        row=db.execute('SELECT version,rev FROM reports WHERE id=?',(previous,)).fetchone()
        return dict(id=previous,action=action,version=row['version'],rev=row['rev'])
    if action=='retest' and not confirmed:
        raise Problem('Подтвердите ретест заголовком X-QA-Retest: 1.',409)
    rev=current['rev']+1 if action=='revision' else 1
    src=TEMP/(secrets.token_hex(24)+'.part')
    try:
        src.write_bytes(raw)
        ident=publish(db,src,info,user['id'],rev)
    finally:
        src.unlink(missing_ok=True)
    return dict(id=ident,action=action,version=info['version'],rev=rev)


def cases(db):
    seen=set()
    items=[]
    for group in catalog(db):
        for r in group['history']:
            pair=(r['task'],r.get('release'))
            if pair in seen:
                continue
            file=location(db.execute('SELECT sha FROM reports WHERE id=?',(r['id'],)).fetchone()[0])
            if not file.is_file():
                continue
            seen.add(pair)
            for c in md.read(file)['checks']:
                items.append(dict(id=c['id'],title=c['name'],task=r['task'],taskTitle=r['title'],
                                  kind='Проверка',pre='\n'.join(filter(None,[c['role'],c['precondition']])),
                                  actions=c['actions'],expected=c['expected'],smoke=c['smoke'],
                                  platforms=list(c['cells']),release=r['release']))
    return items


class Request:
    def __init__(self, env, start):
        self.env, self.start = env, start
        self.path = env['PATH_INFO']
        self.headers = [('X-Content-Type-Options', 'nosniff'), ('Referrer-Policy','no-referrer'),
                        ('Cache-Control','private, no-store'), ('Cross-Origin-Resource-Policy','same-origin')]
        self.post = env['REQUEST_METHOD'] == 'POST'
        jar = SimpleCookie()
        jar.load(env.get('HTTP_COOKIE', ''))
        self.key = uid_key(jar[AUTH_COOKIE].value if AUTH_COOKIE in jar else '')

    def respond(self, data, status=200, mime=None):
        if mime is None:
            data = json.dumps(data, ensure_ascii=False).encode()
            mime = 'application/json; charset=utf-8'
        self.headers.extend([('Content-Type',mime),('Content-Security-Policy',APP_CSP)])
        if isinstance(data, bytes):
            self.headers.append(('Content-Length', str(len(data))))
            body = [data]
        else:
            self.headers.append(('Content-Length', str(data.stat().st_size)))
            body = FileWrapper(data.open('rb'), 65536)
        self.start(f'{status} {HTTPStatus(status).phrase}', self.headers)
        return body

    def body(self,limit=16384):
        size = int(self.env.get('CONTENT_LENGTH') or 0)
        if not 0 <= size <= limit:
            raise Problem('Слишком большой запрос.', 413)
        try:
            obj = json.loads(self.env['wsgi.input'].read(size) or b'{}')
            if isinstance(obj, dict):
                return obj
        except (ValueError, RecursionError):
            pass
        raise Problem('Неверный формат запроса.')

    def read_md(self):
        if self.env.get('CONTENT_TYPE','').split(';')[0].strip().lower() not in ('text/markdown','text/plain'):
            raise Problem('Ожидается Content-Type text/markdown или text/plain.',415)
        size=int(self.env.get('CONTENT_LENGTH') or 0)
        if not 0<size<=md.LIMIT:
            raise Problem('Нужен непустой Markdown до 2 МиБ.',413)
        raw=self.env['wsgi.input'].read(size)
        if len(raw)!=size:
            raise Problem('Загрузка прервалась.')
        return raw

    def send_md(self,text):
        formats=parse_qs(self.env.get('QUERY_STRING',''),keep_blank_values=True).get('format')
        if formats is None:
            plain=self.env.get('HTTP_ACCEPT','').split(',',1)[0].split(';',1)[0].strip().lower()=='text/plain'
        elif formats in (['text'],['md']):
            plain=formats==['text']
        else:
            raise Problem('Укажите один формат документа, text или md.')
        self.headers.extend([('Vary','Accept'),('Content-Disposition','inline')])
        return self.respond(text.encode(),mime=PLAIN if plain else MARKDOWN)

    def document(self,db,user,match):
        rid,kind=int(match[1]),match[2]
        if self.post or kind=='generated':
            check_role(user,*TEST_ROLES)
        if self.post:
            raw=self.read_md()
            self.lock_upload(db,user)
        else:
            db.execute('BEGIN')
        data,evidence=board.document(db,rid)
        if self.post:
            return self.respond(regression.access(db,data,kind,raw,user,self.env.get('HTTP_IF_MATCH'),evidence=evidence))
        text,etag,stale=regression.access(db,data,kind,user=user,evidence=evidence)
        self.headers.extend([('ETag',etag),('X-Plan-Stale',str(int(stale)))])
        return self.send_md(text)

    def login(self, db, args):
        login = validate_login(args.get('login'))
        with guard:
            while attempts and attempts[0] < time.time()-60:
                attempts.popleft()
            if len(attempts) >= 15:
                raise Problem('Много попыток входа. Подождите минуту.', 429)
            attempts.append(time.time())
        row = db.execute('SELECT * FROM users WHERE login=? AND active=1', (login,)).fetchone()
        if not row or not matches(args.get('password'), row['secret']):
            raise Problem('Неверный логин или пароль.', 401)
        db.execute('BEGIN IMMEDIATE')
        row=db.execute('SELECT * FROM users WHERE id=? AND active=1 AND secret=?',
                       (row['id'],row['secret'])).fetchone()
        if not row:
            raise Problem('Учётная запись изменилась. Войдите снова.',401)
        self.new_session(db, row['id'])
        return public_user(row)

    def new_session(self, db, uid=None):
        db.execute('DELETE FROM sessions WHERE key=? OR expires<=?', (self.key, int(time.time())))
        key = secrets.token_urlsafe(32) if uid else ''
        ttl = 43200 if uid else 0
        if uid:
            db.execute('INSERT INTO sessions VALUES(?,?,?)', (uid_key(key),uid,int(time.time())+ttl))
        self.headers.append(('Set-Cookie',f'{AUTH_COOKIE}={key}; Path=/; HttpOnly; SameSite=Lax; Max-Age={ttl}'
                             + ('; Secure' if EXTERNAL else '')))

    def session_user(self,db):
        env=self.env
        user = db.execute('''SELECT u.* FROM sessions s JOIN users u ON u.id=s.uid
                              WHERE s.key=? AND s.expires>? AND u.active=1''',
                          (self.key,time.time())).fetchone()
        local_setup = (not EXTERNAL and env.get('REMOTE_ADDR') == '127.0.0.1' and
                       not any(env.get(h) for h in ('HTTP_FORWARDED','HTTP_X_FORWARDED_FOR','HTTP_X_REAL_IP'))
                       and not db.execute('SELECT secret FROM users WHERE id=1').fetchone()[0])
        if not user and local_setup:
            user = db.execute('SELECT * FROM users WHERE id=1').fetchone()
        if not user:
            raise Problem('Войдите в сервис.', 401)
        return user,local_setup

    def staged_write(self):
        return self.path=='/api/preview' or self.path.startswith(('/api/releases/','/api/reports/'))

    def lock_upload(self,db,user):
        """Check the original credential again after reading a potentially large body."""
        db.execute('BEGIN IMMEDIATE')
        token=self.env.get('HTTP_X_QA_CODEX')
        current=codex_user(db,token) if token is not None else self.session_user(db)[0]
        if current['id']!=user['id'] or current['role']!=user['role']:
            raise Problem('Права пользователя изменились. Повторите загрузку.',403)
        check_role(current,*TEST_ROLES)

    def account(self,db,user,local_setup):
        env=self.env
        can_test=user['role'] in TEST_ROLES
        db.execute('BEGIN')
        stamp=db.execute('SELECT stamp FROM directory_stamp').fetchone()[0]
        directory=None if env.get('HTTP_X_QA_DIRECTORY')==stamp else board.releases(db)
        socket_url='/api/taskbook/ws' if EXTERNAL else f'ws://127.0.0.1:{LIVE_PORT}/api/taskbook/ws'
        key=db.execute('SELECT created FROM codex_keys WHERE uid=?',(user['id'],)).fetchone()
        devices=[dict(d) for d in db.execute(
            'SELECT id,code,created FROM codex_devices WHERE uid=? ORDER BY id DESC',(user['id'],))]
        return self.respond(dict(user=public_user(user),canTest=can_test,setup=local_setup,external=bool(EXTERNAL),
                                 codexDevices=devices,releaseIntervalMinutes=planfix.INTERVAL//60 if planfix.auto_enabled() else None,
                                 inboxCount=inbox.pending(db,user,count=True),
                                 unread=taskbook.unread(db,user['id']) if can_test else 0,
                                 autoFollow=follows.profile(db,user['id']) if can_test else None,
                                 taskbookSocket=socket_url if can_test else None,
                                 codexCreated=key[0] if key else None,
                                 planfix=PLANFIX,linkBase=LINK_BASE,connected=planfix.enabled(),
                                 preferences=board.preferences(db,user['id']),releases=directory,directoryStamp=stamp,
                                 sync=planfix.progress(),
                                 sources=planfix.configured() if user['role']=='admin' else []))

    def dashboard(self,db,user):
        check_role(user,*TEST_ROLES)
        path,env=self.path,self.env
        if self.post:
            args=self.body()
            if path == '/api/taskbook/sync':
                return self.respond(planfix.request_book(db,user),202)
            if path == '/api/taskbook/subscription':
                return self.respond(taskbook.subscribe(db,user['id'],args))
            if path == '/api/taskbook/read':
                return self.respond(taskbook.mark(db,user['id'],args))
        else:
            if path == '/api/taskbook/sync':
                return self.respond(planfix.book_progress(user['id']))
            if path == '/api/taskbook/unread':
                return self.respond(dict(unread=taskbook.unread(db,user['id'])))
            if path == '/api/taskbook':
                db.execute('BEGIN')
                return self.respond(taskbook.page(db,user['id'],parse_qs(env.get('QUERY_STRING',''))))
        raise Problem('Страница не найдена.',404)

    def route(self):
        env, path = self.env, self.path
        host = env.get('HTTP_HOST','').lower()
        origin = ALT_ORIGIN if ALT_ORIGIN and host == urlsplit(ALT_ORIGIN).netloc.lower() else ORIGIN
        if host != urlsplit(origin).netloc.lower():
            raise Problem('Откройте сервис по настроенному адресу.', 403)
        if env['REQUEST_METHOD'] not in ('GET', 'POST'):
            raise Problem('Метод не поддерживается.', 405)
        token=env.get('HTTP_X_QA_CODEX')
        if token is not None:
            if env.get('HTTP_ORIGIN') not in (None,origin):
                raise Problem('Отклонён запрос с другого сайта.',403)
            with database() as db:
                if self.post and not self.staged_write():
                    db.execute('BEGIN IMMEDIATE')
                user=codex_user(db,token)
                retest=kitresume.ROUTE.fullmatch(path)
                if retest:
                    return kitresume.resume(self,db,user['id'],*retest.groups())
                materials=kitmaterials.ROUTE.fullmatch(path)
                if materials:
                    return kitmaterials.serve(self,db,user['id'],*materials.groups())
                return self.documents(db,user)
        if path.startswith('/api/kit/'):
            raise Problem('Подключите QA Kit к своему аккаунту QA Hub.',401)
        if self.post and path=='/api/codex/pair':
            if (env.get('HTTP_X_QA_PAIR')!='1' or env.get('HTTP_ORIGIN') or env.get('HTTP_COOKIE') or
                    env.get('CONTENT_TYPE','').split(';')[0].strip()!='application/json'):
                raise Problem('Начните подключение из QA Kit.',403)
            with database() as db:
                return self.respond(start_pair(db,self.body(),origin))
        if self.post and (env.get('HTTP_ORIGIN') != origin or env.get('HTTP_X_QA') != '1'):
            raise Problem('Отклонён запрос с другого сайта.', 403)
        if not self.post:
            if path in PUBLIC or path == '/' or re.fullmatch(rf'/reports/{TASK}(?:/v\d+(?:/r\d+)?)?',path):
                doc = WEB / (path[1:] if path in PUBLIC else 'index.html')
                mime = {'html':'text/html; charset=utf-8', 'css':'text/css', 'js':'text/javascript',
                        'svg':'image/svg+xml'}[doc.suffix[1:]]
                return self.respond(doc, mime=mime)
        with database() as db:
            if not self.post and path == '/healthz':
                db.execute('SELECT id FROM users WHERE id=1').fetchone()
                return self.respond({'revision': REVISION, 'planfixAuto': planfix.auto_enabled()})
            if self.post and path == '/api/join':
                result = redeem(db,self.body())
                if 'id' in result:
                    self.new_session(db,result['id'])
                return self.respond(result)
            if self.post and path == '/api/login':
                return self.respond(self.login(db, self.body()))
            if self.post and path == '/api/logout':
                self.new_session(db)
                return self.respond({'ok':True})
            # Serialize authenticated writes with account deletion. The session
            # and role must still be valid when the write lock is acquired.
            if self.post and not self.staged_write():
                db.execute('BEGIN IMMEDIATE')
            user,local_setup=self.session_user(db)
            can_test=user['role'] in TEST_ROLES
            if path=='/api/taskbook' or path.startswith('/api/taskbook/'):
                return self.dashboard(db,user)
            if path=='/api/inbox' and not self.post:
                inbox.check_actor(user)
                return self.respond(inbox.pending(db,user))
            pending=re.fullmatch(r'/api/inbox/([1-9][0-9]{0,15})',path)
            if pending:
                return self.respond(inbox.review(db,user,int(pending[1]),self.body() if self.post else None,
                                                 new_report,report_etag))
            if path=='/api/releases' or path.startswith(('/api/releases/','/api/reports/')):
                return self.documents(db,user)
            if path=='/api/media/archive' and self.post:
                return attachments.archive(self,db,user,self.body())
            if not self.post and attachments.FILES.fullmatch(path):
                return media.serve_file(self,*attachments.resolve(db,user,path))
            bug = attachments.BUG.fullmatch(path)
            if bug and not self.post:
                check_role(user,*TEST_ROLES)
                if env.get('HTTP_X_QA')!='1':
                    raise Problem('Откройте вложения из задачи в QA Hub.',403)
                if env.get('QUERY_STRING')=='check=1':
                    return self.respond(attachments.presence(db,int(bug[1]),bug[2],bug[3]))
                return self.respond(attachments.load(db,user['id'],int(bug[1]),bug[2],bug[3]))
            asset=re.fullmatch(rf'/api/media/({media.REF})',path)
            if asset and not self.post:
                return media.serve(self,db,user,asset[1])
            view=re.fullmatch(r'/api/report-view/([1-9][0-9]{0,17})',path)
            if view and not self.post:
                row=db.execute('SELECT id,sha FROM reports WHERE id=?',(view[1],)).fetchone()
                if not row or not location(row['sha']).is_file():
                    raise Problem('Отчёт не найден.',404)
                return self.respond(md.presentation(md.render(location(row['sha']),storage.dismissed(db,row['id']))))
            if self.post:
                if path == '/api/preview':
                    return self.respond(preview(db,user,env,lambda:self.lock_upload(db,user)))
                args = self.body()
                request=kitresume.REGISTER.fullmatch(path)
                if request:
                    check_role(user,*TEST_ROLES)
                    return self.respond(kitresume.register(db,user['id'],int(request[1]),request[2],args))
                if path == '/api/codex':
                    return self.respond(codex_key(db,user,args))
                if path == '/api/qa-issue':
                    return self.respond(board.review_issue(db,user,args))
                if path == '/api/profile':
                    if 'autoSubscribe' in args:
                        check_role(user,*TEST_ROLES)
                        follows.preference(db,user['id'],args)
                    return self.respond(board.profile(db,user['id'],args))
                if path == '/api/planfix/accounts':
                    check_role(user,'admin')
                    return self.respond(follows.link(db,args))
                if path == '/api/sync':
                    return self.respond(planfix.request_sync(db,user,args),202)
                if path in ('/api/publish','/api/cancel'):
                    return self.respond(finish(db,user,args,path == '/api/cancel'))
                if path == '/api/password':
                    if not local_setup and not matches(args.get('old'),user['secret']):
                        raise Problem('Неверный текущий пароль.', 403)
                    updated = db.execute('UPDATE users SET secret=? WHERE id=? AND secret IS ?',
                                         (password(args.get('password')),user['id'],user['secret']))
                    if not updated.rowcount:
                        raise Problem('Пароль уже изменён. Обновите страницу.', 409)
                    db.execute('DELETE FROM sessions WHERE uid=?',(user['id'],))
                    db.execute('DELETE FROM codex_keys WHERE uid=?',(user['id'],))
                    self.new_session(db,user['id'])
                    return self.respond({'ok':True})
                if path == '/api/users/delete':
                    return self.respond(delete_user(db,user,args))
                if path == '/api/users':
                    return self.respond(edit_users(db,user,args))
                if path == '/api/invitations':
                    return self.respond(invitations(db,user,args,origin))
            else:
                if path == '/api/me':
                    return self.account(db,user,local_setup)
                if path == '/api/sync':
                    started=parse_qs(env.get('QUERY_STRING','')).get('started',[None])[0]
                    return self.respond(planfix.progress(started))
                m=re.fullmatch(r'/api/quality/([1-9][0-9]{0,9})/state',path)
                if m:
                    state=db.execute('''SELECT seq,error,coalesce(i.qa,0) AS qaSeq
                                        FROM releases r JOIN monitoring m ON m.rid=r.id
                                        LEFT JOIN release_index i ON i.rid=r.id WHERE r.id=?''',(int(m[1]),)).fetchone()
                    if not state:
                        raise Problem('Нет данных релиза.',404)
                    return self.respond(dict(state))
                m=re.fullmatch(r'/api/quality/([1-9][0-9]{0,9})(?:/([1-9][0-9]{0,17}))?',path)
                if m:
                    args=parse_qs(env.get('QUERY_STRING',''))
                    return self.respond(quality.report(db,int(m[1]),int(m[2]) if m[2] else None,
                                        args.get('period',['all'])[0],args.get('kind',['all'])[0]))
                context = re.fullmatch(r'/api/board/([1-9][0-9]{0,9})/([1-9][0-9]{0,9})/test-context',path)
                if context:
                    if env.get('HTTP_X_QA')!='1':
                        raise Problem('Откройте запрос на тест из задачи в QA Hub.',403)
                    check_role(user,*TEST_ROLES)
                    return self.respond(taskcontext.load(db,int(context[1]),context[2],user['id']))
                m = re.fullmatch(r'/api/board/([1-9][0-9]{0,9})(?:/([1-9][0-9]{0,9}))?',path)
                if m:
                    db.execute('BEGIN')
                    data=board.build(db,int(m[1]),m[2])
                    if can_test:
                        taskbook.membership(db,user['id'],data,m[2])
                    if m[2] and can_test:
                        data['requestStamp']=kitresume.stamp(data)
                    return self.respond(data)
                history=re.fullmatch(rf'/api/report-history/({TASK})',path)
                if history:
                    return self.respond(list(storage.history(db,history[1])))
                if path == '/api/reports':
                    return self.respond(catalog(db))
                if path == '/api/users':
                    check_role(user,'admin')
                    links=dict(db.execute('SELECT uid,employee FROM planfix_accounts'))
                    return self.respond([dict(public_user(u),employee=links.get(u['id']))
                                         for u in db.execute('SELECT * FROM users ORDER BY id')])
                if path == '/api/planfix/accounts':
                    check_role(user,'admin')
                    return self.respond(follows.people(db))
                if path == '/api/invitations':
                    return self.respond(invitations(db,user))
                if path == '/api/cases':
                    return self.respond(cases(db))
                m = re.fullmatch(r'/file/(\d+)/(view|download)', path)
                if m:
                    item = db.execute('SELECT * FROM reports WHERE id=?',(m[1],)).fetchone()
                    if not item or not location(item['sha']).is_file():
                        raise Problem('Файл недоступен.',404)
                    file = location(item['sha'])
                    if m[2] == 'download':
                        filename = f"{item['task']}-Report-v{item['version']}.md"
                        self.headers.append(('Content-Disposition',f'attachment; filename="{filename}"'))
                        return self.respond(file, mime='application/octet-stream')
                    return self.respond(file,mime=MARKDOWN)
        raise Problem('Страница не найдена.',404)

    def documents(self,db,user):
        # Besides personal retests and materials, a Codex key grants only these document routes.
        path,env=self.path,self.env
        if path=='/api/reports/media' and self.post:
            check_role(user,*TEST_ROLES)
            return self.respond(media.upload(db,user['id'],env,lambda:self.lock_upload(db,user)))
        if path=='/api/reports/inbox' and self.post:
            check_role(user,*TEST_ROLES)
            if env.get('CONTENT_TYPE','').split(';')[0].strip().lower()!='application/json':
                raise Problem('Используйте application/json.',415)
            args=self.body(md.LIMIT)
            self.lock_upload(db,user)
            return self.respond(inbox.submit(db,user,env.get('HTTP_IDEMPOTENCY_KEY',''),args,PLANFIX,new_report))
        receipt=re.fullmatch(rf'/api/reports/inbox/({inbox.TOKEN})',path)
        if not self.post and receipt:
            return self.respond(inbox.status(db,user,receipt[1]))
        brief=re.fullmatch(r'/api/releases/([1-9]\d{0,9})/tasks/([1-9]\d{0,9})/(brief|observations)',path)
        run=re.fullmatch(r'/api/releases/([1-9]\d{0,9})/regression/(plan|results)\.json',path)
        if brief or run:
            return self.compact_document(db,user,brief,run)
        if not self.post:
            if path=='/api/releases':
                return self.respond(dict(releases=[dict(id=r['id'],tag=r['tag']) for r in board.releases(db)]))
            scope=re.fullmatch(r'/api/releases/([1-9][0-9]{0,9})/scope',path)
            if scope:
                db.execute('BEGIN')
                return self.respond(regression.scope(db,*board.document(db,int(scope[1]))))
        doc=re.fullmatch(r'/api/releases/([1-9][0-9]{0,9})/regression/(plan|generated|results)\.md',path)
        if doc:
            return self.document(db,user,doc)
        report=re.fullmatch(rf'/api/reports/({TASK})(?:/v([1-9]\d{{0,5}})/r([1-9]\d{{0,8}}))?\.md',path)
        if not report:
            if 'HTTP_X_QA_CODEX' in env:
                raise Problem('Ключ Codex разрешает только работу с документами, составом релиза и своими материалами.',403)
            raise Problem('Страница не найдена.',404)
        task,version,rev=report.groups()
        if self.post:
            check_role(user,*TEST_ROLES)
            if version:
                raise Problem('Версии доступны только для чтения.',405)
            result=new_report(db,user,task,self.read_md(),env.get('HTTP_X_QA_RETEST')=='1',
                              env.get('HTTP_IF_MATCH'),env.get('HTTP_IF_NONE_MATCH'),
                              lock=lambda:self.lock_upload(db,user))
            return self.report_response(db,task,result)
        db.execute('BEGIN')
        row=db.execute('SELECT * FROM reports WHERE task=? AND version=? AND rev=?',
                       (task,version,rev)).fetchone() if version else latest(db,task)
        if not row or not location(row['sha']).is_file():
            raise Problem('Отчёт не найден.',404)
        self.headers.append(('ETag',report_etag(db,row)))
        return self.send_md(md.render(location(row['sha']),storage.dismissed(db,row['id'])))

    def report_response(self,db,task,result):
        result['url']=f"/reports/{task}/v{result['version']}/r{result['rev']}"
        self.headers.append(('ETag',report_etag(db,result)))
        return self.respond(result)

    def compact_document(self,db,user,brief,run):
        rid=int((brief or run)[1])
        if self.post!=((brief or run).groups()[-1] in ('observations','results')):
            raise Problem('Метод не поддерживается.',405)
        query=parse_qs(self.env.get('QUERY_STRING',''),keep_blank_values=True)
        param='bug' if brief else 'item'
        if query and (self.post or set(query)!={param} or len(query[param])!=1 or not query[param][0]):
            raise Problem('Некорректные параметры документа.')
        selector=query.get(param,[None])[0]
        if self.post:
            check_role(user,*TEST_ROLES)
            if self.env.get('CONTENT_TYPE','').split(';')[0].strip().lower()!='application/json':
                raise Problem('Используйте application/json.',415)
            args=self.body(md.LIMIT)
            self.lock_upload(db,user)
            match=self.env.get('HTTP_IF_MATCH')
            if not match:
                raise Problem('Получите актуальный ETag перед публикацией.',409)
        if not self.post:
            db.execute('BEGIN')
        if brief:
            task=brief[2]
            ref,path,tag=compact.selected_report(db,rid,task)
            etag=report_etag(db,ref)
            if self.post:
                if args.get('tag')!=tag or match!=etag:
                    raise Problem('Релиз или редакция отчёта изменились.',409)
                raw=compact.observations(ref,path,tag,args.get('entries'))
                return self.report_response(db,task,new_report(db,user,task,raw,False,match))
            self.headers.append(('ETag',etag))
            return self.respond(compact.brief(ref,path,tag,selector))
        data,evidence=board.document(db,rid)
        plan,etag,stale=regression.access(db,data,'plan',user=user,evidence=evidence)
        if self.post:
            if stale or match!=etag or args.get('tag')!=data['tag']:
                raise Problem('Релиз или план изменились. Сверьте план.',409)
            raw=compact.result_text(plan,rid,args.get('entries'))
            return self.respond(regression.access(db,data,'results',raw,user,match,evidence=evidence))
        if stale and user['role']=='viewer':
            raise Problem('Состав релиза изменился. Откройте сохранённый план в Markdown.',409)
        items=compact.plan_items(plan,data,selector)
        self.headers.extend([('ETag',etag),('X-Plan-Stale',str(int(stale)))])
        return self.respond(dict(rid=rid,tag=data['tag'],stale=stale,items=items))


def app(env, start):
    req = Request(env, start)
    try:
        return req.route()
    except Problem as exc:
        return req.respond({'error':str(exc)},exc.status)
    except Exception:
        log.exception('Request failed')
        return req.respond({'error':'Ошибка сервера. Проверьте журнал и свободное место на диске.'},500)
