"""Only public stable tags from the configured project can be offered."""
import unittest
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
