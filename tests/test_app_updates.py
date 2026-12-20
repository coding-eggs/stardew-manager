"""Only public stable tags from the configured project can be offered."""
import hashlib
import io
from pathlib import Path
import tempfile
import unittest
import zipfile
from unittest.mock import patch

import app_updates


class AppUpdatesTests(unittest.TestCase):
    @patch('app_updates.request', side_effect=app_updates.Problem('API quota'))
    @patch('app_updates.urllib.request.build_opener')
    def test_public_release_redirect_fallback(self, build, request):
        opener = build.return_value
        reply = opener.open.return_value.__enter__.return_value
        reply.geturl.return_value = app_updates.RELEASES + '/tag/v99.0.0'
        self.assertEqual(app_updates.newer_tag(), 'v99.0.0')
        req = opener.open.call_args.args[0]
        self.assertEqual(req.full_url, app_updates.RELEASES + '/latest')
        self.assertEqual(set(req.headers), {'User-agent'})
        for url in ['https://example.net/releases/tag/v99.0.0', app_updates.RELEASES + '/tag/v1.4.0-rc1']:
            reply.geturl.return_value = url
            with self.assertRaises(ValueError):
                app_updates.newer_tag()

    @patch('app_updates.VERSION','1.3.0')
    @patch('app_updates.request')
    def test_numeric_order_and_no_user_credentials(self, request):
        for tag, expected in [('v1.2.11',None), ('1.3.0',None), ('v1.3.1','v1.3.1'),
                              ('v1.10.0','v1.10.0'), ('2.0.0','2.0.0')]:
            with self.subTest(tag=tag):
                request.return_value=dict(tag_name=tag,draft=False,prerelease=False)
                self.assertEqual(app_updates.newer_tag(),expected)
                request.assert_called_once_with(
                    'https://api.github.com/repos/coding-eggs/stardew-manager/releases/latest',
                    ('api.github.com',),limit=1024*1024)
                request.reset_mock()

    @patch('app_updates.request')
    def test_reject_unpublished_versions_and_invalid_tags(self, request):
        release=dict(tag_name='v9.0.0',draft=False,prerelease=False)
        for data in (None, [], {'tag_name':'v9.0.0'}, dict(release,draft=True),
                     dict(release,prerelease=True), dict(release,tag_name='v9.0.0-rc.1'),
                     dict(release,tag_name='v9.0.0/../../other'), dict(release,tag_name=1)):
            with self.subTest(data=data):
                request.return_value=data
                with self.assertRaises(ValueError):app_updates.newer_tag()


class InstallTests(unittest.TestCase):
    tag='v99.0.0'

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve()/'目录 with spaces'
        self.base.mkdir()
        self.home=self.base/'local'
        self.home.mkdir()
        self.rules=self.base/'defaults'
        self.rules.mkdir()
        (self.rules/'relationships.json').write_bytes(b'default')
        (self.base/'FarmMods.exe').write_bytes(b'old')
        (self.base/'farmmods.install').write_text(app_updates.VERSION+'\n')
        self.patch('BASE',self.base)
        self.patch('HOME',self.home)
        self.patch('APP',self.rules)
        self.patch('INSTALLED',True)
        self.patch('supported').return_value=True
        self.version=self.patch('file_version')
        self.version.side_effect=lambda path:app_updates.VERSION if path.parent==self.base else '99.0.0'
        self.launch=self.patch('_launch')
        self.request=self.patch('request')
        self.build=self.patch('urllib.request.build_opener')
        self.asset(app_updates.SETUP,b'installer')

    def patch(self,key,*args):
        p=patch('app_updates.'+key,*args)
        self.addCleanup(p.stop)
        return p.start()

    def asset(self,name,data):
        self.url=f'{app_updates.RELEASES}/download/{self.tag}/{name}'
        self.record=dict(name=name,size=len(data),digest='sha256:'+hashlib.sha256(data).hexdigest(),
                         browser_download_url=self.url)
        self.request.return_value=dict(tag_name=self.tag,prerelease=False,draft=False,assets=[self.record])
        self.build.return_value.open.return_value=io.BytesIO(data)

    def run_install(self,cancel=False):
        app_updates.install(self.tag,lambda _:None,lambda:cancel)

    def test_installer_handoff_and_cleanup(self):
        self.run_install()
        package,args=self.launch.call_args.args
        self.assertEqual(package.read_bytes(),b'installer')
        self.assertIn('/DIR='+str(self.base),args)
        self.assertIn('/FARMMODSUPDATE='+app_updates.VERSION,args)
        self.assertTrue({'/SILENT','/NORESTART','/NOCLOSEAPPLICATIONS'}.issubset(args))
        req=self.build.return_value.open.call_args.args[0]
        self.assertEqual(req.full_url,self.url)
        self.assertEqual(set(req.headers),{'User-agent'})
        other=self.base/('.farmmods-update-'+'a'*32)
        other.mkdir()
        (other/app_updates.SETUP).touch()
        app_updates.cleanup()
        self.assertFalse(package.parent.exists())
        self.assertTrue((other/app_updates.SETUP).exists())

    def test_refuse_unverified_and_cancelled_install(self):
        for change in [dict(size=5),dict(size=80),dict(digest='sha256:'+'0'*64),
                       dict(digest=None),dict(size=app_updates.MAX_BYTES+1),
                       dict(browser_download_url='https://example.org/'+app_updates.SETUP),
                       dict(name='unexpected.exe'),{}]:
            self.asset(app_updates.SETUP,b'installer')
            self.record.update(change)
            with self.subTest(change=change), self.assertRaises(app_updates.Problem):
                self.run_install(cancel=not change)
            self.assertFalse(list(self.base.glob('.farmmods-update-*')))
        self.launch.assert_not_called()

    def test_stale_release_and_mismatched_exe_version(self):
        for change in [dict(tag_name='v99.0.1'),dict(prerelease=True),dict(draft=True),dict(assets=[])]:
            self.asset(app_updates.SETUP,b'installer')
            self.request.return_value.update(change)
            with self.assertRaises(app_updates.Problem):self.run_install()
        self.build.assert_not_called()
        self.asset(app_updates.SETUP,b'installer')
        self.version.side_effect=None
        self.version.return_value=app_updates.VERSION
        with self.assertRaises(app_updates.Problem):self.run_install()
        self.launch.assert_not_called()

    def test_external_and_insecure_redirects_are_rejected(self):
        redirect=app_updates._ReleaseRedirect(app_updates.HOSTS)
        req=app_updates.urllib.request.Request(self.url)
        for url in ('https://other.github.com/file','https://example.org/file','http://github.com/file'):
            with self.assertRaises(app_updates.Problem):
                redirect.redirect_request(req,None,302,'',{},url)

    def portable(self,extra=None):
        self.patch('INSTALLED',False)
        (self.base/'farmmods.install').unlink()
        (self.base/'sdv.exe').write_bytes(b'old')
        (self.base/'relationships.json').write_bytes(b'custom')
        (self.home/'profile.json').write_bytes(b'mine')
        data=io.BytesIO()
        with zipfile.ZipFile(data,'w') as z:
            for name in app_updates.FILES:z.writestr('FarmMods/'+name,b'new')
            if extra:z.writestr('FarmMods/'+extra,b'bad')
        self.asset(app_updates.PORTABLE,data.getvalue())

    def test_portable_keeps_overrides_and_user_data(self):
        self.portable()
        self.run_install()
        self.launch.assert_called_once_with(self.base/'FarmMods.exe')
        self.assertEqual((self.home/'profile.json').read_bytes(),b'mine')
        self.assertEqual((self.base/'relationships.json').read_bytes(),b'custom')
        for name in ('FarmMods.exe','sdv.exe','sdv.cmd'):
            self.assertEqual((self.base/name).read_bytes(),b'new')

    def test_portable_rolls_back_on_launch_failure(self):
        self.portable()
        self.launch.side_effect=OSError('blocked')
        with self.assertRaises(OSError):self.run_install()
        for name in ('FarmMods.exe','sdv.exe'):
            self.assertEqual((self.base/name).read_bytes(),b'old')
        self.assertFalse((self.base/'sdv.cmd').exists())
        self.assertEqual((self.home/'profile.json').read_bytes(),b'mine')

    def test_portable_cannot_overwrite_local_files(self):
        self.portable('local/profile.json')
        with self.assertRaises(app_updates.Problem):self.run_install()
        self.assertEqual((self.home/'profile.json').read_bytes(),b'mine')
        self.launch.assert_not_called()
