"""S3 credentials use temporary user-protected fixtures and a simulated service."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock,patch
import json,os,time,unittest
from minio.error import S3Error

from desktop import Window,create_root
from manager import Manager,Problem
from repository import Storage
import s3_credentials as keys


class S3Credentials(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home=Path(temp.name)
        self.file=self.home/'test-credentials'
        env=patch.dict(os.environ,{'SDV_S3_ACCESS_KEY':'','SDV_S3_SECRET_KEY':'',
                       'LIVE_S3':'0','SDV_CREDENTIALS':str(self.file)})
        env.start()
        self.addCleanup(env.stop)
        self.s=Storage('s3',str(self.home/'repository'),'https://s3.example.test','farm-bucket')

    def test_legacy_configuration_and_priority(self):
        (self.home/'repository.json').write_text(json.dumps(dict(mode='s3',folder=self.s.folder,
                                        endpoint=self.s.endpoint,bucket=self.s.bucket)))
        self.assertEqual(Storage.load(self.home),self.s)
        with self.assertRaisesRegex(Problem,'Access Key'):keys.credentials(self.s)
        self.file.write_text('ignored\nID: file-id\nSecret: file-secret\n',encoding='utf8')
        self.assertEqual(keys.credentials(self.s),('file-id','file-secret'))
        with patch.dict(os.environ,{'SDV_S3_ACCESS_KEY':'env-id','SDV_S3_SECRET_KEY':'env-secret'}):
            self.assertEqual(keys.credentials(self.s),('env-id','env-secret'))
            with patch('minio.Minio') as ctor:
                manager=Manager(home=self.home,saves_root=self.home/'Saves')
                manager.cache.connect()
                self.assertEqual(ctor.call_args.kwargs['access_key'],'env-id')
                self.assertEqual(ctor.call_args.kwargs['secret_key'],'env-secret')

    @unittest.skipUnless(os.name=='nt','Requires Windows DPAPI')
    def test_encryption_scope_and_corruption(self):
        saved=keys.seal(self.s,'test-user','only-test-secret')
        self.assertNotIn('only-test-secret',repr(saved))
        self.assertNotIn('only-test-secret',saved.sealed)
        with patch.dict(os.environ,{'SDV_S3_ACCESS_KEY':'dummy','SDV_S3_SECRET_KEY':'dummy'}):
            self.assertEqual(keys.credentials(saved),('test-user','only-test-secret'))
            for tampered in (replace(saved,endpoint='https://different.test'),replace(saved,bucket='different'),
                              replace(saved,sealed='invalid!')):
                with self.assertRaises(Problem):keys.credentials(tampered)

    def test_invalid_pair(self):
        for access,secret in [('one',''),('','two'),('access','token\nextra')]:
            with self.assertRaises(Problem):keys.seal(self.s,access,secret)

    def test_probe_only_reads_and_redacts_server_errors(self):
        conn=Mock()
        with patch('s3_credentials.client',return_value=conn):
            self.assertIn('连接成功',keys.probe(self.s))
            self.assertEqual([c[0] for c in conn.method_calls],['stat_object'])
            conn.stat_object.side_effect=S3Error(code='NotFound',message='dummy',resource=None,
                                                request_id=None,host_id=None,response=None)
            conn.bucket_exists.return_value=True
            self.assertIn('暂未找到',keys.probe(self.s))
            conn.stat_object.side_effect=S3Error(code='AccessDenied',message='private-text',resource=None,
                                                request_id=None,host_id=None,response=None)
            with self.assertRaisesRegex(Problem,'访问被拒绝') as error:keys.probe(self.s)
            self.assertNotIn('private-text',str(error.exception))
            conn.stat_object.side_effect=OSError('do-not-report-this')
            with self.assertRaises(Problem) as error:keys.probe(self.s)
            self.assertNotIn('do-not-report-this',str(error.exception))

    def ui(self):
        root=create_root()
        root.withdraw()
        self.addCleanup(root.destroy)
        m=Manager(home=self.home,saves_root=self.home/'saves',seed=None,log=lambda _:None)
        ui=Window(root,m)
        ui.read_shared_mods=Mock()
        panel=ui.warehouse()
        panel.mode.current(1)
        panel.changed()
        panel.endpoint.set(self.s.endpoint)
        panel.bucket.set(self.s.bucket)
        return ui,panel

    def pump(self,ui):
        limit=time.monotonic()+7
        while ui.busy and time.monotonic()<limit:
            ui.root.update()
            time.sleep(.01)
        ui.root.update()
        self.assertFalse(ui.busy)

    @unittest.skipUnless(os.name=='nt','Requires Windows DPAPI')
    def test_edit_test_save_reopen_rotate_and_forget(self):
        ui,w=self.ui()
        self.assertEqual(w.secret_input.cget('show'),'●')
        w.access.set('example-user')
        w.save_btn.invoke()
        self.assertIn('同时填写',w.feedback.cget('text'))
        self.assertFalse((self.home/'repository.json').exists())
        w.secret.set('dummy-test-value')
        with patch('s3_credentials.client',return_value=Mock()) as conn:
            w.test_btn.invoke()
            self.pump(ui)
            self.assertEqual(keys.credentials(conn.call_args.args[0]),('example-user','dummy-test-value'))
            self.assertFalse((self.home/'repository.json').exists())
            self.assertFalse(ui.m.cache.storage.s3)
            self.assertIn('连接成功',w.feedback.cget('text'))
        w.save_btn.invoke()
        self.pump(ui)
        path=self.home/'repository.json'
        original=path.read_text(encoding='utf8')
        self.assertNotIn('example-user',original)
        self.assertNotIn('dummy-test-value',original)
        self.assertEqual(keys.credentials(Storage.load(self.home)),('example-user','dummy-test-value'))
        self.assertEqual(w.secret.get(),'')
        w.close()
        w=ui.warehouse()
        self.assertFalse(w.access.get() or w.secret.get())
        self.assertTrue(w.save_btn.instate(['disabled']))
        self.assertIn('已加密',w.key_hint.cget('text'))
        w.bucket.set('new-bucket')
        self.assertFalse(w.settings().sealed)
        w.bucket.set(self.s.bucket)
        w.access.set('next-id')
        w.secret.set('next-secret')
        w.save_btn.invoke()
        self.pump(ui)
        self.assertEqual(keys.credentials(Storage.load(self.home)),('next-id','next-secret'))
        w.clear_btn.invoke()
        self.assertTrue(w.save_btn.instate(['!disabled']))
        w.close()
        self.assertEqual(keys.credentials(Storage.load(self.home)),('next-id','next-secret'))
        w=ui.warehouse()
        w.clear_btn.invoke()
        w.save_btn.invoke()
        self.pump(ui)
        self.assertEqual(Storage.load(self.home).sealed,'')
        w.close()

    def test_missing_credentials_and_cancel(self):
        ui,w=self.ui()
        w.save_btn.invoke()
        self.pump(ui)
        self.assertIn('未找到',w.feedback.cget('text'))
        self.assertFalse(ui.m.cache.storage.s3)
        w.secret.set('dummy-test-value')
        w.close()
        self.assertEqual(w.secret.get(),'')
        self.assertFalse((self.home/'repository.json').exists())


if __name__=='__main__':unittest.main()

