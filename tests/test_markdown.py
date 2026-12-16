import json
import secrets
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
TASK_API='/api/releases/800/tasks/901/'
JSON={'CONTENT_TYPE':'application/json'}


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

    def test_pairing_requires_interactive_approval_and_separate_revocation(self):
        self.c.request('/api/password',dict(password='test-password'))
        existing=self.c.request('/api/codex',dict(action='create'))['token']
        guest=Browser(self)
        def start():
            token='codex_'+secrets.token_urlsafe(32)
            head={**JSON,'HTTP_X_QA_PAIR':'1','HTTP_ORIGIN':None,'HTTP_X_QA':None}
            result=guest.request('/api/codex/pair',dict(digest=server.uid_key(token)),headers=head)
            self.assertNotIn(token,str(result))
            return {'HTTP_X_QA_CODEX':token},result['url'].split('#codex=')[1],result['code']
        key,pair,code=start()
        guest.request('/api/releases',None,401,key)
        grant=dict(action='approve',request=pair,code=code)
        guest.request('/api/codex',grant,401)
        self.c.request('/api/codex',grant,403,{'HTTP_ORIGIN':'https://example.org'})
        self.c.request('/api/codex',{**grant,'code':'incorrect'},409)
        self.assertEqual(self.c.request('/api/codex',dict(action='inspect',request=pair))['code'],code)
        self.c.request('/api/codex',grant)
        self.c.request('/api/codex',grant,410)
        guest.request('/api/releases',headers=key)
        guest.request('/api/me',None,403,key)
        device=self.c.request('/api/me')['codexDevices'][0]
        self.assertEqual(set(device),{'id','code','created'})
        self.c.request('/api/codex',dict(action='disconnect',id=device['id']))
        guest.request('/api/releases',None,401,key)
        guest.request('/api/releases',headers={'HTTP_X_QA_CODEX':existing})
        key,pair,code=start()
        self.c.request('/api/codex',dict(action='decline',request=pair))
        self.c.request('/api/codex',dict(action='approve',request=pair,code=code),410)
        guest.request('/api/releases',None,401,key)
        key,pair,code=start()
        with storage.database() as db:
            db.execute('UPDATE codex_pending SET expires=0')
        self.c.request('/api/codex',dict(action='approve',request=pair,code=code),410)
        key,pair,code=start()
        self.c.request('/api/codex',dict(action='approve',request=pair,code=code))
        self.c.request('/api/password',dict(old='test-password',password='test-password-changed'))
        guest.request('/api/releases',None,401,key)

    def test_dismiss_restore_changes_board_regression_and_api(self):
        self.c.request(QA,REPORT,headers=MD)
        old=self.c.headers['ETag']
        before,headers=self.get_plan()
        self.c.request(BASE+'plan.md',before,headers=headers)
        read=lambda:self.c.request('/api/board/800/901')['tasks'][0]
        task=read()
        args=dict(task='901',release=800,action='dismiss',key=task['issues'][0]['key'])
        endpoint='/api/qa-issue'
        self.c.request(endpoint,{**args,'key':'pf-task-42'},422)
        self.c.request(endpoint,{**args,'task':'902'},404)
        self.c.request(endpoint,{**args,'key':'12-3'},409)
        self.c.request(endpoint,args)
        self.c.request(endpoint,args,409)
        after=read()
        self.assertEqual(after['issues'],[])
        self.assertEqual(after['removedIssues'],task['issues'])
        self.assertEqual(after['report']['bugs'],0)
        self.assertEqual(after['planfixIssues'],task['planfixIssues'])
        self.assertEqual(after['readiness'],task['readiness'])
        self.assertNotIn(b'BUG-01',self.c.request(QA))
        self.assertNotEqual(self.c.headers['ETag'],old)
        self.c.request(QA,REPORT,409,{**MD,'HTTP_IF_MATCH':old})
        self.assertNotIn(b'BUG-01',self.get_plan()[0])
        self.assertEqual(self.c.headers['X-Plan-Stale'],'1')
        self.assertEqual(self.c.request(TASK_API+'brief')['bugs'],[])
        self.c.request(TASK_API+'brief',None,404,{'QUERY_STRING':'bug=BUG-01'})
        self.assertEqual(self.c.request('/file/1/download'),REPORT)
        self.c.request(endpoint,{**args,'action':'restore'})
        self.assertEqual(self.c.request(QA),REPORT)
        self.assertEqual(read()['issues'],task['issues'])
        self.c.request('/api/password',dict(password='test-password'))
        cred=dict(login='viewer',password='test-password')
        self.c.request('/api/users',dict(**cred,name='Viewer',role='viewer'))
        viewer=Browser(self)
        viewer.request('/api/login',cred)
        viewer.request(endpoint,args,403)
        key=self.c.request('/api/codex',dict(action='create'))['token']
        self.c.request(endpoint,args,403,{'HTTP_X_QA_CODEX':key})

    def test_retest_and_summary_api(self):
        self.c.request(QA,REPORT,headers=MD)
        self.c.request('/api/password',dict(password='test-password'))
        key=self.c.request('/api/codex',dict(action='create'))['token']
        client=Browser(self)
        h={**JSON,'HTTP_X_QA_CODEX':key,'HTTP_ORIGIN':None,'HTTP_X_QA':None}
        info=client.request(TASK_API+'brief',headers=h)
        self.assertEqual(info['bugs'][0]['id'],'BUG-01')
        self.assertNotIn('summary',info['bugs'][0])
        h['HTTP_IF_MATCH']=client.headers['ETag']
        detail=client.request(TASK_API+'brief',headers={**h,'QUERY_STRING':'bug=BUG-01'})
        self.assertEqual(detail['check']['cells']['mobile'],'fail')
        entry=dict(bug='BUG-01',platform='mobile',build='A',note='One\\nline',status='Повторяется')
        url=TASK_API+'observations'
        data=dict(tag='v2.10.0',entries=[entry])
        client.request(url,{**data,'tag':'v1.0'},409,h)
        for item in [dict(platform='pc'),dict(bug='OTHER'),dict(status='invented'),dict(time='invalid')]:
            client.request(url,{**data,'entries':[{**entry,**item}]},422,h)
        result=client.request(url,data,headers=h)
        self.assertEqual(result['url'],'/reports/901/v1/r2')
        client.request(url,data,409,h)
        self.assertIn('Ретест · ',self.c.request(QA).decode())
        self.assertEqual(self.c.request('/api/reports/901/v1/r1.md'),REPORT)
        for run in [1,2]:
            plan=client.request(BASE+'plan.json',headers=h)
            self.assertEqual(len(plan['items']),3)
            h['HTTP_IF_MATCH']=client.headers['ETag']
            detail=client.request(BASE+'plan.json',headers={**h,'QUERY_STRING':'item='+plan['items'][0]['id']})
            self.assertEqual(len(detail['items']),1)
            self.assertIn('Двойная встреча',detail['items'][0]['detail'])
            self.assertEqual(h['HTTP_IF_MATCH'],self.get_plan()[1]['HTTP_IF_MATCH'])
            entries=[dict(id=i['id'],status='pass',note='ok') for i in plan['items']]
            out=BASE+'results.json'
            payload=dict(tag=plan['tag'],entries=entries)
            for bad in [entries[:-1],entries+[entries[0]],entries+[dict(id='test',status='pass',note='bad')]]:
                client.request(out,{**payload,'entries':bad},422,h)
            client.request(out,{**payload,'tag':'v1.2.3'},409,h)
            self.assertEqual(client.request(out,payload,headers=h)['rev'],run)
            client.request(out,payload,409,h)
            self.assertEqual(self.c.request(BASE+'results.md').count(b'  > ok'),3)

    def test_qa_dismissal_survives_an_unrelated_retest(self):
        report=REPORT+'''
## Баг BUG-02 · Новый
- Проверка: CAL-01
- Описание: Другой дефект
'''.encode()
        self.c.request(QA,report,headers=MD)
        self.c.request('/api/qa-issue',dict(task='901',release=800,action='dismiss',key='1-1'))
        self.c.request(TASK_API+'brief')
        h={**JSON,'HTTP_IF_MATCH':self.c.headers['ETag']}
        entry=dict(bug='BUG-01',platform='mobile',build='A',status='Исправлен',note='OK')
        self.c.request(TASK_API+'observations',dict(tag='v2.10.0',entries=[entry]),422,h)
        entry['bug']='BUG-02'
        self.c.request(TASK_API+'observations',dict(tag='v2.10.0',entries=[entry]),headers=h)
        self.assertNotIn(b'BUG-01',self.c.request(QA))
        self.assertIn(b'BUG-02',self.c.request(QA))
        current=self.c.request('/api/board/800/901')['tasks'][0]
        self.assertEqual(current['report']['bugs'],1)
        self.assertEqual(current['removedIssues'][0]['key'],'2-1')
        self.c.request('/api/qa-issue',dict(task='901',release=800,action='restore',key='2-1'))
        self.assertIn(b'BUG-01',self.c.request(QA))

    def test_codex_documents_without_session(self):
        self.c.request('/api/password',dict(password='test-pass-only'))
        created=self.c.request('/api/codex',dict(action='create'))
        key=created['token']
        self.c.request('/api/codex',dict(action='create'),409)
        account=self.c.request('/api/me')
        self.assertEqual(account['codexCreated'],created['created'])
        self.assertNotIn(key,json.dumps(account))
        with storage.database() as db:
            self.assertEqual(db.execute('SELECT digest FROM codex_keys').fetchone()[0],server.uid_key(key))
        client=Browser(self)
        headers=dict(HTTP_X_QA_CODEX=key,HTTP_ORIGIN=None,HTTP_X_QA=None,CONTENT_TYPE='text/plain',
                     HTTP_ACCEPT='text/plain')
        self.assertEqual(client.request('/api/releases',headers=headers),{'releases':[{'id':800,'tag':'v2.10.0'}]})
        self.assertIsNone(client.request('/api/releases/800/scope',headers=headers)['tasks'][0]['report'])
        posted=client.request(QA,REPORT,headers=headers)
        self.assertEqual(posted['action'],'new')
        scope=client.request('/api/releases/800/scope',headers=headers)
        self.assertEqual(scope['tasks'],[dict(id='901',otherReport=False,report=dict(id=posted['id'],task='901',
                                  release='v2.10.0',version=1,rev=1,format='md'))])
        self.assertNotIn('planfixIssues',json.dumps(scope))
        for path in [QA,'/api'+posted['url']+'.md']:
            self.assertEqual(client.request(path,headers=headers),REPORT)
            self.assertIn('text/plain',client.headers['Content-Type'])
        plan=client.request(BASE+'plan.md',headers=headers)
        client.request(BASE+'plan.md',plan,headers={**headers,'HTTP_IF_MATCH':client.headers['ETag']})
        for rev in (1,2):
            plan=client.request(BASE+'plan.md',headers=headers)
            h={**headers,'HTTP_IF_MATCH':client.headers['ETag']}
            result=plan.replace(b'- [ ]',b'- [x]')+str(rev).encode()
            self.assertEqual(client.request(BASE+'results.md',result,headers=h)['rev'],rev)
            self.assertEqual(client.request(BASE+'results.md',headers=headers),result)
            client.request(BASE+'results.md',result,409,h)
        self.assertFalse(client.cookie)
        self.c.request('/api/codex',dict(action='revoke'))
        client.request(QA,None,401,headers)
        self.assertEqual(self.c.request(QA),REPORT)

    def test_codex_key_is_scoped_and_revocable(self):
        key_path='/api/codex'
        create={'action':'create'}
        self.c.request(key_path,create,403)
        self.c.request('/api/password',dict(password='test-pass-only'))
        key=self.c.request(key_path,create)['token']
        headers={'HTTP_X_QA_CODEX':key}
        guest=Browser(self)
        for path in [QA,BASE+'plan.md','/api/releases','/api/releases/800/scope']:
            guest.request(path,None,401)
            guest.request(path,None,401,{'HTTP_X_QA_CODEX':'codex'})
            self.c.request(path,None,401,{'HTTP_X_QA_CODEX':'codex_'+'x'*43})
        for path in ['/api/users','/api/me','/api/sync','/api/reports','/api/board/800','/file/1/download']:
            self.c.request(path,None,403,headers)
        for path in ['/api/password','/api/login','/api/codex','/api/users','/api/sync','/api/invitations']:
            self.c.request(path,{},403,headers)
        guest.request(QA,REPORT,403,{**headers,**MD,'HTTP_ORIGIN':'https://example.org'})
        self.c.request(QA,REPORT,403,{**MD,'HTTP_X_QA':None})
        self.c.request('/api/password',dict(old='test-pass-only',password='another-test-secret'))
        guest.request(QA,None,401,headers)
        cred=dict(login='tester',password='test-pass-only')
        self.c.request('/api/users',dict(**cred,name='Tester',role='tester'))
        tester=Browser(self)
        uid=tester.request('/api/login',cred)['id']
        tester.request(QA,REPORT,headers=MD)
        limited={'HTTP_X_QA_CODEX':self.c.request(key_path,create)['token']}
        guest.request(QA,REPORT.replace(b'pc=pass',b'pc=fail'),403,{**limited,**MD})
        for role,active in [('tester',False),('viewer',True)]:
            tester.request('/api/login',cred)
            t={'HTTP_X_QA_CODEX':tester.request(key_path,create)['token']}
            self.c.request('/api/users',dict(id=uid,role=role,active=active))
            guest.request(QA,None,401,t)
            if role=='viewer':
                tester.request('/api/login',cred)
                tester.request(key_path,create,403)
            self.c.request('/api/users',dict(id=uid,role='tester',active=True))
            guest.request(QA,None,401,t)

    def test_inline_text_and_report_concurrency(self):
        plain={'CONTENT_TYPE':'text/plain; charset=utf-8'}
        get={'QUERY_STRING':'format=text'}
        added=self.c.request(QA,REPORT,headers={**plain,'HTTP_IF_NONE_MATCH':'*'})
        self.assertEqual(added['url'],'/reports/901/v1/r1')
        tag=self.c.headers['ETag']
        self.assertEqual(self.c.request(QA,headers=get),REPORT)
        self.assertEqual(self.c.headers['ETag'],tag)
        self.assertEqual(self.c.headers['Content-Disposition'],'inline')
        self.assertEqual(self.c.headers['Content-Type'],'text/plain; charset=utf-8')
        path='/api'+added['url']+'.md'
        self.assertEqual(self.c.request(path,headers={'HTTP_ACCEPT':'text/plain'}),REPORT)
        self.assertEqual(self.c.headers['Content-Type'],'text/plain; charset=utf-8')
        self.c.request(path,headers={'HTTP_ACCEPT':'text/plain','QUERY_STRING':'format=md'})
        self.assertIn('text/markdown',self.c.headers['Content-Type'])
        self.c.request(QA,None,400,{'QUERY_STRING':'format=text&format=md'})
        self.c.request(QA,None,400,{'QUERY_STRING':'format=html'})
        other=REPORT.replace(b'pc=pass',b'pc=fail')
        self.c.request(QA,other,409,{**plain,'HTTP_IF_NONE_MATCH':'*'})
        changed=self.c.request(QA,other,headers={**plain,'HTTP_IF_MATCH':tag})
        self.assertEqual(changed['url'],'/reports/901/v1/r2')
        self.assertNotEqual(self.c.headers['ETag'],tag)
        self.c.request(QA,REPORT,409,{**plain,'HTTP_IF_MATCH':tag})
        duplicate=self.c.request(QA,other,headers=plain)
        self.assertEqual(duplicate,{**changed,'action':'duplicate'})
        self.assertEqual(self.c.request(QA,headers=get),other)
        self.assertEqual(self.c.request(path,headers=get),REPORT)

    def test_inline_regression_roundtrip(self):
        text,h=self.get_plan()
        for name in ['plan.md','generated.md']:
            self.assertEqual(self.c.request(BASE+name,headers={'QUERY_STRING':'format=text'}),text)
            self.assertEqual(self.c.headers['ETag'],h['HTTP_IF_MATCH'])
            self.assertEqual(self.c.headers['Content-Type'],'text/plain; charset=utf-8')
        self.c.request(BASE+'plan.md',text,headers={**h,'CONTENT_TYPE':'text/plain'})
        current=self.c.request(BASE+'plan.md',headers={'HTTP_ACCEPT':'text/plain'})
        result=current.replace(b'- [ ]',b'- [x]')
        self.c.request(BASE+'results.md',result,headers={'HTTP_IF_MATCH':self.c.headers['ETag'],
                                                         'CONTENT_TYPE':'text/plain'})
        self.assertEqual(self.c.request(BASE+'results.md',headers={'QUERY_STRING':'format=text'}),result)
        self.assertEqual(self.c.headers['Content-Type'],'text/plain; charset=utf-8')
        self.assertEqual(self.c.request(BASE+'results.md'),result)
        self.assertIn('text/markdown',self.c.headers['Content-Type'])

    def test_second_result_uses_fresh_plan_etag(self):
        for saved in (False,True):
            with self.subTest(saved=saved):
                if saved:
                    plan,h=self.get_plan()
                    self.c.request(BASE+'plan.md',plan+b'\n## Extra\n',headers=h)
                first,old=self.get_plan()
                run=first.replace(b'- [ ]',b'- [x]')+b'\nFirst\n'
                rev=self.c.request(BASE+'results.md',run,headers=old)['rev']
                again,h=self.get_plan()
                self.assertEqual(first,again)
                self.assertNotEqual(h,old)
                second=again.replace(b'- [ ]',b'- [!]')+b'\nSecond\n'
                self.c.request(BASE+'results.md',second,409,old)
                self.assertEqual(self.c.request(BASE+'results.md',second,headers=h)['rev'],rev+1)
                self.c.request(BASE+'results.md',run,409,h)
                self.assertEqual(self.c.request(BASE+'results.md'),second)
        plan,h=self.get_plan()
        self.c.request(BASE+'plan.md',plan+b'\nUpdated\n',headers=h)
        self.c.request(BASE+'results.md',second,409,h)

    def test_incidental_findings_stay_in_report_only(self):
        report=REPORT+'''
## Попутно SIDE-1 · В другом меню
- Проверка: CAL-01
- Описание: Попутное замечание при основной проверке.
## Проверка DOC-01 · Ссылка на документ
- Шаги: Открыть меню.
- Ожидание: Одна ссылка.
- Платформы: pc=fail
## Попутно SIDE-2 · Повтор
- Проверка: DOC-01
- Описание: Попутный дубль из Planfix.
## Проверка ENV-01 · Окружение
- Шаги: Проверить стенд.
- Ожидание: Стенд доступен.
- Платформы: pc=blocked
## Техническое TECH-1 · Стенд недоступен
- Проверка: ENV-01
- Описание: Проблема стенда.
## Проверка CAL-02 · Удаление встречи
- Шаги: Удалить встречу.
- Ожидание: Встречи нет.
- Платформы: pc=pass
'''.encode()
        self.c.request(QA,report,headers=MD)
        self.assertEqual(self.c.request(QA),report)
        raw=self.get_plan()[0]
        self.assertEqual(raw,self.c.request(BASE+'generated.md'))
        plan=raw.decode()
        for name in ['SIDE-', 'TECH-', 'Ссылка на документ', 'Окружение', 'Двойная встреча','pf-task-42']:
            self.assertNotIn(name,plan)
        for name in ['CAL-01','BUG-01','Удаление встречи','901-qa-1-4','Баг в мобильном вебе']:
            self.assertIn(name,plan)
        self.assertEqual(plan.count('- [ ] **'),3)
        self.assertEqual(len(self.c.request('/api/board/800')['tasks'][0]['planfixIssues']),2)
        self.c.request(BASE+'plan.md',raw+b'\n- [ ] **901-qa-1-2** Removed',422,self.get_plan()[1])

    def test_same_title_is_filtered_only_within_task(self):
        report=REPORT.decode().replace('Баг BUG-01 · Две встречи вместо одной','Попутно SIDE-1 · Повтор')
        self.c.request(QA,report.encode(),headers=MD)
        self.task['subtasks'][0]['children'].pop()
        with storage.database() as db:
            db.execute('UPDATE releases SET items=? WHERE id=800',(json.dumps({'901':self.task,'902':self.task}),))
        text=self.get_plan()[0].decode()
        self.assertNotIn('## №901',text)
        self.assertIn('## №902',text)
        self.assertIn('902-pf-task-42',text)

    def test_explicit_side_marker_does_not_match_description_or_substring(self):
        bugs=self.task['subtasks'][0]['children']
        bugs[0].update(name='Bug: [Попутно] Лишняя ссылка')
        bugs[1].update(name='Баг: Нельзя добавить попутные расходы',description='Попутно проверили меню.')
        self.update()
        text=self.get_plan()[0].decode()
        self.assertNotIn('Лишняя ссылка',text)
        self.assertIn('Нельзя добавить попутные расходы',text)
        self.assertEqual(self.c.request('/api/board/800')['regression']['missing'],0)

    def test_removed_task_refreshes_saved_plan_without_rewriting_run(self):
        with storage.database() as db:
            db.execute('UPDATE releases SET items=? WHERE id=800',(json.dumps({'901':self.task,'902':self.task}),))
        old,h=self.get_plan()
        self.c.request(BASE+'plan.md',old,headers=h)
        saved,h=self.get_plan()
        result=saved.replace(b'- [ ]',b'- [x]')
        self.c.request(BASE+'results.md',result,headers=h)
        self.update()
        plan,h=self.get_plan()
        self.assertEqual(self.c.headers['X-Plan-Stale'],'1')
        self.assertNotIn(b'902-pf-',plan)
        self.assertEqual(plan,self.c.request(BASE+'generated.md'))
        self.assertEqual(self.c.request(BASE+'results.md'),result)
        status=self.c.request('/api/board/800')['regression']
        self.assertTrue(status['outdated'] and status['result']['stale'])
        self.c.request(BASE+'results.md',result,409,h)
        self.c.request(BASE+'results.md',plan.replace(b'- [ ]',b'- [x]'),409,h)
        for extra in ['- [ ] **902-pf-task-42-1** Old','## №902 · Старая задача','- Релиз: 801']:
            self.c.request(BASE+'plan.md',plan+extra.encode(),422,h)
        self.c.request(BASE+'plan.md',plan+b'- [ ] **manual-01** Extra',headers=h)
        self.assertIn(b'manual-01',self.get_plan()[0])
        self.assertEqual(self.c.headers['X-Plan-Stale'],'0')

    def test_delete_preserves_regression_and_dismissals(self):
        self.c.request('/api/password',dict(password='test-password'))
        cred=dict(login='tester',password='test-password')
        self.c.request('/api/users',dict(**cred,name='Тестировщик',role='tester'))
        user=Browser(self)
        uid=user.request('/api/login',cred)['id']
        user.request(QA,REPORT,headers=MD)
        user.request('/api/qa-issue',dict(task='901',release=800,action='dismiss',key='1-1'))
        plan,headers=self.get_plan()
        user.request(BASE+'plan.md',plan,headers=headers)
        plan,headers=self.get_plan()
        run=plan.replace(b'- [ ]',b'- [x]')
        user.request(BASE+'results.md',run,headers=headers)
        self.c.request('/api/users/delete',dict(id=uid,login='tester',confirmed=True))
        self.assertEqual(self.c.request(BASE+'results.md'),run)
        self.assertEqual(self.c.request('/api/board/800')['regression']['result']['author'],'Тестировщик')
        self.assertEqual(self.c.request('/api/reports')[0]['dismissed'],[1])
        self.c.request('/api/qa-issue',dict(task='901',release=800,action='restore',key='1-1'))

    def test_reports_and_versions(self):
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
                user.request(BASE+'plan.md',plan,headers=h)
                plan=user.request(BASE+'plan.md')
                h['HTTP_IF_MATCH']=user.headers['ETag']
                user.request(BASE+'results.md',plan.replace(b'- [ ]',b'- [x]'),headers=h)
            self.assertIn(b'- [x]',user.request(BASE+'results.md'))

    def test_viewer_reads_saved_documents_without_generating(self):
        creds=dict(login='reader',password='test-pass-only')
        self.c.request('/api/password',dict(password=creds['password']))
        self.c.request('/api/users',dict(**creds,name='Reader',role='viewer'))
        reader=Browser(self)
        reader.request('/api/login',creds)
        with patch('app.regression.generate',side_effect=AssertionError('Viewer generated a plan')):
            for path in ('plan.md','plan.json','results.md'):
                reader.request(BASE+path,None,404)
            reader.request(BASE+'generated.md',None,403)
        plan,h=self.get_plan()
        self.c.request(BASE+'plan.md',plan,headers=h)
        saved,h=self.get_plan()
        result=saved.replace(b'- [ ]',b'- [x]')
        self.c.request(BASE+'results.md',result,headers=h)
        with patch('app.regression.generate',side_effect=AssertionError('Viewer generated a plan')):
            self.assertEqual(reader.request(BASE+'plan.md'),saved)
            tag=reader.headers['ETag']
            self.assertFalse(reader.request(BASE+'plan.json')['stale'])
            self.assertEqual(reader.headers['ETag'],tag)
            self.task['name']='Переименовано'
            self.update()
            for path,doc in [('plan.md',saved),('results.md',result)]:
                self.assertEqual(reader.request(BASE+path),doc)
                self.assertEqual(reader.headers['X-Plan-Stale'],'1')
            reader.request(BASE+'plan.json',None,409)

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

    def test_no_import_or_html_report_fallback(self):
        (storage.DATA/'cases.json').write_text('[{"task":"901"}]','utf8')
        (storage.FILES/'old.html').write_bytes(b'<html>old</html>')
        storage.init()
        self.assertEqual(self.c.request('/api/cases'),[])
        self.assertEqual(self.c.request('/api/reports'),[])
        self.c.request(QA,b'<html>old</html>',415,{'CONTENT_TYPE':'text/html'})
        self.c.request(QA,b'<html>old</html>',422,MD)
        self.c.request('/api/preview',b'<html>old</html>',422,{'HTTP_X_REPORT_NAME':'901.md'})
        self.c.request(QA,REPORT,headers=MD)
        files=list(storage.FILES.glob('*.md'))
        self.assertEqual(len(files),1)
        self.assertEqual(files[0].read_bytes(),REPORT)
        self.assertEqual(self.c.request('/file/1/view'),REPORT)
        self.assertIn('text/markdown',self.c.headers['Content-Type'])

    def test_issue_legacy_details_remain_complete(self):
        old='1. Сделать первое\n  2. Сделать второе\n  Ожидалось · Хорошо\n  Факт · '+('Текст '*150)+'конец\n  Проверено · 2/2'
        report=REPORT.decode().replace('- Платформы: mobile\n','  '+old+'\n- Платформы: mobile\n')
        result=self.c.request(QA,report.encode(),headers=MD)
        issue=self.c.request('/api/board/800/901')['tasks'][0]['issues'][0]
        self.assertEqual(issue['expected'],'Хорошо')
        self.assertTrue(issue['actual'].endswith('конец'))
        self.assertEqual(issue['steps'],'1. Сделать первое\n2. Сделать второе')
        self.assertEqual(issue['environment'],'Мобильный веб')
        self.assertEqual(issue['reproduced'],'2/2')
        self.assertEqual(self.c.request('/api/report-view/'+str(result['id']))[-1]['actual'],issue['actual'])
        self.assertEqual(self.c.request(QA),report.encode())

    def test_inline_image_and_separate_video_validation_and_permissions(self):
        import base64
        self.c.request('/api/password',dict(password='test-password'))
        key={'HTTP_X_QA_CODEX':self.c.request('/api/codex',dict(action='create'))['token']}
        upload='/api/reports/media'
        png='iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='
        client=Browser(self)
        webm=b'\x1aE\xdf\xa3test-webm-fixture'
        headers={**key,'CONTENT_TYPE':'video/webm'}
        client.request(upload,webm,401,{'CONTENT_TYPE':'video/webm'})
        client.request(upload,webm,415,{**key,'CONTENT_TYPE':'image/svg+xml'})
        client.request(upload,b'<html>wrong</html>',422,headers)
        video=client.request(upload,webm,headers=headers)
        self.assertEqual(client.request(upload,webm,headers=headers),video)
        for invalid in ('![bad](https://example.org/image)','[a](file:///a)','![x](data:image/png;base64,@@@)',
                        '![bad](data:text/html;base64,QUJD)','![video]('+video['url']+')'):
            self.c.request(QA,REPORT+('- Медиа: '+invalid+'\n').encode(),422,MD)
        raw=(REPORT.decode().split('- Описание:')[0]+'- Окружение: Android 16\n- Шаги: Открыть\n'
             '- Ожидаемый результат: Одна встреча\n- Фактический результат: Две встречи\n'
             '- Медиа: ![Снимок](data:image/png;base64,'+png+')\n  [Запись]('+video['url']+')\n').encode()
        result=client.request(QA,raw,headers={**key,**MD})
        view='/api/report-view/'+str(result['id'])
        client.request(view,None,401)
        client.request(video['url'],None,401)
        client.request(video['url'],None,403,key)
        doc=self.c.request(view)
        self.assertNotIn('base64',str(doc))
        issue=self.c.request('/api/board/800/901')['tasks'][0]['issues'][0]
        self.assertEqual(issue['expected'],'Одна встреча')
        self.assertEqual(issue['actual'],'Две встречи')
        self.assertEqual(issue['media'],doc[-1]['media'])
        self.assertEqual(self.c.request(issue['media'][0]['url']),base64.b64decode(png))
        self.assertEqual(self.c.request(video['url'],None,206,{'HTTP_RANGE':'bytes=3-6'}),webm[3:7])
        self.assertEqual(self.c.request(video['url'],None,206,{'HTTP_RANGE':'bytes=-2'}),webm[-2:])
        self.c.request(video['url'],None,416,{'HTTP_RANGE':'bytes=250-'})
        self.assertEqual(self.c.request(QA),raw)
        self.assertNotIn('base64',self.c.request(BASE+'plan.md').decode())
        import io, zipfile
        files=[m['url'] for m in issue['media']]
        archive=dict(prefix='bug-qa-1-1',files=files)
        client.request('/api/media/archive',archive,401)
        client.request('/api/media/archive',archive,403,key)
        with zipfile.ZipFile(io.BytesIO(self.c.request('/api/media/archive',archive))) as bundle:
            self.assertEqual(bundle.read('bug-qa-1-1-01.png'),base64.b64decode(png))
            self.assertEqual(bundle.read('bug-qa-1-1-02.webm'),webm)
        with storage.database() as db:
            db.execute("INSERT OR REPLACE INTO qa_evidence VALUES(800,?,1,'test','pf-task-42')",(result['id'],))
        linked=self.c.request('/api/board/800/901')['tasks'][0]
        self.assertFalse(linked['issues'])
        self.assertEqual(linked['planfixIssues'][0]['media'],issue['media'])
        self.assertFalse(linked['planfixIssues'][1].get('media'))
