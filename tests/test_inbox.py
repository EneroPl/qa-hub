import json
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import server,storage
from test_hub import Browser
from test_markdown import REPORT

INBOX='/api/reports/inbox'


class IncomingTests(unittest.TestCase):
    def setUp(self):
        base=Path(self.enterContext(tempfile.TemporaryDirectory()))
        for mod in (server,storage):
            for key,value in dict(DATA=base,FILES=base/'files',TEMP=base/'inbox').items():
                if hasattr(mod,key):
                    self.enterContext(patch.object(mod,key,value))
        self.enterContext(patch.object(server,'EXTERNAL',''))
        self.enterContext(patch.object(server,'PLANFIX','https://example.planfix.ru'))
        self.enterContext(patch.object(server,'attempts',server.deque()))
        storage.init()
        self.owner=Browser(self)
        self.owner.request('/api/password',dict(password='temporary-secret'))
        self.client=Browser(self)
        key=self.owner.request('/api/codex',dict(action='create'))['token']
        self.headers=dict(HTTP_X_QA_CODEX=key,HTTP_IDEMPOTENCY_KEY=secrets.token_hex(16),
                          CONTENT_TYPE='application/json',HTTP_ORIGIN=None,HTTP_X_QA=None)
        self.title='Повторная встреча в календаре'
        text='\n'.join(line for line in REPORT.decode().splitlines()
                       if not line.startswith(('- Задача:','- Релиз:','- Версия:')))
        self.body=dict(title=self.title,text=text)
        self.release(800,'v2.10.0',{'901':self.title,'902':'Отображение рабочего расписания'})

    def release(self,rid,tag,names):
        tasks={tid:dict(name=name,status='В работе',updated=1,treeLoaded=True,checklist=[],subtasks=[])
               for tid,name in names.items()}
        with storage.database() as db:
            db.execute('INSERT INTO releases VALUES(?,?,?, ?,1,"")',(rid,tag,'В работе',json.dumps(tasks)))

    def send(self,body=None,code=200,unique=False):
        h=self.headers.copy()
        if unique:
            h['HTTP_IDEMPOTENCY_KEY']=secrets.token_hex(16)
        return self.client.request(INBOX,body or self.body,code,h)

    def test_deleted_sender_does_not_lose_or_transfer_pending_reports(self):
        cred=dict(login='guest',password='temporary-secret')
        self.owner.request('/api/users',dict(**cred,role='tester',name='Иван'))
        uid=self.client.request('/api/login',cred)['id']
        self.release(801,'v2.11.0',{'903':self.title})
        key={'HTTP_IDEMPOTENCY_KEY':secrets.token_hex(16),'CONTENT_TYPE':'application/json'}
        saved=self.client.request(INBOX,self.body,headers=key)
        path='/api/inbox/'+str(saved['id'])
        self.owner.request('/api/users/delete',dict(id=uid,login=cred['login'],confirmed=True))
        self.owner.request('/api/users',dict(**cred,role='tester',name='Пётр'))
        self.client.request('/api/login',cred)
        self.client.request(path,None,404)
        self.client.request(INBOX+'/'+key['HTTP_IDEMPOTENCY_KEY'],None,404)
        self.assertEqual(self.owner.request('/api/inbox')[0]['author'],'Иван')
        selected=self.owner.request(path)['choices'][0]
        self.assertEqual(self.owner.request(path,selected)['status'],'published')
        self.assertEqual(self.owner.request('/api/reports')[0]['author'],'Иван')

    def test_exact_and_idempotency(self):
        saved=self.send()
        self.assertEqual(saved['status'],'published')
        self.assertEqual(saved['url'],'/reports/901/v1/r1')
        self.assertEqual(saved,self.send())
        self.assertEqual(saved,self.send(unique=True))
        path=INBOX+'/'+self.headers['HTTP_IDEMPOTENCY_KEY']
        self.assertEqual(saved,self.client.request(path,headers=self.headers))
        self.send({**self.body,'task':901},409)
        text=self.owner.request('/api/reports/901.md').decode()
        self.assertIn('- Задача: 901',text)
        self.assertIn('- Релиз: v2.10.0',text)
        self.assertEqual(self.owner.request('/api/inbox'),[])
        self.client.request(INBOX,self.body,422,{**self.headers,'HTTP_IDEMPOTENCY_KEY':'bad'})
        self.client.request(path,None,401)
        self.client.request('/api/inbox',None,403,self.headers)
        self.client.request(INBOX+'/aaaaaaaaaaaaaaaa',None,404,self.headers)
        with storage.database() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM reports').fetchone()[0],1)
            self.assertIsNone(db.execute('SELECT body FROM report_inbox').fetchone()[0])

    def test_keywords_and_planfix_hints(self):
        body={'title':'Проверка календаря','text':self.body['text'].replace(self.title,'Проверка календаря')}
        result=self.send({**body,'keywords':['рабочего','расписания']})
        self.assertEqual(result['task'],'902')
        self.assertEqual(self.send({**body,'keywords':['повторная']},unique=True)['status'],'pending')
        link='https://example.planfix.ru/task/901/?foo=bar#comment'
        self.assertEqual(self.send({**body,'planfixUrl':link},unique=True)['task'],'901')
        self.send({**body,'task':902,'planfixUrl':link},422,True)
        for url in ['https://other.planfix.ru/task/901','http://example.planfix.ru/task/901',
                    'https://example.planfix.ru@other.example/task/901','https://example.planfix.ru/task/901/other']:
            self.send({**body,'planfixUrl':url},422,True)
        for change in [dict(text=REPORT.decode(),task=902),dict(release='v3.4.0',text=REPORT.decode()),
                       dict(text='# QA · Test'),dict(keywords=[''] ),dict(release='v2.10.0\n- Test: X')]:
            self.send({**self.body,**change},422,True)
        self.assertEqual(self.send({**self.body,'task':909},unique=True)['status'],'pending')

    def test_pending_then_resolution_with_permissions(self):
        self.release(801,'v2.11.0',{'903':self.title})
        saved=self.send()
        self.assertEqual(saved['status'],'pending')
        self.assertEqual(self.owner.request('/api/me')['inboxCount'],1)
        self.assertEqual(self.owner.request('/api/reports'),[])
        endpoint='/api/inbox/'+str(saved['id'])
        self.client.request(endpoint,None,403,self.headers)
        cred=dict(login='other',password='temporary-secret')
        self.owner.request('/api/users',dict(**cred,role='tester',name='Другой'))
        self.client.request('/api/login',cred)
        self.assertEqual(self.client.request('/api/inbox'),[])
        self.client.request(endpoint,None,404)
        self.client.request(INBOX+'/'+self.headers['HTTP_IDEMPOTENCY_KEY'],None,404)
        item=self.owner.request(endpoint)
        self.assertIsNone(item['suggested'])
        self.assertEqual(item['view'][-1]['code'],'BUG-01')
        selected=next(c for c in item['choices'] if c['task']=='901')
        self.owner.request(endpoint,{**selected,'name':'Changed'},409)
        attached=self.owner.request(endpoint,selected)
        self.assertEqual(attached['status'],'published')
        self.assertEqual(attached['task'],'901')
        self.assertEqual(self.owner.request(endpoint,selected),attached)
        self.assertEqual(self.send(),attached)
        self.assertEqual(self.owner.request('/api/me')['inboxCount'],0)

    def test_existing_report_cannot_be_overwritten(self):
        self.send()
        before=self.owner.request('/api/reports/901.md')
        updated=self.send({**self.body,'text':self.body['text'].replace('pc=pass','pc=fail')},unique=True)
        self.assertEqual(updated['status'],'pending')
        endpoint='/api/inbox/'+str(updated['id'])
        selected=self.owner.request(endpoint)['suggested']
        self.owner.request(endpoint,selected,409)
        self.owner.request(endpoint,{**selected,'previous':'outdated','retest':True},409)
        self.assertEqual(self.owner.request('/api/reports/901.md'),before)
        result=self.owner.request(endpoint,{**selected,'retest':True})
        self.assertEqual(result['url'],'/reports/901/v2/r1')
        self.assertEqual(self.owner.request('/api/reports/901/v1/r1.md'),before)
