"""Only synthetic releases and accounts in an isolated database."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from app import planfix, server, storage, taskbook
from test_hub import Browser

BOOK='/api/taskbook'
SUB=BOOK+'/subscription'
READ=BOOK+'/read'
SYNC=BOOK+'/sync'
ON=dict(release=800,task='901',subscribe=True)


class TaskbookTests(unittest.TestCase):
    def setUp(self):
        tmp=Path(self.enterContext(tempfile.TemporaryDirectory()))
        for mod in (server,storage):
            for key,value in dict(DATA=tmp,FILES=tmp/'files',TEMP=tmp/'inbox').items():
                if hasattr(mod,key):
                    self.enterContext(patch.object(mod,key,value))
        self.enterContext(patch.object(server,'EXTERNAL',''))
        self.enterContext(patch.object(planfix,'_job',{}))
        self.enterContext(patch.object(planfix,'_book_results',{}))
        self.enterContext(patch.object(planfix,'_book_queue',{}))
        self.enterContext(patch.object(planfix,'enabled',return_value=True))
        server.attempts.clear()
        storage.init()
        self.user=Browser(self)
        self.dev=dict(id=600,name='ФРОНТ: Встречи',status='В работе',done=False)
        self.test=dict(id=601,name='34 Встречи',status='Очередь',done=False)
        self.task=dict(name='Встречи',status='Разработка',treeLoaded=True,updated=5,subtasks=[self.dev],checklist=[])
        self.members={'901':self.task}
        self.sync()

    def sync(self,status='В работе',rid=800,single=None):
        tag='v3.34.0' if rid==800 else 'v3.35.0'
        with patch.object(planfix,'fetch',return_value=(tag,status,self.members)),\
             patch.object(planfix,'task_headers',return_value={}),\
             patch.object(planfix,'task_details',side_effect=lambda key,*a:json.loads(json.dumps(self.members[key]))):
            planfix.snapshot(rid,single,automatic=not single)

    def notices(self,show='all',user=None):
        return (user or self.user).request(BOOK,headers={'QUERY_STRING':'show='+show})['events']

    def wait_for_sync(self):
        for _ in range(250):
            result=self.user.request(SYNC)
            if not result['running']:
                return result
            time.sleep(.02)
        self.fail('Taskbook refresh did not finish')

    def test_viewer_has_no_taskbook_after_role_change(self):
        from app import live
        creds=dict(login='member',password='private-test-only')
        self.user.request('/api/password',dict(password=creds['password']))
        self.user.request('/api/users',dict(**creds,name='Member',role='tester'))
        member=Browser(self)
        member.request('/api/login',creds)
        uid=member.request('/api/me')['user']['id']
        member.request(SUB,ON)
        key=server.uid_key(member.cookie.split('=',1)[1])
        with storage.database() as db:
            self.assertIsNotNone(live.session(db,key))
        self.user.request('/api/users',dict(id=uid,role='viewer'))
        member.request(BOOK,None,401)
        member.request('/api/login',creds)
        with storage.database() as db:
            self.assertIsNone(live.session(db,key))
            self.assertIsNone(live.session(db,server.uid_key(member.cookie.split('=',1)[1])))
        for path in (BOOK,BOOK+'/unread',SYNC,'/api/inbox','/api/inbox/1','/api/board/800/901/test-context'):
            member.request(path,None,403)
        for path,body in [(SUB,ON),(SUB,dict(ON,subscribe=False)),(READ,dict(id=1,read=True)),
                          (SYNC,{}),('/api/profile',dict(autoSubscribe=True)),('/api/codex',dict(action='create')),
                          ('/api/sync',dict(release=800)),('/api/inbox/1',dict(task='901'))]:
            member.request(path,body,403)
        member.request('/api/profile',dict(name='Reader',pinned=800,compact=True))
        self.task.update(status='Выполненная')
        self.sync()
        account=member.request('/api/me')
        self.assertEqual(account['preferences']['pinned'],800)
        self.assertEqual(account['unread'],0)
        self.assertIsNone(account['taskbookSocket'])
        self.assertIsNone(account['autoFollow'])
        self.assertNotIn('subscribed',member.request('/api/board/800')['tasks'][0])
        task=member.request('/api/board/800/901')
        self.assertNotIn('subscribed',task)
        self.assertNotIn('requestStamp',task)
        self.user.request('/api/users',dict(id=uid,role='tester'))
        member.request('/api/login',creds)
        self.assertEqual(self.notices(user=member),[])
        self.assertTrue(member.request('/api/board/800/901')['subscribed'])

    def test_manual_subscription_resumes_with_one_handoff_and_keeps_history(self):
        from app import live
        self.task.update(status='Выполненная')
        self.sync()
        self.user.request(SUB,ON)
        first=self.notices()[0]['id']
        self.sync('Выполненная')
        self.assertEqual(self.notices(),[])
        self.assertFalse(self.user.request('/api/board/800/901')['subscribed'])
        self.assertEqual(self.user.request('/api/me')['unread'],0)
        self.user.request(READ,dict(id=first,read=True),404)
        self.user.request(SYNC,{},409)
        with storage.database() as db:
            self.assertEqual(live.state(db,1)['keys'],[])
        self.test.update(status='В ретест')
        self.task['subtasks'].append(self.test)
        self.sync('Выполненная')
        self.sync()
        self.sync()
        self.assertEqual(len(self.user.request(BOOK)['tasks']),1)
        self.assertEqual([n['kind'] for n in self.notices()],['retest','first'])
        self.assertEqual(self.notices()[1]['id'],first)
        self.sync('Выполнена')
        self.sync()
        self.assertEqual(len(self.notices()),2)
        self.sync('Выполненная')
        self.user.request(SUB,dict(ON,subscribe=False))
        self.sync()
        self.assertFalse(self.user.request(BOOK)['tasks'])

    def test_archive_and_removed_tasks_do_not_resume(self):
        self.user.request(SUB,ON)
        self.sync('Выполненная')
        self.sync('Архив')
        self.sync()
        self.assertFalse(self.user.request(BOOK)['tasks'])
        self.user.request(SUB,ON)
        self.sync('Выполненная')
        self.members.clear()
        self.sync('Выполненная')
        self.members['901']=self.task
        self.sync()
        self.assertFalse(self.user.request(BOOK)['tasks'])

    def test_testing_columns_and_personal_priority(self):
        self.user.request(SUB,ON)
        def stage(status):
            self.sync()
            rows=self.user.request(BOOK)['tasks']
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]['qaStatus'],status)
            return rows[0]
        self.task['subtasks'].append(self.test)
        stage('Ожидание')
        self.test.update(status='В работе')
        stage('Тестирую')
        self.dev.update(status='Выполненная',done=True)
        self.test.update(status='Очередь')
        stage('На тест')
        self.test.update(status='В ретест')
        stage('На ретест')
        bug=dict(id=703,name='Bug: Ширина',status='На ревью',done=False)
        self.test.update(done=True,status='Выполненная',children=[bug])
        self.assertEqual(stage('Ожидание')['bugCounts'],{'На ревью':1})
        bug.update(done=True,status='Выполненная')
        stage('Проверено')
        self.task['subtasks'].append(dict(id=602,name='Тест: Второй',status='В ретест',done=False))
        stage('На ретест')
        sample=dict(self.task,assignments={'601':{'id':'user:7'},'602':{'id':'user:8'}})
        card=taskbook.card(dict(id=800,tag='v3.34.0'),'901',sample,0,'user:7')
        self.assertTrue(card['personal'])
        self.assertEqual(card['qaStatus'],'Проверено')
        sample['treeLoaded']=False
        self.assertEqual(taskbook.card(dict(id=800,tag='v3.34.0'),'901',sample,0)['qaStatus'],'Ожидание')

    def test_scoped_refresh_queued_and_partial_failure(self):
        self.user.request(SYNC,{},409)
        self.members.update({'902':self.task,'903':self.task})
        self.sync()
        self.sync(rid=801)
        self.user.request(SUB,ON)
        self.user.request(SUB,dict(ON,task='902'))
        self.user.request(SUB,dict(ON,task='903',release=801))
        self.assertEqual([t['subscribed'] for t in self.user.request('/api/board/800')['tasks']],[True,True,False])
        self.dev.update(status='Выполненная',done=True)
        def read_task(key,header):
            if key=='902':
                raise storage.Problem('Ошибка',502)
            return self.task.copy()
        def read_release(rid,release):
            return ('v3.34.0' if rid==800 else 'v3.35.0'),'В работе',self.members
        with patch.object(planfix,'fetch',side_effect=read_release),\
             patch.object(planfix,'task_headers',return_value={}),\
             patch.object(planfix,'task_details',side_effect=read_task) as fetch:
            planfix._job.update(running=True,automatic=True)
            first=self.user.request(SYNC,dict(release=801,task='902'),202)
            self.assertTrue(first['waiting'])
            self.assertEqual(first['total'],3)
            self.assertEqual(self.user.request(SYNC,{},202)['started'],first['started'])
            planfix._job.update(running=False)
            result=self.wait_for_sync()
            self.assertEqual([c.args[0] for c in fetch.call_args_list],['901','902','903'])
        self.assertEqual(result['done'],3)
        self.assertEqual(result['failed'],['902'])
        self.assertEqual(self.user.request(BOOK)['unread'],2)
        self.assertEqual({t['id']:t['status'] for t in self.user.request(BOOK)['tasks']},
                         {'901':'Выполненная','902':'В работе','903':'Выполненная'})
        self.assertEqual(self.user.request('/api/board/800/903')['tasks'][0]['completed'],0)
        self.assertNotIn('failed',self.user.request('/api/sync'))

    def test_refresh_checks_membership_and_closed_releases(self):
        self.sync(rid=801)
        self.user.request(SUB,ON)
        self.user.request(SUB,dict(ON,release=801))
        with patch.object(planfix,'fetch',side_effect=[('v3.34.0','В работе',{}),('v3.35.0','Архив',self.members)]),\
             patch.object(planfix,'task_details',return_value=self.task) as detail:
            self.user.request(SYNC,{},202)
            self.wait_for_sync()
            # Archiving takes the same final full snapshot as closing a release.
            detail.assert_called_once_with('901',None,None)
        self.assertFalse(self.user.request('/api/board/801')['automatic'])
        self.assertFalse(self.user.request(BOOK)['tasks'])
        self.assertTrue(self.user.request('/api/board/801')['subscriptionClosed'])

    def test_taskbook_does_not_freeze_a_partial_final_release(self):
        previous=self.user.request('/api/sync')
        self.user.request(SUB,ON)
        self.members['902']=self.task
        with patch.object(planfix,'fetch',return_value=('v3.34.0','Завершённая',self.members)) as root,\
             patch.object(planfix,'task_headers',return_value={}),\
             patch.object(planfix,'task_details',return_value=self.task) as details:
            self.user.request(SYNC,{},202)
            self.assertFalse(self.wait_for_sync()['error'])
            root.assert_called_once_with(800,release=True)
            self.assertEqual([c.args[0] for c in details.call_args_list],['901','902'])
        self.assertFalse(self.user.request(BOOK)['tasks'])
        self.assertEqual(len(self.user.request('/api/board/800')['tasks']),2)
        self.assertEqual(self.user.request('/api/sync'),previous)

    def test_primary_transition_and_subscription_idempotence(self):
        self.user.request(SUB,ON)
        self.assertTrue(self.user.request('/api/board/800/901')['subscribed'])
        self.dev.update(status='На ревью')
        self.sync()
        self.assertFalse(self.notices())
        self.dev.update(done=True,status='Выполненная')
        self.sync(single='901')
        self.sync()
        self.user.request(SUB,ON)
        storage.init()
        self.sync()
        data=self.user.request(BOOK)
        self.assertEqual(len(data['tasks']),1)
        self.assertEqual(data['tasks'][0]['status'],'Выполненная')
        self.assertEqual(data['tasks'][0]['tests'],[])
        self.assertEqual([e['kind'] for e in data['events']],['first'])
        self.assertEqual(self.user.request(BOOK+'/unread'),{'unread':1})
        self.assertEqual(self.user.request('/api/me')['unread'],1)
        key=data['events'][0]['id']
        for _ in range(2):
            self.assertEqual(self.user.request(READ,dict(id=key,read=True)),{'unread':0})
        self.assertFalse(self.notices('unread'))
        self.assertEqual(self.notices()[0]['id'],key)
        self.assertTrue(self.notices()[0]['read'])
        self.user.request(READ,dict(id=key,read=False))
        self.assertEqual(len(self.notices('unread')),1)
        self.user.request(SUB,{**ON,'subscribe':False})
        self.assertFalse(self.user.request(BOOK)['tasks'])
        self.assertFalse(self.notices())
        self.assertFalse(self.user.request('/api/board/800/901')['subscribed'])

    def test_multiple_development_tasks_and_no_qa(self):
        self.user.request(SUB,ON)
        backend=dict(id=700,name='Бэк: Встречи',status='Очередь',done=False)
        self.task['subtasks'].append(backend)
        self.dev.update(done=True,status='Завершенная')
        for status in ('Очередь','В работе','На паузе','На ревью'):
            backend.update(status=status)
            self.sync()
            self.assertEqual(self.user.request(BOOK)['tasks'][0]['status'],status)
            self.assertFalse(self.notices())
        backend.update(done=True,status='Выполненная')
        self.sync()
        self.assertEqual(self.user.request(BOOK)['tasks'][0]['status'],'Выполненная')
        self.assertEqual(len(self.notices()),1)

    def test_retest_requires_test_subtask_and_preserves_development_status(self):
        self.user.request(SUB,ON)
        self.dev.update(status='На ревью')
        self.task['subtasks'].append(self.test)
        self.task.update(status='Выполнена')
        self.sync()
        self.assertFalse(self.notices())
        self.test['children']=[dict(id=605,name='Bug: Ошибка',status='В ретест',done=False)]
        for status in ('В работе','На ревью','На паузе'):
            self.test.update(status=status)
            self.sync()
        self.assertFalse(self.notices())
        self.test.update(status='В ретест')
        self.sync()
        self.sync(single='901')
        data=self.user.request(BOOK)
        self.assertEqual([e['kind'] for e in data['events']],['retest'])
        self.assertEqual(data['tasks'][0]['status'],'На ревью')
        self.assertEqual(data['tasks'][0]['tests'],['В ретест'])
        self.assertEqual(data['tasks'][0]['openBugs'],1)
        self.test.update(status='В работе',name='ТЕСТ: Встречи')
        self.task.update(status='Разработка')
        self.sync()
        self.test.update(status='В ретест')
        self.sync()
        self.assertEqual(len(self.notices()),2)
        self.task.update(status='Выполненная',subtasks=[self.dev])
        self.sync()
        self.assertEqual(len(self.notices()),2)

    def test_parallel_retests_and_failure_do_not_duplicate_notifications(self):
        self.user.request(SUB,ON)
        self.test.update(status='В ретест')
        self.task['subtasks'].append(self.test)
        self.sync()
        self.task['subtasks'].append(dict(self.test,id=705,name='Тест: мобильная версия'))
        self.sync()
        self.task['subtasks'].reverse()
        self.sync()
        self.assertEqual([e['kind'] for e in self.notices()],['retest','retest'])
        self.assertIn('705',self.notices()[0]['reason'])
        with patch.object(planfix,'fetch',side_effect=storage.Problem('Ошибка')):
            planfix._run([800],None)
        self.assertEqual(len(self.notices()),2)
        self.assertEqual(self.user.request(BOOK)['stale'],['v3.34.0'])

    def test_active_handoff_on_subscribe_release_isolation_and_removal(self):
        self.task.update(status='Выполненная')
        self.sync()
        self.sync(rid=801)
        self.user.request(SUB,ON)
        self.user.request(SUB,{**ON,'release':801})
        self.assertEqual(len(self.notices()),2)
        self.sync('Архив')
        self.assertFalse(planfix.scheduled('Архив'))
        self.assertEqual([t['release'] for t in self.user.request(BOOK)['tasks']],[801])
        self.assertEqual([e['release'] for e in self.notices()],[801])
        self.assertTrue(self.user.request('/api/board/800/901')['subscriptionClosed'])
        self.user.request(SUB,ON,409)
        self.members={}
        self.sync(rid=801)
        self.assertFalse(self.user.request(BOOK)['tasks'])
        self.assertFalse(self.notices())
        self.user.request(SUB,{**ON,'release':801},404)
        for status in ('Завершённая','Архив','Выполненная','Выполнена'):
            self.assertTrue(taskbook.closed(status))
        self.assertFalse(taskbook.closed('Тестирование'))

    def test_cannot_read_or_modify_another_users_chronicle(self):
        password='private-test-only'
        self.user.request('/api/password',dict(password=password))
        creds=dict(login='reader',password=password)
        self.user.request('/api/users',dict(**creds,name='Reader',role='tester'))
        other=Browser(self)
        other.request('/api/login',creds)
        self.user.request(SUB,ON)
        self.task.update(status='Выполненная')
        self.sync()
        self.assertFalse(other.request(BOOK)['tasks'])
        self.assertFalse(other.request('/api/board/800/901')['subscribed'])
        self.assertFalse(other.request('/api/board/800')['tasks'][0]['subscribed'])
        planfix._book_results[1]=dict(failed=['901'])
        self.assertFalse(other.request(SYNC))
        self.assertFalse(other.request(BOOK)['sync'])
        other.request(SYNC,{'uid':1},409)
        with storage.database() as db,self.assertRaises(storage.Problem) as error:
            planfix.request_book(db,dict(id=1,role='viewer'))
        self.assertEqual(error.exception.status,403)
        key=self.notices()[0]['id']
        other.request(READ,dict(id=key,read=True),404)
        other.request(SUB,{**ON,'uid':1})
        other.request(READ,dict(id=self.notices(user=other)[0]['id'],read=True))
        self.assertEqual(self.user.request(BOOK)['unread'],1)
        self.assertEqual(other.request(BOOK)['unread'],0)
        Browser(self).request(BOOK,None,401)
        token=self.user.request('/api/codex',dict(action='create'))['token']
        Browser(self).request(SUB,ON,403,{'HTTP_X_QA_CODEX':token})
        Browser(self).request(SYNC,{},403,{'HTTP_X_QA_CODEX':token})
        uid=other.request('/api/me')['user']['id']
        self.user.request('/api/users/delete',dict(id=uid,login='reader',confirmed=True))
        with storage.database() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM subscriptions').fetchone()[0],1)
            self.assertEqual(db.execute('SELECT count(*) FROM chronicle').fetchone()[0],1)
        self.user.request(SUB,{**ON,'subscribe':'false'},400)
        self.user.request(SUB,{**ON,'task':'999'},404)
        self.user.request(READ,dict(id=key,read='yes'),400)
        self.user.request(BOOK,None,400,{'QUERY_STRING':'show=unknown'})

    def test_assignment_is_not_a_start_or_an_acknowledgement(self):
        self.user.request('/api/planfix/accounts',dict(id=1,employee='user:55'))
        self.user.request('/api/profile',dict(name='Admin',autoSubscribe=True,employee='user:55'))
        self.test.update(status='В работе')
        self.task['subtasks'].append(self.test)
        self.task['assignments']={'601':dict(id='user:55',name='QA')}
        def stage(expected):
            self.sync()
            page=self.user.request(BOOK)
            self.assertEqual(page['tasks'][0]['qaStatus'],expected)
            return page
        page=stage('На тест')
        self.assertTrue(page['events'][0]['added'])
        self.user.request(READ,dict(id=page['events'][0]['id'],read=True))
        stage('На тест')
        self.dev.update(done=True,status='Выполненная')
        self.test.update(status='Очередь')
        stage('На тест')
        self.test.update(status='В работе')
        stage('Тестирую')
        stage('Тестирую')
        self.test.update(status='В ретест')
        stage('На ретест')
        self.test.update(status='Выполненная',done=True)
        stage('Проверено')
        self.test.update(status='В работе',done=False,children=[dict(id=705,name='Проверил',done=True)])
        stage('Тестирую')

    def test_automatic_assignment_scope_transfers_and_opt_out(self):
        from app import follows,live
        accounts='/api/planfix/accounts'
        prefs='/api/profile'
        one,two='user:55','user:66'
        self.user.request('/api/password',dict(password='qa-test-only'))
        creds=dict(login='qa2',password='qa-test-only')
        self.user.request('/api/users',dict(**creds,name='QA Tester',role='tester'))
        other=Browser(self)
        uid=other.request('/api/login',creds)['id']
        other.request(accounts,None,403)
        other.request(accounts,dict(id=uid,employee=one),403)
        self.user.request(accounts,dict(id=1,employee='contact:55'),400)
        self.user.request(accounts,dict(id=1,employee=one))
        self.user.request(accounts,dict(id=uid,employee=one),409)
        self.user.request(accounts,dict(id=uid,employee=two))
        self.user.request(prefs,dict(name='Admin',autoSubscribe=True,employee=two),409)
        self.test.update(status='В ретест',children=[dict(id=700,name='Bug: mail',status='В работе',done=False)])
        self.task['subtasks'].append(self.test)
        self.task['assignments']={'601':dict(id=one,name='First'),'600':dict(id=two,name='Second'),
                                  '700':dict(id=two,name='Second')}
        self.sync()
        self.assertFalse(self.user.request(BOOK)['tasks'])
        self.assertEqual(self.user.request(accounts),[dict(id=one,name='First')])
        self.assertNotIn(one,json.dumps(other.request('/api/board/800/901')))
        self.user.request(prefs,dict(name='Admin',autoSubscribe=True,employee=one))
        other.request(prefs,dict(name='Tester',autoSubscribe=True,employee=two))
        self.assertTrue(self.user.request(BOOK)['tasks'][0]['automatic'])
        self.assertEqual([(n['kind'],n['added']) for n in self.notices()],[('retest',True)])
        self.assertFalse(other.request(BOOK)['tasks'])
        with storage.database() as db:
            self.assertEqual(live.state(db,1)['keys'],['800/901'])
            self.assertFalse(live.state(db,uid)['keys'])
        self.sync()
        self.task['assignments'].pop('601')
        self.sync()
        self.assertEqual(len(self.notices()),1)
        self.task['assignments']['601']=dict(id=two,name='Second')
        self.sync()
        self.assertFalse(self.user.request(BOOK)['tasks'])
        self.assertEqual(len(self.notices(user=other)),1)
        other.request(SUB,dict(ON,subscribe=False))
        self.sync()
        self.assertFalse(other.request(BOOK)['tasks'])
        other.request(SUB,ON)
        self.task['assignments']['601']=dict(id=one,name='First')
        self.sync()
        other.request(prefs,dict(name='Tester',autoSubscribe=False,employee=two))
        self.assertFalse(other.request(BOOK)['tasks'][0]['automatic'])
        self.user.request(prefs,dict(name='Admin',autoSubscribe=False,employee=one))
        self.assertFalse(self.user.request(BOOK)['tasks'])
        self.user.request(prefs,dict(name='Admin',autoSubscribe=True,employee=one))
        self.assertEqual(len(self.notices()),1)
        self.user.request(accounts,dict(id=1,employee=None,previous=one))
        self.assertFalse(self.user.request(BOOK)['tasks'])
        self.assertFalse(self.user.request('/api/me')['autoFollow']['enabled'])
        self.sync('Архив')
        self.assertFalse(other.request(BOOK)['tasks'])

    def test_new_assignments_are_durable_and_distinct_from_test_handoffs(self):
        from app import follows,live
        self.user.request('/api/planfix/accounts',dict(id=1,employee='user:55'))
        self.user.request('/api/profile',dict(name='QA',autoSubscribe=True,employee='user:55'))
        self.user.request(SUB,ON)
        self.task['subtasks'].append(self.test)
        self.task['assignments']={'601':dict(id='user:55',name='Someone')}
        self.members['902']=dict(self.task,name='Another task')
        self.members['903']=dict(self.task,name='Third task')
        self.sync()
        with storage.database() as db:
            first=live.state(db,1)
            self.assertEqual(first['keys'],['800/901','800/902','800/903'])
            self.assertEqual(first['unread'],2)
            follows.reconcile(db)
            self.assertEqual(live.state(db,1),first)
        self.sync()
        notices=self.notices('unread')
        self.assertCountEqual([(n['task'],n['kind'],n['added']) for n in notices],
                              [('902','added',True),('903','added',True)])
        for n in notices:
            self.user.request(READ,dict(id=n['id'],read=True))
        self.sync()
        self.assertFalse(self.notices('unread'))
        self.assertEqual(len(self.notices()),2)
        self.members['902']['subtasks']=[self.dev,dict(self.test,status='В ретест')]
        self.sync()
        self.assertEqual([(n['task'],n['kind'],n['added']) for n in self.notices('unread')],
                         [('902','retest',False)])
        self.user.request(SUB,dict(ON,task='902',subscribe=False))
        self.sync()
        self.assertEqual([n['task'] for n in self.notices()],['903'])
        self.sync('Архив')
        self.assertFalse(self.notices())

    def test_live_assignment_after_commit_without_minute_scan(self):
        import asyncio
        from unittest.mock import AsyncMock
        from app import follows,live
        self.user.request('/api/planfix/accounts',dict(id=1,employee='user:55'))
        self.user.request('/api/profile',dict(name='QA',autoSubscribe=True,employee='user:55'))
        self.task['subtasks'].append(self.test)
        self.task['assignments']={'601':dict(id='user:55',name='Someone')}
        with storage.database() as db:
            db.execute('INSERT INTO sessions VALUES(?,?,?)',('demo',1,int(time.time())+3600))

        async def exercise():
            inbox=asyncio.Queue()
            ws=AsyncMock()
            ws.session_key='demo'
            ws.recv.side_effect=asyncio.Event().wait
            ws.send.side_effect=inbox.put
            connection=asyncio.create_task(live.stream(ws))
            async def receive():
                return json.loads(await asyncio.wait_for(inbox.get(),timeout=3))
            try:
                self.assertFalse((await receive())['keys'])
                with patch.object(follows,'reconcile') as run:
                    follows.cleanup_tick()
                    run.assert_not_called()
                await asyncio.to_thread(self.sync)
                first=await receive()
                self.assertEqual(first['added'],['800/901'])
                self.assertEqual(first['unread'],1)
                self.assertEqual([n['kind'] for n in self.notices()],['added'])
                self.test['status']='В ретест'
                await asyncio.to_thread(self.sync,single='901')
                second=await receive()
                self.assertEqual(second['unread'],2)
                self.assertFalse(second['added'])
                self.assertNotEqual(second['versions'],first['versions'])
                self.task['assignments']['601']=None
                await asyncio.to_thread(self.sync)
                final=await receive()
                self.assertEqual(final['removed'],['800/901'])
                self.assertFalse(final['keys'])
                self.assertEqual(final['unread'],0)
                self.assertTrue(inbox.empty())
            finally:
                connection.cancel()
                await asyncio.gather(connection,return_exceptions=True)
        with patch.object(live,'FALLBACK_SECONDS',120):
            asyncio.run(exercise())
        self.assertFalse(live._listeners)

    def test_failed_release_write_does_not_signal_dashboard(self):
        from app import live
        self.user.request(SUB,ON)
        with storage.database() as db:
            before=live.state(db,1)
        with patch.object(live,'release_committed') as signal:
            with patch.object(taskbook,'observe',side_effect=RuntimeError('abort snapshot')):
                with self.assertRaises(RuntimeError):
                    self.sync('Архив')
            signal.assert_not_called()
        with storage.database() as db:
            self.assertEqual(live.state(db,1),before)

    def test_assignment_mapping_is_strict_and_private(self):
        person=dict(id='user:55',name='QA')
        for group in (dict(users=[person,person]),dict(users=[person],groups=[1]),
                      dict(users=[person],contacts=[1]),dict(users=['contact:1']),dict()):
            self.assertIsNone(planfix.assignee(group))
        child=dict(id=601,parent=dict(id=901),name='ТЕСТ',status={'name':'В работе'},
                   assignees=dict(users=[person],groups=[]))
        with patch.object(planfix,'fetch',side_effect=[[child],[],[]]):
            row=planfix.task_details('901',dict(name='Task',status='В работе'))
        self.assertEqual(row['assignments'],{'601':person})
        self.assertNotIn('user:',str(row['subtasks']))
