import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from deploy.pages import render


class PageTests(unittest.TestCase):
    def test_redirect(self):
        page=render('1.1.1.1')
        self.assertIn('href="https://1.1.1.1/"',page)
        self.assertNotIn('location.search',page)
        for host in ('localhost','127.0.0.1','10.0.0.1','1.1.1.1/?','1.1.1.1:9443','1.1.1.1"'):
            with self.assertRaises(ValueError):
                render(host)


@unittest.skipUnless(os.name=='posix','Linux server only')
class DeploymentTests(unittest.TestCase):
    def setUp(self):
        from deploy import rollout
        self.r=rollout
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name)
        for name in ['UPSTREAM','SLOTS','ENV']:
            self.enterContext(patch.object(rollout,name,base/name))
        rollout.ENV.write_text('QA_ALT_ORIGIN=https://qa.example.org\n')
        self.previous='proxy_pass http://127.0.0.1:8180;\n'
        rollout.UPSTREAM.write_text(self.previous)
        for name in ['run','build','probe','check_head','drain']:
            setattr(self,name,self.enterContext(patch.object(rollout,name)))
        self.enterContext(patch.object(rollout.time,'sleep'))
        self.rev='1'*40

    def test_failed_start_leaves_traffic_untouched(self):
        self.probe.side_effect=RuntimeError('not ready')
        with self.assertRaises(RuntimeError):
            self.r.rollout(self.rev)
        self.assertEqual(self.r.UPSTREAM.read_text(),self.previous)
        self.run.assert_any_call('systemctl','disable','--now','ygqa@8181.service')
        self.assertNotIn('reload',str(self.run.call_args_list))

    def test_reject_obsolete_revision(self):
        self.check_head.side_effect=[None,RuntimeError('newer main')]
        with self.assertRaises(RuntimeError):
            self.r.rollout(self.rev)
        self.assertEqual(self.r.UPSTREAM.read_text(),self.previous)

    def test_revert_after_external_failure(self):
        self.probe.side_effect=[None,None,RuntimeError('TLS')]
        with self.assertRaises(RuntimeError):
            self.r.rollout(self.rev)
        self.assertEqual(self.r.UPSTREAM.read_text(),self.previous)
        self.assertEqual(str(self.run.call_args_list).count("'reload'"),2)

    def test_good_release(self):
        self.r.rollout(self.rev)
        self.assertIn('8181',self.r.UPSTREAM.read_text())
        self.run.assert_any_call('systemctl','stop','ygqa.service')
        self.assertEqual(self.probe.call_count,3)
