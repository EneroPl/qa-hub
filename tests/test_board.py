import json
import os
import ssl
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
                                     QA_PLANFIX_TOKEN='example-token',QA_PLANFIX_RELEASES='',
                                     QA_PLANFIX_LOCAL_LINK=''))
        self.enterContext(patch.object(planfix,'_job',{}))
        self.enterContext(patch.object(planfix,'_last_manual',{}))
        self.enterContext(patch.object(server,'EXTERNAL',''))
        storage.init()
        self.client=Browser(self)
        self.entry={'id':901,'name':'Задача'}
        self.release={'result':'success','task':{'id':800,'name':'Релиз v 2.10.0','status':{'name':'В работе'},
            'customFieldData':[{'field':{'id':5}},{'field':{'id':153044,'type':17},
                                'value':[self.entry,self.entry]}]}}

    def load(self):
        with patch.object(planfix,'fetch',side_effect=[planfix.parse(self.release,800),
                {'name':'Задача','status':'Разработка','updated':1},[],[]]):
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

    def test_board_columns_use_both_snapshots_but_cards_stay_in_their_release(self):
        self.load()
        nested=dict(id=65,name='Bug: Исправление',status='Ждёт ответа', done=False)
        task=dict(name='Другая задача',status='Оценка',updated=1,treeLoaded=True,
                  subtasks=[dict(id=63,name='Тест',status='В работе',done=False,children=[nested])],checklist=[])
        with storage.database() as db:
            db.execute("INSERT INTO releases(id,tag,status,items,synced) VALUES(801,'v2.11.0','Новая',?,1)",
                       (json.dumps({'902':task}),))
        a=self.client.request('/api/board/800')
        b=self.client.request('/api/board/801')
        self.assertEqual(a['columns'],b['columns'])
        self.assertEqual(a['columns'],dict(tasks=['Оценка','Разработка'],bugs=['Ждёт ответа']))
        self.assertEqual([t['id'] for t in a['tasks']],['901'])
        self.assertEqual([t['id'] for t in b['tasks']],['902'])
        self.assertEqual(a['tasks'][0]['planfixIssues'],[])
        self.assertNotIn('columns',self.client.request('/api/board/800/901'))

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

    def test_release_with_production_date_preserves_identity_and_members(self):
        task=self.release['task']
        task.update(name='Релиз v 2.10.0, на проде с 11-12-2026 18:18',status={'name':'Архив'})
        self.load()
        release=self.client.request('/api/board/800')
        self.assertEqual((release['tag'],release['status'],release['automatic']),('v2.10.0','Архив',False))
        self.assertEqual([t['id'] for t in release['tasks']],['901'])
        task['name']='Релиз v 2.10.0-rc.1, на проде с 11.12.2026'
        self.assertEqual(planfix.parse(self.release,800)[0],'v2.10.0-rc.1')

    def test_release_title_and_membership_have_distinct_errors(self):
        task=self.release['task']
        for name in ('Проверить Релиз v 2.10.0','Релиз v 2.10.0, v 2.11.0',
                     'Релиз v 2.10.0, на проде с 11-12-2026 18:18, v2.11.0'):
            task['name']=name
            with self.subTest(name=name), self.assertRaisesRegex(storage.Problem,'назван') as err:
                planfix.parse(self.release,800)
            self.assertEqual(err.exception.status,422)
        task['name']='Релиз v 2.10.0, на проде с 11-12-2026 18:18'
        task['customFieldData']=[]
        with self.assertRaisesRegex(storage.Problem,'153044'):
            planfix.parse(self.release,800)

    def test_manual_import_error_survives_scheduled_update(self):
        planfix._job.update(running=True,started=123,automatic=False)
        with patch.object(planfix,'snapshot',side_effect=storage.Problem('Не удалось распознать версию',422)):
            planfix._run([800],None)
        planfix._job.update(running=True,started=456,automatic=True,error='',release=801)
        self.assertEqual(self.client.request('/api/sync')['release'],801)
        previous=self.client.request('/api/sync',headers={'QUERY_STRING':'started=123'})
        self.assertEqual((previous['release'],previous['running'],previous['error']),
                         (800,False,'Не удалось распознать версию'))
        self.assertEqual(self.client.request('/api/me')['releases'],[])

    def test_batch_filter_only_requests_member_ids(self):
        conn=MagicMock()
        response=conn.getresponse.return_value
        response.status=200
        members=[dict(id=n,name='Test',status=dict(name='Done')) for n in (901,902)]
        response.read.return_value=json.dumps(dict(result='success',tasks=members)).encode()
        with patch.object(planfix,'connection',return_value=conn),patch.object(planfix.time,'sleep'):
            headers=planfix.task_headers(['902','901'])
        self.assertEqual(headers['901']['status'],'Done')
        self.assertEqual(conn.request.call_args.args,('POST','/rest/task/list'))
        self.assertEqual(json.loads(conn.request.call_args.kwargs['body'])['filters'],
                         [dict(type=57,operator='equal',value=[902,901])])
        with patch.object(planfix,'fetch',return_value=members):
            with self.assertRaises(storage.Problem):
                planfix.task_headers(['901','903'])
        with patch.object(planfix,'fetch',return_value=members[:1]):
            self.assertEqual(list(planfix.task_headers(['901','902'])),['901'])

    def test_fast_sync_reloads_changed_and_nonempty_lists(self):
        members={str(n):'Test' for n in range(901,917)}
        children={n:[dict(id=n*10+i,parent=n,name='Sub',status={'name':'Выполнена'})
                     for i in range(3 if n<909 else 2)] for n in range(901,917)}
        ordinary={}
        def read(key,**opts):
            if opts.get('release'):
                return 'v2.10.0','Active',members
            if isinstance(key,tuple):
                return [dict(id=n,name='Test',status={'name':'Active'}) for n in key]
            if opts.get('children'):
                return children[int(key)]
            return ordinary.get(int(key),[])
        def refresh(fast):
            with patch.object(planfix,'fetch',side_effect=read) as get:
                planfix.snapshot(800,fast=fast)
                return get.call_count
        self.assertEqual(refresh(True),74)
        self.assertEqual(refresh(True),18)
        self.assertIn('emptyListsAsOf',self.client.request('/api/board/800'))
        children[903][1]['dateOfLastUpdate']={'datetime':'2026-12-16T08:30Z'}
        self.assertEqual(refresh(True),19)
        children[901][0]['status']['name']='В работе'
        children[901].append(dict(id=9999,parent=901,name='Bug: Extra',status={'name':'В работе'}))
        ordinary[9999]=[dict(id=7,name='Bug: Nested',isDone=False)]
        self.assertEqual(refresh(True),20)
        first=self.client.request('/api/board/800/901')['tasks'][0]
        self.assertEqual(first['readiness'],'reopened')
        self.assertEqual(len(first['planfixIssues']),2)
        ordinary[9999][0]['isDone']=True
        self.assertEqual(refresh(True),19)
        ordinary[902]=[dict(id=30,name='Found on full sync',isDone=False)]
        self.assertEqual(refresh(False),75)
        self.assertNotIn('emptyListsAsOf',self.client.request('/api/board/800'))
        self.assertEqual(self.client.request('/api/board/800/902')['tasks'][0]['readiness'],'reopened')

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

    def test_local_link_authenticates_original_host_before_requests(self):
        host='example.planfix.ru'
        context=MagicMock()
        sock=MagicMock()
        with patch.dict(os.environ,QA_PLANFIX_LOCAL_LINK='1'), \
             patch.object(planfix.socket,'AF_UNIX',1,create=True), \
             patch.object(planfix.socket,'socket',return_value=sock), \
             patch.object(planfix.ssl,'create_default_context',return_value=context):
            conn=planfix.connection(host)
            sock.connect.assert_called_once_with('/run/ygqa-planfix.sock')
            context.wrap_socket.assert_called_once_with(sock,server_hostname=host)
            self.assertEqual(conn.host,host)
            conn.close()
            context.wrap_socket.side_effect=ssl.SSLCertVerificationError('Bad host')
            with patch.object(planfix.socket,'create_connection') as direct:
                with self.assertRaises(storage.Problem) as err:
                    planfix.fetch(901)
                self.assertIn('сертификат',str(err.exception))
                direct.assert_not_called()
                sock.sendall.assert_not_called()
                sock.connect.side_effect=ConnectionRefusedError()
                fallback=planfix.connection(host)
                self.assertIs(type(fallback),planfix.http.client.HTTPSConnection)
                self.assertEqual(fallback.host,host)

    def test_profile_and_release_isolation(self):
        self.load()
        self.client.request('/api/profile',{'pinned':800,'name':'Мария','compact':True})
        self.assertEqual(self.client.request('/api/me')['preferences'],{'pinned':800,'compact':1})
        self.client.request('/api/profile',{'pinned':111,'name':'Мария'},400)
        history=[dict(task='901',release=tag) for tag in ('v2.11.0','10','v2.10.0')]
        select=board.regression.report_for
        self.assertEqual(select(history,'901','v2.10.0'),history[-1])
        self.assertIsNone(select(history,'902','v2.10.0'))
        self.assertIsNone(select(history,'901','v2.12.0'))

    def test_keep_alive_and_retry_interrupted_read(self):
        first,second=MagicMock(),MagicMock()
        for conn in (first,second):
            conn.host='example.planfix.ru'
            response=conn.getresponse.return_value
            response.status=200
            response.will_close=False
            response.length=0
            response.read.return_value=b'{"result":"success","items":[]}'
        first.request.side_effect=[None,ConnectionResetError()]
        with patch.object(planfix,'connection',side_effect=[first,second]) as connect, \
             patch.object(planfix.time,'sleep'),planfix.connection_batch():
            self.assertEqual(planfix.checklist(901),[])
            self.assertEqual(planfix.checklist(902),[])
            self.assertEqual(planfix.checklist(903),[])
            self.assertEqual(connect.call_count,2)
            self.assertEqual(first.request.call_args,second.request.call_args_list[0])
        first.close.assert_called_once()
        second.close.assert_called_once()
        self.assertIsNone(planfix._batch.conn)

    def test_retries_are_bounded_and_never_repeat_rejection(self):
        with patch.object(planfix.time,'sleep'):
            with patch.object(planfix,'connection',side_effect=TimeoutError()) as connect:
                with self.assertRaises(storage.Problem) as failure:
                    planfix.fetch(901)
                self.assertEqual(failure.exception.status,504)
                self.assertEqual(connect.call_count,3)
                self.assertTrue(connect.call_args.kwargs['direct_fallback'])
            for code in (401,403,429):
                with patch.object(planfix,'connection') as connect:
                    connect.return_value.getresponse.return_value.status=code
                    with self.assertRaises(storage.Problem):
                        planfix.fetch(901)
                    connect.assert_called_once()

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
                'name':'Task','status':'Разработка','updated':1,'treeLoaded':True,'subtasks':[],'checklist':[{'name':'Test','id':1,'done':True}]}):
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

    def test_subtask_tree_read_only_and_scoped(self):
        conn = MagicMock()
        response = conn.getresponse.return_value
        response.status = 200
        names = ['Завершенная', 'Выполненная', 'Завершённая', 'Выполнена', 'Очередь',
                 'На ревью', 'Архив', 'Не выполнена', 'В работе']
        children = [dict(id=n+1,name='Проверка',parent=dict(id=901),
                         status=dict(name=name,isActive=n==1)) for n,name in enumerate(names)]
        response.read.return_value = json.dumps(dict(result='success',tasks=children)).encode()
        with patch.object(planfix.http.client,'HTTPSConnection',return_value=conn):
            result = planfix.checklist('901',children=True)
        self.assertEqual(conn.request.call_args.args,('POST','/rest/task/list'))
        self.assertEqual(json.loads(conn.request.call_args.kwargs['body']), dict(
            fields='id,name,status,parent,description,dateOfLastUpdate,assignees',offset=0,pageSize=100,
            filters=[dict(type=307,operator='equal',value=901)]))
        self.assertEqual([s['done'] for s in result],[True]*4+[False]*5)
        self.assertEqual([s['status'] for s in result],names)
        for bad in [dict(parent=dict(id=902)),dict(status={}),dict(parent=None)]:
            with patch.object(planfix,'fetch',return_value=[{**children[0],**bad}]):
                with self.assertRaises(storage.Problem):
                    planfix.checklist(901,children=True)

    def test_readiness_transitions_in_release_and_individual_updates(self):
        def child(i, status):
            return dict(id=i,name='Подзадача',status=dict(name=status),parent={'id':901})
        def update(children, *, full=False, ordinary=None):
            calls = [dict(name='Задача',status='Выполненная',updated=2),children,ordinary or []]+[[] for c in children]
            if full:
                calls.insert(0,planfix.parse(self.release,800))
            with patch.object(planfix,'fetch',side_effect=calls) as get:
                planfix.snapshot(800,None if full else '901')
            self.assertEqual([int(c.args[0]) for c in get.call_args_list],([800] if full else [])+[901]*3+[c['id'] for c in children])
            detail=self.client.request('/api/board/800/901')['tasks'][0]
            card=self.client.request('/api/board/800')['tasks'][0]
            self.assertEqual(card['readiness'], detail['readiness'])
            return detail['readiness'],detail['completed'],detail['total']

        dev, qa, bug = child(1,'Завершенная'),child(2,'Выполненная'),child(3,'Очередь')
        self.assertEqual(update([dev],full=True),('ready',1,1))
        self.assertEqual(update([dev,qa]),('ready',2,2))
        self.assertEqual(update([dev,qa,bug],full=True),('reopened',2,3))
        self.assertEqual(update([dev,qa,bug]),('reopened',2,3))
        self.assertEqual(update([dev,qa,child(3,'Завершена')]),('ready',3,3))
        self.assertEqual(update([child(1,'В работе')]),('reopened',0,1))
        self.assertEqual(update([]),('untested',0,0))
        self.assertEqual(update([dev,bug]),('partial',1,2))
        self.assertEqual(update([bug]),('pending',0,1))
        nested = dict(id=4,name='Вложенный баг',parent={'id':5},isDone=False)
        self.assertEqual(update([dev,qa]),('ready',2,2))
        self.assertEqual(update([dev,qa],ordinary=[nested,dict(id=5,name='Проверки',isDone=True)]),('reopened',3,4))
        self.assertEqual(update([dev,qa],ordinary=[{**nested,'parent':None}]),('reopened',2,3))

    def test_nested_bugs_and_additional_checklists(self):
        self.load()
        dev=dict(id=21,parent={'id':901},name='Разработка',status={'name':'Завершенная'})
        test=dict(id=22,parent={'id':901},name='Тест',status={'name':'Выполненная'})
        bug=dict(id=23,parent={'id':22},name='Bug: Поиск',status={'name':'На ревью'})
        child=dict(id=1,name='Перепроверить',isDone=False,parent={'id':2})
        parent=dict(id=2,name='[Баг] Документ',isDone=True)
        def refresh(children,extra):
            calls=[dict(name='Задача',status='Релиз',updated=2),children,[],[],extra]+[[]]*(len(children)-2)
            with patch.object(planfix,'fetch',side_effect=calls) as get:
                planfix.snapshot(800,'901')
            self.assertEqual([c.args[0] for c in get.call_args_list[3:]],list(range(21,21+len(children))))
            return self.client.request('/api/board/800/901')['tasks'][0]
        self.assertEqual(refresh([dev,test],[])['readiness'],'ready')
        detail=refresh([bug,dev,test],[child,parent])
        self.assertEqual(detail['readiness'],'reopened')
        self.assertEqual((detail['completed'],detail['total'],detail['nested'],detail['nestedDone']),(3,5,3,1))
        self.assertEqual([b['done'] for b in detail['planfixIssues']],[False,True])
        self.assertEqual(detail['checklist'][1]['children'][0]['key'],detail['planfixIssues'][0]['key'])
        self.assertEqual(self.client.request('/api/board/800')['tasks'][0]['planfixIssues'],detail['planfixIssues'])
        bug['status']={'name':'Выполненная'}
        self.assertEqual(refresh([bug,dev,test],[child,parent])['readiness'],'reopened')
        child['isDone']=True
        self.assertEqual(refresh([bug,dev,test],[child,parent])['readiness'],'ready')
        with patch.object(planfix,'fetch',side_effect=[dict(name='Задача'),[dev,test],[],[],storage.Problem('Timeout')]):
            with self.assertRaises(storage.Problem):
                planfix.snapshot(800,'901')
        self.assertEqual(self.client.request('/api/board/800')['tasks'][0]['readiness'],'ready')

    def test_disconnected_and_cyclic_trees_are_rejected(self):
        root=dict(id=1,name='Проверки',isDone=True)
        for items in [[{**root,'parent':2}],[{**root,'parent':2},{**root,'id':2,'parent':1}]]:
            with patch.object(planfix,'fetch',return_value=items):
                with self.assertRaises(storage.Problem):
                    planfix.checklist(901)

    def test_legacy_snapshot_and_partial_failure(self):
        self.load()
        with storage.database() as db:
            db.execute("""UPDATE releases SET items=json_remove(items,'$.901.subtasks')""")
        path='/api/board/800/901'
        before=self.client.request(path)['tasks'][0]
        self.assertEqual(before['readiness'],'unknown')
        with patch.object(planfix,'fetch',side_effect=[{'name':'Task'},storage.Problem('Timeout')]):
            with self.assertRaises(storage.Problem):
                planfix.snapshot(800,'901')
        self.assertEqual(self.client.request(path)['tasks'][0],before)
