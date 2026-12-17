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

    def test_context_binds_task_to_release_and_reads_description_files_only(self):
        import base64
        from app import taskcontext
        self.load()
        endpoint='/api/board/800/901/test-context'
        png=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')
        source={'task':{'id':901,'name':'Задача','description':
            '<p>Описание</p><script>not in prompt</script><div>Строка 2</div><img src="https://outside.invalid/image.png">'}}
        files={'files':[dict(id=42,name='Кадр.PNG'),dict(id=44,name='Внешний.png',link='https://outside.invalid'),
                        dict(id=45,name='Запись.mp4'),dict(id=46,name='Документ.pdf'),dict(id=42,name='Кадр.PNG')]}
        with patch.object(taskcontext,'_get',side_effect=[source,files,png]) as fetch:
            self.client.request('/api/board/800/999/test-context',None,404)
            self.client.request('/api/board/999/901/test-context',None,404)
            self.client.request(endpoint,None,403,{'HTTP_X_QA':''})
            self.client.request(endpoint,None,401,{'HTTP_X_QA_CODEX':'invalid'})
            fetch.assert_not_called()
            result=self.client.request(endpoint)
            self.assertEqual([c.args[0] for c in fetch.call_args_list],
                             ['task/901?fields=id,name,description','task/901/files?onlyFromDescription=true','file/42/download'])
            self.assertEqual(result['description'],'Описание\nСтрока 2')
            self.assertEqual(result['title'],'Задача')
            self.assertEqual(result['warnings'],[])
            self.assertEqual(result['images'][0]['size'],len(png))
            self.assertNotIn('data',result['images'][0])
            self.assertEqual((storage.DATA/'kit-materials'/result['images'][0]['sha256']).read_bytes(),png)
            self.assertNotIn('outside.invalid',str(result))
            self.assertIn('no-store',self.client.headers['Cache-Control'])
            self.client.request('/api/password',dict(password='local-test-only'))
            Browser(self).request(endpoint,None,401)
            self.assertEqual(fetch.call_count,3)

    def test_context_handles_partial_images_and_wrong_task(self):
        from app import taskcontext
        self.load()
        endpoint='/api/board/800/901/test-context'
        with patch.object(taskcontext,'_get',return_value={'task':{'id':902,'name':'Other'}}):
            self.client.request(endpoint,None,502)
        task={'task':{'id':901,'name':'Задача','description':'<p>One</p><img src="data:image/png;base64,broken!">'}}
        with patch.object(taskcontext,'_get',side_effect=[task,{'files':[dict(id=1,name='a.jpg')]},b'<html>']):
            result=self.client.request(endpoint)
            self.assertTrue(result['warnings'])
            self.assertEqual(result['images'],[])
            self.assertEqual(result['description'],'One')
        with patch.object(taskcontext,'_get',side_effect=[task,storage.Problem('Forbidden',502)]):
            self.assertTrue(self.client.request(endpoint)['warnings'])

    def test_signed_planfix_image_when_description_file_list_is_empty(self):
        import base64
        self.load()
        png=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')
        signed='/?action=getfile&uniqueid=42&planfixauth=sample-auth-for-test'
        html='<p>Description</p><img src="https://example.planfix.ru'+signed.replace('&','&amp;')+'">'
        body={'result':'success','task':{'id':901,'name':'Task','description':html}}
        def response(value):
            r=MagicMock(status=200,length=0)
            r.read.return_value=value if isinstance(value,bytes) else json.dumps(value).encode()
            return r
        redirect=MagicMock(status=302)
        redirect.getheader.return_value='https://planfix.storage.yandexcloud.net/object?signature=example'
        conn=MagicMock()
        conn.getresponse.side_effect=[response(body),response(dict(result='success',files=[])),redirect]
        with patch.object(planfix,'request_slot'),patch.object(planfix,'connection',return_value=conn),\
             patch.object(planfix.http.client,'HTTPSConnection') as cdn:
            cdn.return_value.getresponse.return_value=response(png)
            context=self.client.request('/api/board/800/901/test-context')
            self.assertEqual(conn.request.call_args.args,('GET',signed))
            self.assertNotIn('Authorization',conn.request.call_args.kwargs['headers'])
            self.assertNotIn('Authorization',cdn.return_value.request.call_args.kwargs['headers'])
        self.assertEqual(context['warnings'],[])
        self.assertEqual(context['description'],'Description')
        self.assertEqual((storage.DATA/'kit-materials'/context['images'][0]['sha256']).read_bytes(),png)
        for part in ['planfixauth','sample-auth-for-test','signature=','example-token']:
            self.assertNotIn(part,json.dumps(context))

    def test_kit_materials_private_list_and_selective_binary(self):
        from app import taskcontext, follows
        import hashlib, secrets
        self.load()
        self.client.request('/api/password',dict(password='local-test-only'))
        token='codex_'+secrets.token_urlsafe(32)
        auth={'HTTP_X_QA_CODEX':token}
        with storage.database() as db:
            db.execute("INSERT INTO codex_devices(uid,digest,code,created) VALUES(1,?,'QA',0)",(server.uid_key(token),))
            db.execute("INSERT INTO users(name,login,role) VALUES('Other','other','tester')")
            other='codex_'+secrets.token_urlsafe(32)
            db.execute('INSERT INTO codex_keys VALUES(2,?,0)',(server.uid_key(other),))
        one=b'GIF89a'+b'1'*40
        two=b'\xff\xd8\xff'+b'2'*40
        source={'task':dict(id=901,name='Example',description='<p>Task</p>')}
        files={'files':[dict(id=5,name='Screen.gif'),dict(id=6,name='State.jpg'),dict(id=7,name='Copy.gif')]}
        endpoint='/api/board/800/901/test-context'
        with patch.object(taskcontext,'_get',side_effect=[source,files,one,two,one]) as upstream:
            context=self.client.request(endpoint)
            ref=context['materials']['ref']
            api='/api/kit/materials/'+ref
            self.assertRegex(ref,r'^[a-f0-9]{32}$')
            self.assertNotIn('base64',json.dumps(context))
            self.client.request(api,None,401)
            self.client.request(api+'/IMG-02',None,401,{'HTTP_X_QA_CODEX':'invalid'})
            for suffix in ('','/IMG-02'):
                self.client.request(api+suffix,None,404,{'HTTP_X_QA_CODEX':other})
            self.client.request(api,{},405,auth)
            self.client.request(api,None,400,dict(auth,QUERY_STRING='x=1'))
            self.client.request(endpoint,None,403,auth)
            # The manifest is metadata only. Reading it must not even open an image.
            with patch.object(Path,'open',side_effect=AssertionError('unexpected file read')):
                manifest=self.client.request(api,None,200,auth)
            self.assertEqual(manifest,{**context['materials'],'images':context['images']})
            self.assertEqual((manifest['task'],manifest['rid'],manifest['tag']),('901',800,'v2.10.0'))
            self.assertEqual([i['id'] for i in manifest['images']],['IMG-01','IMG-02'])
            wanted=manifest['images'][1]
            self.assertEqual(wanted,dict(id='IMG-02',name='State.jpg',size=len(two),mime='image/jpeg',
                                         sha256=hashlib.sha256(two).hexdigest()))
            self.client.request(api+'/IMG-03',None,404,auth)
            self.assertEqual(self.client.request(api+'/IMG-02',None,200,auth),two)
            self.assertEqual(self.client.headers['Content-Type'],'image/jpeg')
            self.assertEqual(self.client.headers['ETag'],'"'+wanted['sha256']+'"')
            self.assertIn('no-store',self.client.headers['Cache-Control'])
            self.assertEqual(upstream.call_count,5)
        with storage.database() as db:
            db.execute("UPDATE releases SET items='{}' WHERE id=800")
        self.client.request(api,None,404,auth)
        self.load()
        with storage.database() as db:
            db.execute('DELETE FROM codex_devices WHERE uid=1')
        self.client.request(api+'/IMG-01',None,401,auth)
        root=storage.DATA/'kit-materials'
        self.assertEqual(len(list(root.iterdir())),2)
        with patch.object(time,'time',return_value=manifest['expires']):
            with storage.database() as db:
                db.execute('INSERT INTO codex_keys VALUES(1,?,0)',(server.uid_key(token),))
            self.client.request(api,None,404,auth)
            self.client.request(api+'/IMG-02',None,404,auth)
            follows.cleanup_tick()
        self.assertEqual(list(root.iterdir()),[])
        with storage.database() as db:
            self.assertFalse(db.execute('SELECT 1 FROM kit_images').fetchone())

    def test_resume_retest_only_for_own_selected_bugs_after_expiry(self):
        from app import taskcontext
        import secrets
        self.load()
        self.client.request('/api/password',dict(password='local-test-only'))
        def credential(uid):
            token='codex_'+secrets.token_urlsafe(32)
            with storage.database() as db:
                db.execute('INSERT INTO codex_keys VALUES(?,?,0)',(uid,server.uid_key(token)))
            return {'HTTP_X_QA_CODEX':token}
        with storage.database() as db:
            db.execute("INSERT INTO users(name,login,role) VALUES('Other','other','tester')")
        auth,other=credential(1),credential(2)
        task='/api/board/800/901'
        handoff=task+'/test-request'
        endpoint='/api/kit/tasks/901/retest'
        sample=dict(name='Main',status='Разработка',updated=1,treeLoaded=True,checklist=[],subtasks=[
          dict(id=902,name='Тест',status='В работе',done=False,children=[
            dict(id=903,name='Bug: A',status='На тест',done=False,description='Original'),
            dict(id=904,name='Bug: B',status='В ретест',done=False,description='Not selected')])])
        def save():
            with storage.database() as db:
                db.execute('UPDATE releases SET items=? WHERE id=800',(json.dumps({'901':sample}),))
        save()
        self.client.request(endpoint,None,401)
        self.client.request(endpoint,None,404,auth)
        args=dict(stamp=self.client.request(task)['requestStamp'],bugs=['903'],context=True,device='ios')
        self.client.request(handoff,dict(args,device='unknown'),422)
        self.client.request(handoff,args,403,auth)
        self.client.request(handoff,dict(args,bugs=['902']),409)
        self.client.request(handoff,dict(args,bugs=['903','903']),422)
        self.assertFalse(self.client.request(handoff,args)['changed'])
        self.assertEqual(self.client.request(endpoint,None,200,auth)['bugs'],[])
        bug=sample['subtasks'][0]['children'][0]
        bug.update(status='В ретест',description='Updated')
        save()
        self.assertTrue(self.client.request(handoff,dict(args,bugs=['904']))['changed'])
        with patch.object(time,'time',return_value=time.time()+7*86400):
            self.client.request(endpoint,None,404,other)
            self.client.request(endpoint,None,404,dict(auth,QUERY_STRING='tag=v9.99.0'))
            self.client.request(endpoint,{},405,auth)
            with patch.object(taskcontext,'_get') as get:
                result=self.client.request(endpoint,None,200,dict(auth,QUERY_STRING='tag=v2.10.0'))
                self.assertEqual(result['bugs'],[dict(id='903',status='В ретест',description='Updated',title='Bug: A')])
                self.assertEqual(result['device'],'ios')
                self.assertTrue(result['contextAvailable'])
                self.client.request(endpoint+'/context',None,404,other)
                get.assert_not_called()
                get.side_effect=[dict(task=dict(id=901,name='Main',description='Fresh')),dict(files=[dict(id=8,name='new.gif')]),b'GIF89a123']
                ctx=self.client.request(endpoint+'/context',None,200,auth)['context']
                self.assertEqual(ctx['description'],'Fresh')
                ref=ctx['materials']['ref']
                self.assertEqual(self.client.request('/api/kit/materials/'+ref+'/IMG-01',None,200,auth),b'GIF89a123')
        args.update(stamp=self.client.request(task)['requestStamp'],context=False)
        self.assertFalse(self.client.request(handoff,args)['changed'])
        self.client.request(endpoint+'/context',None,404,auth)
        bug.update(done=True)
        save()
        self.assertEqual(self.client.request(endpoint,None,200,auth)['bugs'],[])
        with storage.database() as db:
            db.execute("UPDATE releases SET items='{}' WHERE id=800")
        self.client.request(endpoint,None,404,auth)

    def test_media_presence_without_downloading_files(self):
        from app import attachments, taskcontext
        attachments._available.cache_clear()
        self.addCleanup(attachments._available.cache_clear)
        self.load()
        sample=dict(name='Test',status='В работе',updated=1,treeLoaded=True,checklist=[],subtasks=[
            dict(id=n,name='Bug: Example',done=False,status='На тест',inlineMedia=n==102) for n in range(100,103)])
        with storage.database() as db:
            db.execute('UPDATE releases SET items=? WHERE id=800',(json.dumps({'901':sample}),))
        url='/api/board/800/901/bug-media/'
        headers={'QUERY_STRING':'check=1'}
        with patch.object(taskcontext,'_get',side_effect=[
                {'files':[dict(id=1,name='document.pdf'),dict(id=2,name='external.jpg',link='external')]},
                {'files':[dict(id=3,name='clip.webm')]}]) as get:
            self.client.request(url+'999',None,404,headers)
            self.client.request(url+'100',None,403,{**headers,'HTTP_X_QA':''})
            for _ in range(2):
                for n in range(100,103):
                    self.assertEqual(self.client.request(url+str(n),None,200,headers),dict(bug=str(n),available=n!=100))
            self.assertEqual([c.args[0] for c in get.call_args_list],['task/100/files','task/101/files'])
        self.assertFalse(taskcontext.has_inline_media('<img src="https://outside.invalid/p.png">'))
        self.assertTrue(taskcontext.has_inline_media('<img src="data:image/gif;base64,R0lGODlhdGVzdA==">'))

    def test_browser_bug_attachments_are_scoped_and_zip_matches_originals(self):
        import io, zipfile, secrets
        from app import taskcontext
        self.load()
        self.client.request('/api/password',dict(password='local-test-only'))
        token='codex_'+secrets.token_urlsafe(32)
        sample=dict(name='Task',status='Разработка',updated=1,treeLoaded=True,checklist=[
            dict(id=91,name='Bug: Checklist',done=False)],subtasks=[
            dict(id=89,name='Bug: Review',done=False,status='На ревью'),
            dict(id=90,name='Test',done=False,status='На тест')])
        with storage.database() as db:
            db.execute('UPDATE releases SET items=? WHERE id=800',(json.dumps({'901':sample}),))
            db.execute("INSERT INTO codex_devices(uid,digest,code,created) VALUES(1,?,'QA',0)",(server.uid_key(token),))
            db.execute("INSERT INTO users(name,login,role) VALUES('Other','other','tester')")
        endpoint='/api/board/800/901/bug-media/'
        img=b'GIF89a'+b'a'*30
        video=b'\0\0\0\x20ftypisom'+b'0'*80
        source={'task':dict(id=89,name='Bug',description='<img src="https://outside.invalid/image.png">')}
        files={'files':[dict(name='../A.gif',id=1),dict(name='A.mp4',id=2),dict(name='copy.gif',id=3),
                        dict(name='private.png',link='https://outside.invalid',id=4),dict(name='other.pdf',id=5)]}
        with patch.object(taskcontext,'_get',side_effect=[source,files,img,video,img]) as get:
            for n in ('90','91','99'):
                self.client.request(endpoint+n,None,404)
            self.client.request(endpoint+'89',None,403,{'HTTP_X_QA':''})
            get.assert_not_called()
            result=self.client.request(endpoint+'89')
            self.assertEqual([c.args[0] for c in get.call_args_list],['task/89?fields=id,name,description',
                'task/89/files','file/1/download','file/2/download','file/3/download'])
        urls=[f['url'] for f in result['files']]
        self.assertEqual(len(urls),2)
        self.assertEqual(self.client.request(urls[0]),img)
        self.assertEqual(self.client.request(urls[1],None,206,{'HTTP_RANGE':'bytes=2-8'}),video[2:9])
        self.client.request(urls[0].replace('/api/attachments/','/api/kit/materials/'),None,404,{'HTTP_X_QA_CODEX':token})
        archive='/api/media/archive'
        args=dict(prefix='bug-89',files=urls)
        with zipfile.ZipFile(io.BytesIO(self.client.request(archive,args))) as bundle:
            self.assertEqual(bundle.namelist(),['bug-89-01.gif','bug-89-02.mp4'])
            self.assertEqual(bundle.read(bundle.namelist()[0]),img)
            self.assertEqual(bundle.read(bundle.namelist()[1]),video)
        self.client.request(archive,dict(args,prefix='../test'),422)
        self.client.request(archive,dict(args,files=['https://outside.invalid/']),404)
        with storage.database() as db:
            db.execute('UPDATE kit_sets SET uid=2')
        self.client.request(archive,args,404)
        self.client.request(urls[0],None,404)
        with storage.database() as db:
            db.execute('UPDATE kit_sets SET uid=1')
            db.execute('UPDATE releases SET items=? WHERE id=800',(json.dumps({'901':dict(sample,subtasks=[])}),))
        self.client.request(urls[1],None,404)
        self.client.request(archive,args,404)

    def test_custom_selection_all_statuses_and_namespaces(self):
        from app import kitresume
        self.load()
        sample=dict(name='Task',status='Разработка',updated=1,treeLoaded=True,checklist=[
            dict(id=88,name='Bug: Checklist',done=False)],subtasks=[
            dict(id=88,name='Bug: Closed',done=True,status='Выполненная'),
            dict(id=89,name='Bug: Review',done=False,status='На ревью')])
        with storage.database() as db:
            db.execute('UPDATE releases SET items=? WHERE id=800',(json.dumps({'901':sample}),))
        path='/api/board/800/901'
        view=self.client.request(path)
        args=dict(stamp=view['requestStamp'],bugs=['88','pf-item-88','89'],context=False)
        self.assertFalse(self.client.request(path+'/test-request',args)['changed'])
        self.client.request(path+'/test-request',dict(args,bugs=['qa-99-1']),409)
        view['tasks'][0]['issues']=[dict(key='14-2',title='QA')]
        self.assertIn('qa-14-2',kitresume.eligible(view['tasks'][0]))
        sample['subtasks'][1]['status']='В работе'
        with storage.database() as db:
            db.execute('UPDATE releases SET items=? WHERE id=800',(json.dumps({'901':sample}),))
        self.assertTrue(self.client.request(path+'/test-request',args)['changed'])

    def test_kit_dedup_expiry_and_limits(self):
        from app import taskcontext, kitmaterials
        self.load()
        raw=b'GIF89a'+b'test'*5
        body={'task':dict(id=901,name='Example',description='<p>Two requests</p>')}
        files={'files':[dict(id=5,name='screen.gif')]}
        endpoint='/api/board/800/901/test-context'
        with patch.object(taskcontext,'_get',side_effect=[body,files,raw]*4):
            a=self.client.request(endpoint)
            b=self.client.request(endpoint)
            with patch.object(kitmaterials,'MAX_SETS',2):
                self.client.request(endpoint,None,429)
            with patch.object(kitmaterials,'MAX_BYTES',1):
                self.client.request(endpoint,None,429)
        self.assertNotEqual(a['materials']['ref'],b['materials']['ref'])
        root=storage.DATA/'kit-materials'
        self.assertEqual(len(list(root.iterdir())),1)
        with storage.database() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM kit_sets').fetchone()[0],2)
            db.execute('UPDATE kit_sets SET expires=0 WHERE ref=?',(a['materials']['ref'],))
            kitmaterials.cleanup(db)
            self.assertTrue((root/b['images'][0]['sha256']).is_file())
            db.execute('DELETE FROM kit_sets')
            kitmaterials.cleanup(db)
            self.assertEqual(list(root.iterdir()),[])

    def test_signed_images_only_allow_exact_account_getfile_urls(self):
        from app import taskcontext
        url='https://example.planfix.ru/?action=getfile&uniqueid=42&planfixauth=sample-auth-for-test'
        for value in [url.replace('example.', 'other.'),url.replace('getfile','edit'),url+'&extra=1',
                      url.replace('https:', 'http:'),url.replace('uniqueid=42','uniqueid=invalid')]:
            self.assertFalse(taskcontext._signed_image(value))

    def test_context_download_redirect_is_scoped_and_has_no_credentials(self):
        from app import taskcontext
        conn=MagicMock()
        redirect=MagicMock(status=302)
        redirect.getheader.return_value='https://files.planfix.ru/temporary/file?signature=test'
        binary=MagicMock(status=200,length=0)
        binary.read.return_value=b'picture'
        conn.getresponse.side_effect=[redirect,redirect,redirect]
        with patch.object(planfix,'request_slot'),patch.object(planfix,'connection',return_value=conn),\
             patch.object(planfix.http.client,'HTTPSConnection') as cdn:
            cdn.return_value.getresponse.return_value=binary
            self.assertEqual(taskcontext._get('file/42/download',20,binary=True),b'picture')
            self.assertIn('Authorization',conn.request.call_args.kwargs['headers'])
            self.assertNotIn('Authorization',cdn.return_value.request.call_args.kwargs['headers'])
            self.assertEqual(cdn.return_value.request.call_args.args,('GET','/temporary/file?signature=test'))
            for loc in ['https://outside.invalid/file','http://example.planfix.ru/insecure']:
                redirect.getheader.return_value=loc
                with self.assertRaises(storage.Problem):
                    taskcontext._get('file/42/download',20,binary=True)
            self.assertEqual(cdn.call_count,1)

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
        with patch.dict(os.environ,QA_PLANFIX_RELEASES='800',QA_PLANFIX_AUTO='1'), patch.object(planfix,'_begin') as begin:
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
