"""Only synthetic observations. No network or shared QA files."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import planfix, quality, server, storage
from test_hub import Browser
from test_markdown import REPORT, QA, MD


class QualityTests(unittest.TestCase):
    def setUp(self):
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        for mod in (server,storage):
            for key,value in dict(DATA=root,FILES=root/'files',TEMP=root/'inbox').items():
                if hasattr(mod,key):
                    self.enterContext(patch.object(mod,key,value))
        self.enterContext(patch.object(server,'EXTERNAL',''))
        self.enterContext(patch.object(planfix,'_job',{}))
        self.enterContext(patch.dict(os.environ,QA_PLANFIX_TOKEN='example',QA_PLANFIX_ORIGIN='https://example.planfix.ru'))
        storage.init()
        self.c=Browser(self)
        self.release='В работе'
        self.task=dict(name='Встречи',status='Тестирование',updated=1,treeLoaded=True,
                       subtasks=[dict(name='Тест',id=20,status='Выполненная',done=True)],checklist=[])
        self.bug=dict(name='Bug: Две встречи вместо одной',description='Дубль',status='В работе',id=45,done=False)
        self.data={'901':self.task}
        self.tag='v2.10.0'

    def snapshot(self,rid=800,task=None,auto=False):
        with patch.object(planfix,'fetch',return_value=(self.tag,self.release,self.data)),\
             patch.object(planfix,'task_headers',return_value={}),\
             patch.object(planfix,'task_details',side_effect=lambda tid,*args:json.loads(json.dumps(self.data[tid]))):
            planfix.snapshot(rid,task,automatic=auto)

    def report(self,query=''):
        return self.c.request('/api/quality/800',headers={'QUERY_STRING':query})

    def task_view(self):
        return self.c.request('/api/board/800/901')['tasks'][0]

    def test_qa_changes_advance_only_the_release_qa_revision(self):
        from test_markdown import BASE
        self.snapshot()
        self.tag='v2.11.0'
        self.snapshot(801)
        state=lambda rid=800:self.c.request(f'/api/quality/{rid}/state')
        def verify(n):
            self.assertEqual(state(),dict(seq=1,error='',qaSeq=n))
            self.assertEqual(state(801)['qaSeq'],0)
            self.assertEqual(self.c.request('/api/board/800')['monitor']['qaSeq'],n)
            self.assertEqual(self.c.request('/api/board/800/901')['monitor']['qaSeq'],n)
            self.assertEqual(self.report()['qaSeq'],n)
            self.assertEqual(self.report()['events'],[])
        verify(0)
        self.c.request(QA,REPORT,headers=MD)
        verify(1)
        self.c.request(QA,REPORT,headers=MD)
        verify(1)
        key=self.task_view()['issues'][0]['key']
        for n,action in enumerate(('dismiss','restore'),2):
            self.c.request('/api/qa-issue',dict(release=800,task='901',key=key,action=action))
            verify(n)
        plan=self.c.request(BASE+'plan.md')
        headers={**MD,'HTTP_IF_MATCH':self.c.headers['ETag']}
        self.c.request(BASE+'plan.md',plan,headers=headers)
        verify(4)
        with patch('app.regression.generate',side_effect=AssertionError('saved plan rebuilt')):
            plan=self.c.request(BASE+'plan.md')
        current={**MD,'HTTP_IF_MATCH':self.c.headers['ETag']}
        run=plan.replace(b'- [ ]',b'- [x]')
        self.c.request(BASE+'results.md',run,409,headers)
        verify(4)
        self.c.request(BASE+'results.md',run,headers=current)
        verify(5)
        self.c.request(BASE+'results.md',run,409,current)
        verify(5)

    def test_directory_reuse_and_column_index_backfill(self):
        self.snapshot()
        old=self.c.request('/api/me')
        headers={'HTTP_X_QA_DIRECTORY':old['directoryStamp']}
        self.assertIsNone(self.c.request('/api/me',headers=headers)['releases'])
        self.task.update(status='Оценка')
        self.snapshot(801)
        self.assertEqual(len(self.c.request('/api/me',headers=headers)['releases']),2)
        before=self.c.request('/api/board/800')
        self.assertIn('Оценка',before['columns']['tasks'])
        with storage.database() as db:
            db.execute('DELETE FROM release_index WHERE rid=801')
        storage.init()
        self.assertEqual(self.c.request('/api/board/800'),before)
        self.task.update(status='Разработка')
        self.snapshot(801)
        self.assertNotIn('Оценка',self.c.request('/api/board/800')['columns']['tasks'])

    def test_daily_moscow_and_repeated_transitions(self):
        with patch.object(quality.time,'time',return_value=1797440400):
            self.snapshot()
            self.assertEqual(self.report()['counts'],{})
            self.assertEqual(self.report()['days'][0]['ready'],1)
            self.task['subtasks'].append(self.bug)
            self.snapshot(task='901')
            self.assertEqual(self.report()['counts'],{'returned':1,'found':1})
            self.snapshot()
            self.assertEqual(self.report('period=last')['events'],[])
            self.assertEqual(len(self.report()['days']),1)
            self.assertEqual(self.report()['days'][0]['ready'],0)
        with patch.object(quality.time,'time',return_value=1797440400+86400):
            self.bug.update(done=True,status='Выполненная')
            self.snapshot()
            self.bug.update(done=False,status='В работе')
            self.snapshot()
            self.snapshot()
            result=self.report()
            self.assertEqual(result['counts'],dict(ready=1,returned=2,found=1,fixed=1,reopened=1))
            self.assertEqual(result['planfix'],1)
            self.assertEqual(len(result['days']),2)
            self.assertEqual(len(self.report('kind=returned')['events']),2)
            self.assertEqual(result['events'][0]['issue'],'pf-task-45')
            storage.init()
            self.assertEqual(result,self.report())

    def test_baseline_removal_return_and_failure(self):
        self.task['checklist'].append(dict(name='Баг: Проблема',id=45,done=False))
        self.task['subtasks'].append(self.bug)
        self.snapshot()
        first=self.report()
        self.assertEqual((first['baseline'],first['planfix'],first['events']),(2,2,[]))
        with patch.object(planfix,'fetch',side_effect=storage.Problem('Ошибка')):
            planfix._run([800],None)
        self.assertEqual(self.report(),first)
        self.data={}
        self.snapshot()
        self.assertEqual((self.report()['tasks'],self.report()['ever']),(0,1))
        self.assertEqual(self.report()['events'][0]['kind'],'removed')
        self.assertFalse(self.report()['events'][0]['available'])
        self.data={'901':self.task}
        self.snapshot()
        result=self.report()
        self.assertEqual(result['planfix'],2)
        self.assertEqual(result['counts'],dict(removed=1,added=1,restored=2))

    def test_match_after_publish_then_rename_and_retest(self):
        self.snapshot()
        self.c.request(QA,REPORT,headers=MD)
        self.assertEqual(len(self.task_view()['issues']),1)
        self.assertEqual(self.report()['qa'],1)
        self.task['subtasks'].append(self.bug)
        self.snapshot()
        task=self.task_view()
        self.assertEqual(task['issues'],[])
        self.assertEqual(task['report']['bugs'],0)
        self.assertEqual(task['report']['linked'],1)
        self.assertEqual(task['checklist'][1]['reports'][0]['version'],1)
        self.assertEqual(self.report()['qa'],0)
        self.assertEqual(self.report()['planfix'],1)
        self.assertEqual(self.c.request(QA),REPORT)
        plan=self.c.request('/api/releases/800/regression/plan.md').decode()
        self.assertNotIn('BUG-01',plan)
        self.assertIn('Создание повторной встречи',plan)
        self.assertIn('Две встречи вместо одной',plan)
        new=REPORT.replace('Версия: 1'.encode(),'Версия: 2'.encode())
        self.c.request(QA,new,headers={**MD,'HTTP_X_QA_RETEST':'1'})
        self.bug['name']='Баг: Переименован'
        self.snapshot()
        self.assertEqual([r['version'] for r in self.task_view()['planfixIssues'][0]['reports']],[2,1])
        self.task['subtasks'].pop()
        self.snapshot()
        self.assertEqual(len(self.task_view()['issues']),1)

    def test_match_after_planfix_is_scoped_and_unambiguous(self):
        self.task['subtasks'].extend([self.bug,dict(self.bug,id=46)])
        self.snapshot()
        self.c.request(QA,REPORT,headers=MD)
        self.assertEqual(len(self.task_view()['issues']),1)
        self.task['subtasks'].pop()
        self.tag='v2.11.0'
        self.snapshot(801)
        self.assertIsNone(self.c.request('/api/board/801/901')['tasks'][0]['report'])
        self.tag='v2.10.0'
        self.snapshot()
        self.assertEqual(len(self.task_view()['issues']),0)
        self.assertNotIn('reports',self.c.request('/api/board/801/901')['tasks'][0]['planfixIssues'][0])

    def test_manual_rejection_and_restore(self):
        self.snapshot()
        self.c.request(QA,REPORT,headers=MD)
        request=dict(task='901',release=800,action='dismiss',key='1-1')
        self.c.request('/api/qa-issue',request)
        self.task['subtasks'].append(self.bug)
        self.snapshot()
        self.assertNotIn('reports',self.task_view()['planfixIssues'][0])
        self.assertEqual(self.report()['qa'],0)
        self.c.request('/api/qa-issue',dict(request,action='restore'))
        self.assertEqual(self.task_view()['planfixIssues'][0]['reports'][0]['item'],1)
        self.assertEqual(self.task_view()['issues'],[])

    def test_default_manual_only_keeps_active_release_and_skips_all_background_reads(self):
        self.snapshot()
        with patch.dict(os.environ,QA_PLANFIX_RELEASES='801'):
            os.environ.pop('QA_PLANFIX_AUTO',None)
            self.assertTrue(planfix.enabled())
            self.assertTrue(planfix.scheduled('В работе'))
            self.assertFalse(self.c.request('/healthz')['planfixAuto'])
            me=self.c.request('/api/me')
            self.assertIsNone(me['releaseIntervalMinutes'])
            self.assertFalse(me['releases'][0]['automatic'])
            self.assertFalse(self.c.request('/api/board/800')['automatic'])
            with patch.object(planfix,'_begin') as launch, patch.object(planfix,'fetch') as fetch, \
                 patch.object(planfix.threading,'Thread') as thread:
                planfix.start()
                planfix.start_scheduler()
                planfix.tick()
                planfix._run([800],None,automatic=True)
                thread.assert_not_called()
                launch.assert_not_called()
                fetch.assert_not_called()
                launch.return_value={'running':True}
                self.c.request('/api/sync',{'release':800},202)
                launch.assert_called_once_with([800],None,fast=False)

    @patch.dict(os.environ,QA_PLANFIX_AUTO='1')
    def test_automatic_selection_interval_busy_and_final_state(self):
        for rid,status in [(800,'В работе'),(801,'Тестирование'),(802,'Завершённая'),(803,'На паузе')]:
            self.release=status
            self.snapshot(rid)
        with patch.object(planfix,'_begin') as launch:
            planfix.tick()
            launch.assert_called_once_with([803],automatic=True)
            planfix._job['running']=True
            planfix.tick()
            launch.assert_called_once()
            planfix._job.clear()
        with patch.object(planfix,'snapshot') as run:
            for rid in range(800,804):
                planfix._run([rid],None,automatic=True)
            self.assertEqual([c.args[0] for c in run.call_args_list],[800,801,803])
            self.assertTrue(all(c.kwargs['fast'] for c in run.call_args_list))
            planfix._run([800],None,automatic=True)
            self.assertEqual(run.call_count,3)
            self.assertEqual(self.c.request('/api/me')['releaseIntervalMinutes'],15)
            with storage.database() as db:
                started=db.execute('SELECT auto_started FROM monitoring WHERE rid=800').fetchone()[0]
            for elapsed in (300,899):
                with patch.object(planfix.time,'time',return_value=started+elapsed),patch.object(planfix,'_begin') as launch:
                    planfix.tick()
                    launch.assert_not_called()
                    planfix._run([800],None,automatic=True)
                    self.assertEqual(run.call_count,3)
            with patch.object(planfix.time,'time',return_value=started+900),patch.object(planfix,'_begin') as launch:
                planfix.tick()
                launch.assert_called_once()
                planfix._run([800],None,automatic=True)
                self.assertEqual(run.call_count,4)
            with patch.object(planfix.time,'time',return_value=planfix.time.time()+3600):
                planfix._run([800],None,automatic=True)
                self.assertFalse(run.call_args.kwargs['fast'])
        self.release='Завершенная'
        self.snapshot(800,auto=True)
        self.assertFalse(self.c.request('/api/board/800')['automatic'])
        self.assertGreater(self.report()['lastAuto'],0)
        self.assertTrue(planfix.scheduled('Выполненная'))
        for name in ('Завершён',' завершена ','Завершенный','Завершённая','Completed'):
            self.assertFalse(planfix.scheduled(name))

    @patch.dict(os.environ,QA_PLANFIX_AUTO='1')
    def test_archive_stops_planfix_reads_until_manual_reopening(self):
        self.release='Архив'
        self.snapshot()
        for status in ('Архив',' В  АРХИВЕ ','Архивная','Архивный','Archive','Archived'):
            self.assertFalse(planfix.scheduled(status))
        self.assertFalse(self.c.request('/api/me')['releases'][0]['automatic'])
        self.assertFalse(self.c.request('/api/board/800')['automatic'])
        with patch.object(planfix,'_begin') as launch, patch.object(planfix,'fetch') as fetch:
            planfix.tick()
            launch.assert_not_called()
            # The queue might already contain this release when it is archived.
            planfix._run([800],None,automatic=True)
            fetch.assert_not_called()
            launch.return_value={'running':True}
            self.c.request('/api/sync',{'release':800},202)
            launch.assert_called_once_with([800],None,fast=False)
        self.release='В работе'
        self.task['status']='Архив'
        self.snapshot()
        self.assertTrue(self.c.request('/api/board/800')['automatic'])
        with patch.object(planfix,'_begin') as launch:
            planfix.tick()
            launch.assert_called_once_with([800],automatic=True)

    def test_history_requires_browser_session(self):
        self.snapshot()
        self.c.request('/api/quality/800',None,400,{'QUERY_STRING':'kind=invalid'})
        self.c.request('/api/password',dict(password='temporary-pw'))
        Browser(self).request('/api/quality/800',None,401)
        token=self.c.request('/api/codex',dict(action='create'))['token']
        Browser(self).request('/api/quality/800',None,403,{'HTTP_X_QA_CODEX':token})
