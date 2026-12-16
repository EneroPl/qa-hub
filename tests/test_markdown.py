import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import storage,server,planfix
from test_hub import Browser

REPORT=(Path(__file__).resolve().parents[1]/'examples/task-901.md').read_bytes()
MD={'CONTENT_TYPE':'text/markdown; charset=utf-8'}
BASE='/api/releases/800/regression/'
QA='/api/reports/901.md'


class MarkdownTests(unittest.TestCase):
    def setUp(self):
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        for module in (storage,server):
            for key,value in dict(DATA=root,TEMP=root/'inbox',FILES=root/'files').items():
                if hasattr(module,key):
                    self.enterContext(patch.object(module,key,value))
        self.enterContext(patch.object(server,'EXTERNAL',''))
        self.enterContext(patch.object(server,'attempts',server.deque()))
        storage.init()
        self.c=Browser(self)
        self.task={'name':'Календарь','status':'Разработка','updated':1,'checklist':[],
                   'treeLoaded':True,'subtasks':[{'id':41,'name':'Тест','done':True,'status':'Выполненная',
                   'children':[{'id':42,'name':'Bug: Повтор','description':'Двойная встреча',
                                'done':True,'status':'Завершенная'},
                               {'id':43,'name':'Баг в мобильном вебе','done':False}]}]}
        self.update()

    def update(self):
        with storage.database() as db:
            db.execute('''INSERT INTO releases VALUES(800,'v2.10.0','В работе',?,10,'')
                          ON CONFLICT(id) DO UPDATE SET items=excluded.items''',
                       (json.dumps({'901':self.task}),))

    def get_plan(self):
        text=self.c.request(BASE+'plan.md')
        self.assertIn('text/markdown',self.c.headers['Content-Type'])
        return text,{**MD,'HTTP_IF_MATCH':self.c.headers['ETag']}

    def test_reports_and_archive(self):
        self.c.request(QA,None,404)
        self.c.request(QA,REPORT,415)
        self.c.request('/api/reports/902.md',REPORT,422,MD)
        for change in [b'\xff',REPORT.replace(b'pc=pass',b'pc=maybe'),REPORT.replace(b'2026-12-16',b'2026-02-30'),
                       REPORT.replace(b'BUG-01',b'CAL-01'),REPORT.replace(b'CAL-01',b'CAL-02',1)]:
            self.c.request(QA,change,422,MD)
        self.assertEqual(self.c.request(QA,REPORT,headers=MD)['action'],'new')
        self.assertEqual(self.c.request(QA,REPORT,headers=MD)['action'],'duplicate')
        self.assertEqual(self.c.request(QA),REPORT)
        self.assertEqual(self.c.request('/api/reports/901/v1/r1.md'),REPORT)
        self.assertEqual(self.c.request('/api/cases')[0]['platforms'],['pc','mobile'])
        self.assertEqual(self.c.request('/file/1/download'),REPORT)
        self.assertIn('.md',self.c.headers['Content-Disposition'])
        item=self.c.request('/api/board/800/901')['tasks'][0]
        self.assertEqual(item['checks'][0]['results'][1]['status'],'fail')
        self.assertEqual(item['issues'][0]['code'],'BUG-01')
        self.assertNotIn('scripts',item['report'])
        self.assertEqual(item['readiness'],'partial')
        version=REPORT.replace('Версия: 1'.encode(),'Версия: 2'.encode())
        self.c.request(QA,version,409,MD)
        self.c.request(QA,version,headers={**MD,'HTTP_X_QA_RETEST':'1'})
        self.assertEqual(self.c.request(QA),version)
        self.assertEqual(self.c.request('/api/reports/901/v1/r1.md'),REPORT)
        self.assertEqual(len(self.c.request('/api/cases')),1)

    def test_regression_and_conflicts(self):
        self.c.request(QA,REPORT,headers=MD)
        text,headers=self.get_plan()
        self.assertIn('Двойная встреча',text.decode())
        self.assertIn('Создать встречу',text.decode())
        self.assertEqual(text.count(b'- [ ] **'),3)
        self.c.request(BASE+'results.md',None,404)
        self.c.request(BASE+'plan.md',text,409,MD)
        self.c.request(BASE+'plan.md',text.split(b'- [ ] **')[0],422,headers)
        edited=text+b'\n## Notes\n'
        self.c.request(BASE+'plan.md',edited,headers=headers)
        self.c.request(BASE+'plan.md',edited,409,headers)
        self.assertNotIn('result',self.c.request('/api/board/800')['regression'])
        plan,headers=self.get_plan()
        self.assertIn(b'Notes',plan)
        self.assertNotIn(b'Notes',self.c.request(BASE+'generated.md'))
        for bad in [text,plan,plan.replace(b'- [ ]',b'- [-]'),plan.replace(b'- [ ]',b'- [x]',1),
                    plan.replace(b'- [ ]',b'- [x]').replace(b'pf-task',b'wrong-id')]:
            self.c.request(BASE+'results.md',bad,409 if bad==text else 422,headers)
        result=plan.replace(b'- [ ]',b'- [x]',1).replace(b'- [ ]',b'- [!]',1).replace(b'- [ ]',b'- [?]')
        self.c.request(BASE+'results.md',result,headers=headers)
        self.c.request(BASE+'results.md',result,409,headers)
        self.assertEqual(self.c.request(BASE+'results.md'),result)
        summary=self.c.request('/api/board/800')['regression']['result']
        self.assertEqual([summary[k] for k in ('total','passed','failed','blocked','skipped','stale')],[3,1,1,1,0,False])
        self.task['name']='Переименовано'
        self.update()
        self.assertTrue(self.c.request('/api/board/800')['regression']['result']['stale'])
        _,headers=self.get_plan()
        self.c.request(BASE+'results.md',result,409,headers)

    def test_permissions(self):
        self.c.request('/api/password',dict(password='test-pass-only'))
        for path in [QA,BASE+'results.md',BASE+'plan.md',BASE+'generated.md']:
            Browser(self).request(path,None,401)
        for role in ('tester','viewer'):
            cred=dict(login=role,password='test-pass-only')
            self.c.request('/api/users',dict(**cred,name=role,role=role))
            user=Browser(self)
            user.request('/api/login',cred)
            user.request(QA,REPORT,200 if role=='tester' else 403,MD)
            plan=user.request(BASE+'plan.md')
            h={**MD,'HTTP_IF_MATCH':user.headers['ETag']}
            if role=='viewer':
                user.request(BASE+'plan.md',plan,403,h)
                user.request(BASE+'results.md',plan,403,h)
            else:
                user.request(BASE+'results.md',plan.replace(b'- [ ]',b'- [x]'),headers=h)
            self.assertIn(b'- [x]',user.request(BASE+'results.md'))

    def test_descriptions_and_different_release(self):
        self.c.request(QA,REPORT.replace(b'v2.10.0',b'v2.11.0'),headers=MD)
        self.assertNotIn('Создать встречу',self.get_plan()[0].decode())
        bug=dict(id=42,parent=901,status={'name':'В работе'},name='Bug: test',
                 description='<p>Шаг 1 &amp; 2</p><p>Сбой<script>unsafe()</script></p>')
        with patch.object(planfix,'fetch',return_value=[bug,{**bug,'id':43,'name':'Тест'}]):
            result=planfix.checklist(901,children=True)
        self.assertEqual(result[0]['description'],'Шаг 1 & 2\nСбой')
        self.assertNotIn('description',result[1])

    def test_fill_old_snapshot(self):
        del self.task['subtasks'][0]['children'][0]['description']
        self.update()
        read=lambda:self.c.request('/api/board/800')
        before=read()
        self.assertEqual(before['regression']['missing'],2)
        with patch.object(planfix,'_job',{}),patch.object(planfix,'fetch',return_value={
                'name':'Bug: Повтор','description':'Две встречи'}) as request:
            planfix.load_descriptions(800)
            request.assert_called_once_with(42,children=True)
        after=read()
        self.assertEqual(after['regression']['missing'],0)
        self.assertEqual(before['tasks'][0]['readiness'],after['tasks'][0]['readiness'])
        self.assertIn('Две встречи',self.get_plan()[0].decode())

    def test_archive_projection(self):
        from app import reports
        data=dict(task='901',title='Старый отчёт',version=1,date='2026-11-12',full=True,release='v2.10.0',
                  issues=[dict(id='ID',title='Ошибка',summary='Повтор')],
                  checks=[dict(id='A',name='Вход',actions='Зайти',expected='Готово',cells={'pc':{'status':'pass'}})])
        src=storage.TEMP/'old.html'
        src.write_bytes(reports.REGISTRY+json.dumps(data).encode()+b'</script>')
        with storage.database() as db:
            storage.publish(db,src,reports.extract(src,'901-Report-v1.html'))
        self.assertIn('Зайти',self.c.request(QA).decode())
        self.assertIn('Повтор',self.get_plan()[0].decode())
        self.assertEqual(self.c.request('/file/1/download'),src.read_bytes())
        self.c.request('/api/preview',src.read_bytes(),400,{'HTTP_X_REPORT_NAME':'901-Report-v1.html'})
