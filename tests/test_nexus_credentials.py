"""Use only disposable user folders, synthetic credentials and mocked Nexus responses."""
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import io
import os
import unittest

import member_sync
import nexus_credentials as nexus
import sdv
import update_sources
from manager import Problem


class NexusCredentials(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        self.legacy=self.base/'old-key'
        env=patch.dict(os.environ,LOCALAPPDATA=str(self.base),SDV_CREDENTIALS=str(self.legacy),NEXUS_API_KEY='')
        env.start()
        self.addCleanup(env.stop)
        api=patch('update_sources._metadata',return_value={
            'name':'Test Farmer','is_premium':False,'key':'test-key','email':'private@example.test'})
        self.api=api.start()
        self.addCleanup(api.stop)

    def test_fallbacks_and_secret_free_status(self):
        self.assertIsNone(nexus.source())
        with self.assertRaises(Problem):update_sources.api_key()
        self.legacy.write_text('\nlegacy-key\nID: unused\nSecret: unused',encoding='utf-8-sig')
        self.assertEqual(update_sources.api_key(),'legacy-key')
        os.environ['NEXUS_API_KEY']='env-key'
        self.assertEqual(update_sources.api_key(),'env-key')
        out=io.StringIO()
        with redirect_stdout(out):sdv.run(['nexus','status'])
        self.api.assert_not_called()
        self.assertIn('NEXUS_API_KEY',out.getvalue())
        self.assertNotIn('env-key',out.getvalue())
        self.assertFalse(nexus.path().exists())

    @unittest.skipUnless(os.name=='nt','Requires Windows DPAPI')
    def test_cli_save_is_shared_and_clear_resumes_fallback(self):
        os.environ['NEXUS_API_KEY']='env-key'
        out=io.StringIO()
        with patch('sys.stdin.isatty',return_value=True),patch('getpass.getpass',return_value='test-key'),redirect_stdout(out):
            sdv.run(['nexus','set'])
            sdv.run(['nexus','verify'])
            sdv.run(['nexus'])
        self.assertIn('普通账号',out.getvalue())
        self.assertIn('Test Farmer',out.getvalue())
        self.assertNotIn('test-key',out.getvalue())
        self.assertNotIn('private@example.test',out.getvalue())
        self.assertNotIn(b'test-key',nexus.path().read_bytes())
        self.assertEqual(nexus.source(),nexus.SAVED)
        with patch.dict(os.environ,SDV_HOME=str(self.base/'portable')):
            self.assertEqual(update_sources.api_key(),'test-key')
            with self.assertRaisesRegex(Problem,'Premium'):member_sync.membership('')
            self.api.return_value={'is_premium':True}
            self.assertEqual(member_sync.membership(''),'test-key')
            self.assertEqual(member_sync.membership('one-time'),'one-time')
            update_sources.request(update_sources.NEXUS+'1.json',('api.nexusmods.com',),key=True)
            self.assertEqual(self.api.call_args.args[1]['apikey'],'test-key')
        with redirect_stdout(out):sdv.run(['nexus','clear'])
        self.assertFalse(nexus.path().exists())
        self.assertEqual(nexus.api_key(),'env-key')

    @unittest.skipUnless(os.name=='nt','Requires Windows DPAPI')
    def test_failed_replacement_does_not_destroy_original_or_display_secret(self):
        nexus.verify('first',save=True)
        initial=nexus.path().read_bytes()
        self.api.side_effect=update_sources.PermissionDenied('leaked-second-key')
        with self.assertRaises(Problem) as err:nexus.verify('second-key',save=True)
        self.assertNotIn('second-key',str(err.exception))
        self.api.side_effect=None
        with patch('nexus_credentials.os.replace',side_effect=OSError('disk full')):
            with self.assertRaises(Problem):nexus.verify('second-key',save=True)
        self.assertEqual(nexus.path().read_bytes(),initial)
        self.assertEqual(nexus.api_key(),'first')
        self.assertEqual(list(nexus.path().parent.iterdir()),[nexus.path()])
        nexus.path().write_bytes(b'broken')
        os.environ['NEXUS_API_KEY']='different-account'
        with self.assertRaisesRegex(Problem,'无法读取'):nexus.api_key()

    def test_reject_bad_inputs_and_bad_validation_responses(self):
        for key in ['white space','a\nb','中文',' '*4]:
            with self.assertRaises(Problem):nexus.verify(key,save=True)
        self.api.assert_not_called()
        for response in [None,{}, {'is_premium':'false'}, {'is_premium':1}]:
            self.api.return_value=response
            with self.assertRaises(Problem):nexus.verify('key',save=True)
        self.assertFalse(nexus.path().exists())
        self.api.return_value={'name':'A','is_premium':True,'premium_expires_at':'2027-02-15T00:00:00Z'}
        self.assertIn('2027-02-15',nexus.verify('key').label())
        self.api.return_value={'name':'A','is_premium':True}
        self.assertIn('未提供到期日',nexus.verify('key').label())
