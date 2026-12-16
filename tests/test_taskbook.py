"""Only synthetic releases and accounts in an isolated database."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import planfix, server, storage, taskbook
from test_hub import Browser

BOOK='/api/taskbook'
SUB=BOOK+'/subscription'
READ=BOOK+'/read'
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
        self.assertTrue(planfix.scheduled('Архив'))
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
        key=self.notices()[0]['id']
        other.request(READ,dict(id=key,read=True),404)
        other.request(SUB,{**ON,'uid':1})
        other.request(READ,dict(id=self.notices(user=other)[0]['id'],read=True))
        self.assertEqual(self.user.request(BOOK)['unread'],1)
        self.assertEqual(other.request(BOOK)['unread'],0)
        Browser(self).request(BOOK,None,401)
        token=self.user.request('/api/codex',dict(action='create'))['token']
        Browser(self).request(SUB,ON,403,{'HTTP_X_QA_CODEX':token})
        uid=other.request('/api/me')['user']['id']
        self.user.request('/api/users/delete',dict(id=uid,login='reader',confirmed=True))
        with storage.database() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM subscriptions').fetchone()[0],1)
            self.assertEqual(db.execute('SELECT count(*) FROM chronicle').fetchone()[0],1)
        self.user.request(SUB,{**ON,'subscribe':'false'},400)
        self.user.request(SUB,{**ON,'task':'999'},404)
        self.user.request(READ,dict(id=key,read='yes'),400)
        self.user.request(BOOK,None,400,{'QUERY_STRING':'show=unknown'})
