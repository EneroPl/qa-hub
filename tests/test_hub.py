"""Exercise the WSGI app with an isolated database, simulated clients and a synthetic export."""
import io
import json
import os
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from app import storage, server


class Browser:
    def __init__(self, case):
        self.case, self.cookie = case, ''

    def request(self, path, body=None, code=200, headers=None):
        data = body if isinstance(body, bytes) else json.dumps(body).encode() if body else b''
        env = dict(HTTP_HOST=urlsplit(server.ORIGIN).netloc, REMOTE_ADDR='127.0.0.1',
                   HTTP_ORIGIN=server.ORIGIN, HTTP_X_QA='1', HTTP_COOKIE=self.cookie,
                   PATH_INFO=path, REQUEST_METHOD='GET' if body is None else 'POST',
                   CONTENT_LENGTH=str(len(data)))
        env['wsgi.input'] = io.BytesIO(data)
        env.update(headers or {})
        result = {}
        def start(status, response_headers):
            result['code']=int(status.split()[0])
            self.headers=dict(response_headers)
        chunks=server.app(env,start)
        try:
            raw=b''.join(chunks)
        finally:
            if hasattr(chunks,'close'):
                chunks.close()
        self.case.assertEqual(result['code'],code,raw[:160])
        if 'Set-Cookie' in self.headers:
            self.cookie=self.headers['Set-Cookie'].split(';')[0]
        return json.loads(raw) if self.headers['Content-Type'].startswith('application/json') else raw

    def preview(self, version=1, title='Отчёт', code=200, name=None):
        page=f"""# QA · {title}
- Задача: 901
- Версия: {version}
- Дата: 2026-12-16
- Релиз: v2.10.0
- Вердикт: fix

## Проверка A · Вход
- Шаги: Войти
- Ожидание: Календарь открыт
- Платформы: pc=pass, mobile=fail

## Баг B1 · Кнопка
- Описание: Не видно кнопку
- Проверка: A

## Техническое B2 · Лог
- Описание: Текст

## Попутно B3 · Опечатка
- Описание: Текст
"""
        return self.request('/api/preview',page.encode(),code,
                            {'HTTP_X_REPORT_NAME':name or f'901-Report-v{version}.md'})

    def publish(self, stage, code=200, confirmed=True):
        return self.request('/api/publish',dict(action=stage['action'],token=stage['token'],confirmed=confirmed),code)


class CatalogTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        for module in [storage,server]:
            for key,value in dict(DATA=root,TEMP=root/'inbox',FILES=root/'files').items():
                if hasattr(module,key):
                    self.enterContext(patch.object(module,key,value))
        self.enterContext(patch.object(server,'EXTERNAL',''))
        server.attempts.clear()
        storage.init()
        self.owner=Browser(self)
        self.pw=secrets.token_urlsafe(20)

    def protect(self):
        self.owner.request('/api/password',dict(password=self.pw))

    def account(self,role,name):
        cred=dict(login=name,password=self.pw)
        self.owner.request('/api/users',dict(**cred,name=name,role=role))
        user=Browser(self)
        user.request('/api/login',cred)
        return user

    def test_confinement(self):
        c=self.owner
        c.request('/api/me',None,401,{'HTTP_X_FORWARDED_FOR':'192.168.2.1'})
        c.request('/api/me',None,403,{'HTTP_HOST':'bad.invalid'})
        c.request('/api/password',{},403,{'HTTP_ORIGIN':'https://bad.invalid'})
        c.request('/api/users',{},400)
        with patch.object(server,'EXTERNAL','https://qa.example.org'):
            with self.assertRaises(SystemExit):
                server.check_origin()
        self.protect()
        with patch.object(server,'EXTERNAL','https://qa.example.org'):
            server.check_origin()
        Browser(self).request('/api/reports',None,401)
        c.request('/api/logout',{})
        c.request('/api/me',None,401)

    def test_upload_does_not_hold_writer_and_rechecks_session(self):
        self.protect()
        actor=self.account('tester','uploader')
        uid=actor.request('/api/me')['user']['id']
        owner=self.owner
        class DuringRead(io.BytesIO):
            def read(self,n):
                owner.request('/api/profile',dict(name='Owner'))
                owner.request('/api/users',dict(id=uid,role='viewer'))
                return super().read(n)
        raw=b'GIF89a'+bytes(32)
        actor.request('/api/reports/media',raw,401,{'CONTENT_TYPE':'image/gif','wsgi.input':DuringRead(raw)})
        with storage.database() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM media_uploads').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT name FROM users WHERE id=1').fetchone()[0],'Owner')
        self.assertFalse(list(storage.TEMP.glob('*.part')))

    def test_revoked_codex_key_cannot_finish_staged_report(self):
        self.protect()
        owner=self.owner
        key=owner.request('/api/codex',dict(action='create'))['token']
        class DuringRead(io.BytesIO):
            def read(self,n):
                owner.request('/api/codex',dict(action='revoke'))
                return super().read(n)
        raw=(Path(__file__).resolve().parents[1]/'examples/task-901.md').read_bytes()
        Browser(self).request('/api/reports/901.md',raw,401,{'CONTENT_TYPE':'text/markdown',
            'wsgi.input':DuringRead(raw),'HTTP_X_QA_CODEX':key})
        self.assertEqual(owner.request('/api/report-history/901'),[])

    def test_roles(self):
        self.protect()
        reader=self.account('viewer','reader')
        author=self.account('tester','qa1')
        author.publish(author.preview())
        reader.preview(code=403)
        reader.request('/api/users',None,403)
        author.request('/api/users',{},403)
        row=reader.request('/api/reports')[0]
        self.assertEqual((row['bugs'],row['side'],row['technical'],row['author']),(1,1,1,'qa1'))
        data=reader.request('/file/1/view')
        self.assertIn('text/markdown',reader.headers['Content-Type'])
        self.assertEqual(data,reader.request('/file/1/download'))
        self.assertIn('attachment',reader.headers['Content-Disposition'])
        self.owner.request('/api/users',dict(id=2,role='viewer',active=False))
        reader.request('/file/1/view',None,401)
        reader.request('/api/login',dict(login='reader',password=self.pw),401)

    def test_versions(self):
        self.protect()
        author=self.account('tester','first')
        other=self.account('tester','second')
        a=author.preview()
        b=other.preview()
        other.publish(a,410)
        author.publish(a)
        other.publish(b,409)
        self.assertEqual(author.preview()['action'],'duplicate')
        other.preview(title='Другое имя',code=403)
        edit=author.preview(title='Текст')
        self.assertEqual(edit['action'],'revision')
        author.publish(edit)
        other.preview(3,code=409)
        retest=other.preview(2)
        other.publish(retest,400,False)
        other.publish(retest)
        h=self.owner.request('/api/reports')[0]['history']
        self.assertEqual([(r['version'],r['rev']) for r in h],[(2,1),(1,2),(1,1)])
        self.assertEqual(h[0]['author'],'second')

    def test_invalid_and_cancel(self):
        c=self.owner
        c.preview(name='../901-Report-v1.html',code=400)
        c.preview(name='901-Report-v3.html',code=400)
        c.request('/api/preview',b'not a report',422,{'HTTP_X_REPORT_NAME':'report.md'})
        c.request('/api/preview',b'not a report',400,{'HTTP_X_REPORT_NAME':'901-Report-v1.html'})
        s=c.preview()
        c.request('/api/cancel',dict(token=s['token']))
        c.publish(s,410)
        self.assertEqual(list(storage.TEMP.iterdir()),[])
        self.assertEqual(c.request('/api/reports'),[])

    def test_invite_access(self):
        c=self.owner
        details=dict(name='Test', login='guest',role='viewer')
        c.request('/api/invitations',details,400)
        self.protect()
        guest=Browser(self)
        invite=c.request('/api/invitations',details)
        token=invite['url'].split('#join=')[1]
        listing=c.request('/api/invitations')
        self.assertNotIn(token,str(listing))
        self.assertEqual(guest.request('/api/join',dict(token=token)),details)
        guest.request('/api/reports',None,401)
        c.request('/api/invitations',dict(revoke=listing[0]['id']))
        guest.request('/api/join',dict(token=token,password=self.pw),410)
        url=c.request('/api/invitations',details)['url']
        args=dict(token=url.split('=')[1],password=self.pw,role='admin')
        guest.request('/api/join',args)
        self.assertEqual(guest.request('/api/me')['user']['role'],'viewer')
        Browser(self).request('/api/join',args,410)
        guest.request('/api/invitations',details,403)
        self.assertEqual(c.request('/api/invitations'),[])

    def test_origin_per_port(self):
        self.protect()
        main='https://qa.example.org:9443'
        alt='https://qa.example.org'
        with patch.object(server,'ORIGIN',main), patch.object(server,'EXTERNAL',main), patch.object(server,'ALT_ORIGIN',alt):
            server.check_origin()
            for i,origin in enumerate((main,alt)):
                headers={'HTTP_HOST':urlsplit(origin).netloc,'HTTP_ORIGIN':origin}
                invitation=self.owner.request('/api/invitations',dict(name='Test',login='test'+str(i),role='viewer'),headers=headers)
                self.assertTrue(invitation['url'].startswith(origin+'/#join='))
                headers['HTTP_ORIGIN']=main if origin==alt else alt
                self.owner.request('/api/logout',{},403,headers)
            self.owner.request('/api/me',None,403,{'HTTP_HOST':'qa.example.org:8443'})
            with patch.object(server,'ALT_ORIGIN','https://elsewhere.example.org'):
                with self.assertRaises(SystemExit):
                    server.check_origin()

    def test_delete_is_admin_only_and_requires_specific_confirmation(self):
        self.protect()
        actor=self.account('admin','manager')
        tester=self.account('tester','author')
        target=dict(id=3,login='author',confirmed=True)
        endpoint='/api/users/delete'
        Browser(self).request(endpoint,target,401)
        tester.request(endpoint,dict(id=2,login='manager',confirmed=True),403)
        actor.request(endpoint,dict(id=1,login='admin',confirmed=True),403)
        actor.request(endpoint,dict(id=2,login='manager',confirmed=True),403)
        key=actor.request('/api/codex',dict(action='create'))['token']
        actor.request(endpoint,target,403,{'HTTP_X_QA_CODEX':key})
        actor.request(endpoint,target,403,{'HTTP_ORIGIN':'https://example.org'})
        actor.request(endpoint,{**target,'login':'wrong'},409)
        actor.request(endpoint,{**target,'confirmed':False},400)
        actor.request(endpoint,{**target,'id':True},403)
        self.assertEqual(len(actor.request('/api/users')),3)
        actor.request('/api/users',dict(id=3,role='viewer'))
        tester.request('/api/login',dict(login='author',password=self.pw))
        actor.request(endpoint,target)
        tester.request('/api/me',None,401)
        self.assertEqual(len(actor.request('/api/users')),2)
        with storage.database() as db:
            self.assertIsNone(db.execute('SELECT id FROM authors WHERE id=3').fetchone())

    def test_delete_revokes_access_releases_login_and_preserves_authorship(self):
        self.protect()
        user=self.account('admin','original')
        user.request('/api/profile',dict(name='Автор',compact=True))
        invite=user.request('/api/invitations',dict(login='invite',name='Guest',role='tester'))
        token=invite['url'].split('#join=')[1]
        key=user.request('/api/codex',dict(action='create'))['token']
        device='codex_'+secrets.token_urlsafe(32)
        with storage.database() as db:
            db.execute("INSERT INTO codex_devices(uid,digest,code,created) VALUES(2,?,'12345678',1)",
                       (server.uid_key(device),))
        user.publish(user.preview())
        staged=user.preview(2)
        temp=storage.TEMP/(staged['token']+'.part')
        self.assertTrue(temp.exists())
        delete=dict(id=2,login='original',confirmed=True)
        self.owner.request('/api/users/delete',delete)
        self.assertFalse(temp.exists())
        user.request('/api/me',None,401)
        user.request('/api/login',dict(login='original',password=self.pw),401)
        user.request('/api/join',dict(token=token),410)
        for credential in (device,key):
            user.request('/api/releases',None,401,{'HTTP_X_QA_CODEX':credential})
        with storage.database() as db:
            self.assertIsNone(db.execute('SELECT * FROM users WHERE id=2').fetchone())
            for table in ('sessions','codex_keys','codex_devices','preferences','pending'):
                self.assertFalse(db.execute(f'SELECT 1 FROM {table} WHERE uid=2').fetchone())
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(),[])
        storage.init()
        invite=self.owner.request('/api/invitations',dict(login='ORIGINAL',name='Другой',role='tester'))
        joined=user.request('/api/join',dict(token=invite['url'].split('#join=')[1],password=self.pw))
        self.assertGreater(joined['id'],2)
        self.owner.request('/api/users/delete',delete,404)
        self.assertEqual(user.request('/api/reports')[0]['author'],'Автор')
        self.assertFalse(user.request('/api/me')['preferences']['compact'])
        user.preview(title='Edit',code=403)
        user.publish(staged,410)
        user.publish(user.preview(2))
        self.assertEqual([r['author'] for r in user.request('/api/reports')[0]['history']],['Другой','Автор'])


if __name__=='__main__':
    unittest.main()
