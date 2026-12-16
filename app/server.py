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
from urllib.parse import urlsplit, unquote
from wsgiref.util import FileWrapper

from .storage import (ROOT, TEMP, DATA, ROLES, database, public_user, matches, password, plan,
                      latest, publish, cleanup, catalog, location, Problem)
from .reports import LIMIT, TASK, extract, report_csp
from . import board, planfix

WEB = ROOT / 'web'
PORT = int(os.getenv('QA_PORT', '8180'))
EXTERNAL = os.getenv('QA_ORIGIN', '').rstrip('/')
ORIGIN = EXTERNAL or f'http://127.0.0.1:{PORT}'
ALT_ORIGIN = os.getenv('QA_ALT_ORIGIN', '').rstrip('/') if EXTERNAL else ''
PLANFIX = os.getenv('QA_PLANFIX_ORIGIN', '').rstrip('/')
LINK_BASE = os.getenv('QA_LINK_BASE', '').rstrip('/') if EXTERNAL else ''
REVISION = os.getenv('QA_REVISION', 'local')
AUTH_COOKIE = '__Host-ygqa' if EXTERNAL else 'ygqa'
PUBLIC = {'/ui.js', '/ui.css', '/brand.svg', '/board.js','/board.css'}
attempts = deque()
guard = threading.Lock()
upload_slot = threading.BoundedSemaphore(1)
APP_CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; "
           "frame-ancestors 'none'; base-uri 'none'; form-action 'self'; connect-src 'self'")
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
        result = db.execute('UPDATE users SET active=?, role=? WHERE id=?',
                            (args.get('active') is True, role, target))
        if not result.rowcount:
            raise Problem('Пользователь не найден.', 404)
        if args.get('password'):
            db.execute('UPDATE users SET secret=? WHERE id=?', (password(args['password']), target))
        db.execute('DELETE FROM sessions WHERE uid=?', (target,))
        if role != 'admin' or args.get('active') is not True:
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
    db.execute('BEGIN IMMEDIATE')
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


def preview(db, user, env):
    check_role(user, 'tester', 'admin')
    length = int(env.get('CONTENT_LENGTH') or 0)
    if not 1 <= length <= LIMIT:
        raise Problem('Поддерживаются HTML-файлы до 64 МиБ.', 413)
    filename = unquote(env.get('HTTP_X_REPORT_NAME', ''))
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
        try:
            info = extract(temp, filename)
        except (ValueError, OverflowError) as exc:
            raise Problem(str(exc)[:200])
        cleanup(db)
        action, prev = plan(db, info, user)
        if action == 'duplicate':
            temp.unlink()
        else:
            if db.execute('SELECT count(*) FROM pending WHERE uid=?', (user['id'],)).fetchone()[0] >= 4:
                raise Problem('Есть незавершённые загрузки. Закройте их или подождите до 30 минут.', 429)
            db.execute('INSERT INTO pending VALUES(?,?,?,?,?)',
                       (token, user['id'], int(time.time()), json.dumps(info), prev))
        return dict(action=action, token=token, **{k:v for k,v in info.items() if k not in ('sha','scripts')})
    except Exception:
        temp.unlink(missing_ok=True)
        raise
    finally:
        upload_slot.release()


def finish(db, user, args, cancel=False):
    check_role(user, 'tester', 'admin')
    token = args.get('token')
    if not isinstance(token, str) or not re.fullmatch('[a-f0-9]{48}', token):
        raise Problem('Неизвестная загрузка.')
    db.execute('BEGIN IMMEDIATE')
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

    def respond(self, data, status=200, mime=None, csp=APP_CSP):
        if mime is None:
            data = json.dumps(data, ensure_ascii=False).encode()
            mime = 'application/json; charset=utf-8'
        self.headers.extend([('Content-Type',mime),('Content-Security-Policy',csp)])
        if isinstance(data, bytes):
            self.headers.append(('Content-Length', str(len(data))))
            body = [data]
        else:
            self.headers.append(('Content-Length', str(data.stat().st_size)))
            body = FileWrapper(data.open('rb'), 65536)
        self.start(f'{status} {HTTPStatus(status).phrase}', self.headers)
        return body

    def body(self):
        size = int(self.env.get('CONTENT_LENGTH') or 0)
        if not 0 <= size <= 16384:
            raise Problem('Слишком большой запрос.', 413)
        try:
            obj = json.loads(self.env['wsgi.input'].read(size) or b'{}')
            if isinstance(obj, dict):
                return obj
        except (ValueError, RecursionError):
            pass
        raise Problem('Неверный формат запроса.')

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

    def route(self):
        env, path = self.env, self.path
        host = env.get('HTTP_HOST','').lower()
        origin = ALT_ORIGIN if ALT_ORIGIN and host == urlsplit(ALT_ORIGIN).netloc.lower() else ORIGIN
        if host != urlsplit(origin).netloc.lower():
            raise Problem('Откройте сервис по настроенному адресу.', 403)
        if env['REQUEST_METHOD'] not in ('GET', 'POST'):
            raise Problem('Метод не поддерживается.', 405)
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
                return self.respond({'revision': REVISION})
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
            if self.post:
                if path == '/api/preview':
                    return self.respond(preview(db,user,env))
                args = self.body()
                if path == '/api/profile':
                    return self.respond(board.profile(db,user['id'],args))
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
                    self.new_session(db,user['id'])
                    return self.respond({'ok':True})
                if path == '/api/users':
                    return self.respond(edit_users(db,user,args))
                if path == '/api/invitations':
                    return self.respond(invitations(db,user,args,origin))
            else:
                if path == '/api/me':
                    return self.respond(dict(user=public_user(user),setup=local_setup,external=bool(EXTERNAL),
                                             planfix=PLANFIX,linkBase=LINK_BASE,connected=planfix.enabled(),
                                             preferences=board.preferences(db,user['id']),releases=board.releases(db),
                                             sync=planfix.progress(),
                                             sources=planfix.configured() if user['role']=='admin' else []))
                if path == '/api/sync':
                    return self.respond(planfix.progress())
                m = re.fullmatch(r'/api/board/([1-9][0-9]{0,9})(?:/([1-9][0-9]{0,9}))?',path)
                if m:
                    return self.respond(board.build(db,int(m[1]),m[2]))
                if path == '/api/reports':
                    return self.respond(catalog(db))
                if path == '/api/users':
                    check_role(user,'admin')
                    return self.respond([public_user(u) for u in db.execute('SELECT * FROM users ORDER BY id')])
                if path == '/api/invitations':
                    return self.respond(invitations(db,user))
                if path == '/api/cases':
                    f = DATA / 'cases.json'
                    return self.respond(f if f.is_file() else b'[]', mime='application/json; charset=utf-8')
                m = re.fullmatch(r'/file/(\d+)/(view|download)', path)
                if m:
                    item = db.execute('SELECT * FROM reports WHERE id=?',(m[1],)).fetchone()
                    if not item or not location(item['sha']).is_file():
                        raise Problem('Файл недоступен.',404)
                    file = location(item['sha'])
                    if m[2] == 'download':
                        filename = f"{item['task']}-Report-v{item['version']}.html"
                        self.headers.append(('Content-Disposition',f'attachment; filename="{filename}"'))
                        return self.respond(file, mime='application/octet-stream')
                    return self.respond(file, mime='text/html; charset=utf-8',
                                        csp=report_csp(json.loads(item['payload'])['scripts']))
        raise Problem('Страница не найдена.',404)


def app(env, start):
    req = Request(env, start)
    try:
        return req.route()
    except Problem as exc:
        return req.respond({'error':str(exc)},exc.status)
    except Exception:
        log.exception('Request failed')
        return req.respond({'error':'Ошибка сервера. Проверьте журнал и свободное место на диске.'},500)
