import json
import os
import time
import unittest
from unittest.mock import patch, MagicMock
from pathlib import Path
from tempfile import TemporaryDirectory

from app import planfix, storage, board, server
from test_hub import Browser


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        for mod in (storage,server):
            for key,value in dict(DATA=root,FILES=root/'files',TEMP=root/'inbox').items():
                if hasattr(mod,key):
                    self.enterContext(patch.object(mod,key,value))
        self.enterContext(patch.dict(os.environ,QA_PLANFIX_ORIGIN='https://example.planfix.ru',
                                     QA_PLANFIX_TOKEN='example-token',QA_PLANFIX_RELEASES=''))
        self.enterContext(patch.object(planfix,'_job',{}))
        self.enterContext(patch.object(server,'EXTERNAL',''))
        storage.init()
        self.client=Browser(self)
        self.entry={'id':901,'name':'Задача'}
        self.release={'result':'success','task':{'id':800,'name':'Релиз v 2.10.0','status':{'name':'В работе'},
            'customFieldData':[{'field':{'id':5}},{'field':{'id':153044,'type':17},
                                'value':[self.entry,self.entry]}]}}

    def load(self):
        with patch.object(planfix,'fetch',side_effect=[planfix.parse(self.release,800),
                {'name':'Задача','status':'Разработка','updated':1},[]]):
            planfix.snapshot(800)

    def test_no_auth_no_writes(self):
        self.load()
        self.client.request('/api/password',dict(password='local-test-only'))
        for path in ['/api/sync','/api/board/800','/api/board/800/901']:
            Browser(self).request(path,None,401)
        self.client.request('/api/board',{'stage':'done'},404)
        self.client.request('/api/sync',{'release':800,'task':'902'},404)
        self.client.request('/api/sync',{'release':'https://invalid.test'},400)
        with storage.database() as db:
            for role,rid in [('viewer',800),('tester',888)]:
                with self.assertRaises(storage.Problem) as e:
                    planfix.request_sync(db,{'role':role},{'release':rid})
                self.assertEqual(e.exception.status,403)
        self.assertNotIn('example-token',json.dumps(self.client.request('/api/me')))

    def test_https_get_only(self):
        conn=MagicMock()
        response=conn.getresponse.return_value
        response.status=200
        response.read.return_value=json.dumps(self.release).encode()
        with patch.object(planfix.http.client,'HTTPSConnection',return_value=conn) as https:
            tag,status,items=planfix.fetch(800,release=True)
            self.assertEqual((tag,status,items),('v2.10.0','В работе',{'901':'Задача'}))
            self.assertEqual(https.call_args.args,('example.planfix.ru',))
            self.assertEqual(conn.request.call_args.args,('GET','/rest/task/800?fields=id,name,status,153044'))
            self.assertEqual(conn.request.call_args.kwargs['headers']['Authorization'],'Bearer example-token')
            with patch.dict(os.environ,QA_PLANFIX_ORIGIN='https://example.planfix.ru.evil.invalid'):
                self.assertFalse(planfix.enabled())
            self.release['task']['customFieldData']=[]
            with self.assertRaises(storage.Problem):
                planfix.parse(self.release,800)

    def test_atomic_sync_and_single_task(self):
        self.load()
        endpoint='/api/board/800'
        before=self.client.request(endpoint)
        self.assertEqual(len(before['tasks']),1)
        with patch.object(planfix,'fetch',side_effect=[('v9.0','Иное',{'999':'Другая'}),storage.Problem('Ошибка')]):
            planfix._run([800],None)
        after=self.client.request(endpoint)
        self.assertEqual(after,{**before,'error':'Ошибка'})
        with patch.object(planfix,'task_details',return_value={'name':'Проверено','status':'Релиз','updated':2,'checklist':[]}) as get:
            self.client.request('/api/sync',{'release':800,'task':'901'},202)
            for _ in range(150):
                if not planfix.progress().get('running'):break
                time.sleep(.01)
            get.assert_called_once_with('901')
        updated=self.client.request(endpoint+'/901')
        self.assertEqual(updated['tasks'][0]['status'],'Релиз')
        self.assertEqual(updated['synced'],before['synced'])
        with patch.dict(os.environ,QA_PLANFIX_RELEASES='800'), patch.object(planfix,'_begin') as begin:
            planfix.start()
            begin.assert_not_called()

    def test_profile_and_release_isolation(self):
        self.load()
        self.client.request('/api/profile',{'pinned':800,'name':'Мария','compact':True})
        self.assertEqual(self.client.request('/api/me')['preferences'],{'pinned':800,'compact':1})
        self.client.request('/api/profile',{'pinned':111,'name':'Мария'},400)
        history={'history':[{'release':'v2.11.0'},{'release':'10'},{'release':'v2.10.0'}]}
        self.assertEqual(board.report_for(history,'v2.10.0',True)['release'],'10')
        self.assertEqual(board.report_for(history,'v2.10.0',False)['release'],'v2.10.0')
        self.assertIsNone(board.report_for(history,'v2.12.0',False))

    def test_issue_projection(self):
        self.load()
        self.client.publish(self.client.preview())
        result=self.client.request('/api/board/800/901')['tasks'][0]
        self.assertEqual(len(result['issues']),1)
        self.assertEqual(len(result['checks']),1)
        self.assertEqual(result['report']['version'],1)
        self.assertNotIn('scripts',result['report'])
        self.assertNotIn('sha',result['report'])


    def test_planfix_checklist_is_authoritative(self):
        for flags,expected in [([], 'untested'),([False], 'pending'),([True,False], 'partial'),
                               ([True,True], 'ready')]:
            result=board.readiness([{'done':flag} for flag in flags])
            self.assertEqual((result['readiness'],result['completed'],result['total']),
                             (expected,sum(flags),len(flags)))
        self.assertEqual(board.readiness(None)['readiness'],'unknown')
        self.load()
        self.client.publish(self.client.preview())
        with storage.database() as db:
            db.execute("""UPDATE reports SET payload=json_set(payload,'$.verdict','ok')""")
        entry=self.client.request('/api/board/800')['tasks'][0]
        self.assertEqual(entry['report']['verdict'],'ok')
        self.assertEqual(entry['readiness'],'untested')
        with patch.object(planfix,'task_details',return_value={
                'name':'Task','status':'Разработка','updated':1,'checklist':[{'name':'Test','id':1,'done':True}]}):
            planfix.snapshot(800,'901')
        with storage.database() as db:
            db.execute("""UPDATE reports SET payload=json_set(payload,'$.verdict','fix')""")
        self.assertEqual(self.client.request('/api/board/800')['tasks'][0]['readiness'],'ready')

    def test_checklist_pagination_and_missing_flag(self):
        rows=[dict(id=n,name='Test',isDone=True) for n in range(100)]
        with patch.object(planfix,'fetch',side_effect=[rows,[dict(id=101,name='More',isDone=False)]]) as get:
            result=planfix.checklist(901)
            self.assertEqual(get.call_args.kwargs['offset'],100)
            self.assertEqual(board.readiness(result)['readiness'],'partial')
        with patch.object(planfix,'fetch',return_value=[{'id':1,'name':'No result'}]):
            with self.assertRaises(storage.Problem):
                planfix.checklist(901)

    def test_list_request_is_only_for_reading(self):
        conn=MagicMock()
        response=conn.getresponse.return_value
        response.status=200
        response.read.return_value=b'{"result":"success","items":[]}'
        with patch.object(planfix.http.client,'HTTPSConnection',return_value=conn):
            self.assertEqual(planfix.checklist(901),[])
            self.assertEqual(conn.request.call_args.args,('POST','/rest/task/901/checklist/list'))
            self.assertEqual(json.loads(conn.request.call_args.kwargs['body'])['fields'],'id,name,parent,isDone')
