"""Update review regressions. All profiles, archives and S3 objects are synthetic."""
import json
import unittest
from unittest.mock import Mock, patch

from tests import test_incremental as fixtures
from manager import PREFIX, Problem
from tests.test_incremental import FIRST
from update_window import UpdateChecks
from updates import Preferences, Report, apply_report, check


class Review(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.IncrementalInstall()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.m, self.s3 = self.fx.m, self.fx.s3

    def scan(self, *rows, prepare=True, upstream=False):
        self.s3.objects[PREFIX+'index.json'] = (json.dumps(rows).encode(), {})
        return check(self.m, ['A'], Preferences(prepare=prepare, upstream=upstream))['A']

    def test_relabelled_archive_never_hides_an_actual_update(self):
        self.fx.apply(FIRST)
        self.s3.downloads.clear()
        same = dict(self.fx.rows[FIRST], version='9.9', fileId=552211)
        for prepare in (False, True):
            result = self.scan(same, prepare=prepare)
            self.assertFalse(result.issues)
            self.assertFalse(result.changes)
        self.assertFalse(self.s3.downloads)
        latest = self.fx.package(FIRST, '2.0')
        result = self.scan(same, latest)
        self.assertEqual([i.new for i in result.ready], ['2.0'])
        self.assertEqual(self.s3.downloads, [PREFIX+latest['key']])

    def test_unsigned_upstream_archive_is_compared_after_download(self):
        self.fx.apply(FIRST)
        old = self.fx.rows[FIRST]
        data = dict(files=[dict(file_id=552211, name=old['name'], file_name=old['fileName'],
                                category_name='MAIN', version='9.9', size_in_bytes=old['bytes'])])
        def metadata(url, *args, **kwargs):
            return data if '/'+FIRST+'/' in url else dict(files=[])
        def download(record, path):
            path.write_bytes(self.s3.objects[PREFIX+old['key']][0])
        with patch('update_sources.request', side_effect=metadata), \
             patch('update_sources.fetch_upstream', side_effect=download) as fetch:
            result = self.scan(upstream=True)
        fetch.assert_called_once()
        self.assertFalse(result.issues)
        self.assertFalse(result.changes)
        self.assertFalse(fetch.call_args.args[1].exists())

    def test_changed_archive_without_component_upgrade_requires_review(self):
        self.fx.apply(FIRST)
        old = self.fx.rows[FIRST]
        updated = dict(old, version='9.9', fileId=552211)
        updated.update(self.fx.archive('Repack', {
            'Test/manifest.json': json.dumps(dict(UniqueID=old['name'], Version='1.0.0', EntryDll='Test.dll')),
            'Test/Test.dll': 'changed',
        }))
        result = self.scan(updated)
        self.assertFalse(result.ready)
        self.assertIn('组件版本', result.changes[0].reason)
        self.assertIn('核对', result.changes[0].reason)
        with self.assertRaises(Problem):
            apply_report(self.m, result)
        self.assertNotIn(PREFIX+'versions.json', self.s3.objects)
        self.assertEqual(self.m.current('A')['packages'][FIRST], '1.0')

    def test_multi_component_release_can_update_only_one_component(self):
        old = self.m.lib.items[FIRST]
        def bundle(version):
            return self.fx.archive('Bundle', {
                'Test/manifest.json': json.dumps(dict(UniqueID=old['name'], Version='1.0')),
                'Other/manifest.json': json.dumps(dict(UniqueID='Fixture.Other', Version=version)),
            })
        old.update(bundle('3.0'))
        self.fx.apply(FIRST)
        updated = dict(old, version='2.0', fileId=552211, **bundle('3.1'))
        result = self.scan(updated)
        self.assertEqual([i.new for i in result.ready], ['2.0'])

    def test_translation_with_no_component_manifest_is_still_reviewable(self):
        patch_id = self.fx.add_translation()
        self.fx.apply(FIRST, chinese=True)
        updated = dict(self.fx.rows['zh'], version='2.0', fileId=552211)
        updated.update(self.fx.archive('Translation', {'Test/i18n/zh.json': '{"title":"new"}'}))
        result = self.scan(updated)
        self.assertEqual([i.key for i in result.ready], ['z'+str(patch_id)])

    def pending(self):
        self.fx.apply(FIRST)
        report = self.scan(self.fx.package(FIRST, '2.0'))
        ui = Mock(m=self.m, active='A', rev=report.rev)
        checks = UpdateChecks(ui, automatic=False)
        self.addCleanup(checks.shutdown)
        checks.reports['A'] = report
        return checks, report, report.ready[0].prepared.path

    def test_cancel_discards_partial_result_only(self):
        checks, prior, path = self.pending()
        fresh = self.scan(self.fx.package(FIRST, '3.0'))
        scratch = fresh.ready[0].prepared.path
        checks.stop()
        checks.receive('update-result', (None, {'A':fresh}, ''))
        self.assertIs(checks.report(), prior)
        self.assertTrue(path.exists())
        self.assertFalse(scratch.exists())
        self.assertIn('取消', checks.error)

    def test_scan_failure_preserves_pending_until_replaced(self):
        checks, prior, path = self.pending()
        checks.receive('update-result', (None, {}, '初始化失败'))
        self.assertIs(checks.report(), prior)
        self.assertTrue(path.exists())
        self.assertIn('初始化失败', checks.error)
        for revision in ('', prior.rev):
            failed = Report('A', revision, issues=['仓库不可用'], storage=self.m.cache.storage)
            checks.receive('update-result', ('A', {'A':failed}, ''))
            self.assertIs(checks.report(), prior)
            self.assertTrue(path.exists())
            self.assertIn('仓库不可用', prior.refresh_error)
        fresh = self.scan(self.fx.package(FIRST, '3.0'))
        checks.receive('update-result', (None, {'A':fresh}, ''))
        self.assertIs(checks.report(), fresh)
        self.assertFalse(path.exists())
        self.assertEqual([i.new for i in fresh.ready], ['3.0'])

    def test_preserved_review_expires_when_profile_revision_changes(self):
        checks, _, path = self.pending()
        checks.ui.rev = 'another-revision'
        checks.receive('update-result', (None, {}, '检查失败'))
        self.assertIsNone(checks.report())
        self.assertFalse(path.exists())
        self.assertNotIn('已保留', checks.error)

    def test_new_incompatibility_invalidates_pending_even_with_network_issues(self):
        checks, _, path = self.pending()
        with patch('compatibility.file_version', return_value=None), \
             patch('update_sources.request', side_effect=Problem('上游超时')):
            blocked = self.scan(self.fx.package(FIRST, '2.0'), upstream=True)
        checks.receive('update-result', ('A', {'A':blocked}, ''))
        self.assertIs(checks.report(), blocked)
        self.assertTrue(blocked.issues)
        self.assertFalse(blocked.ready)
        self.assertIn('SMAPI', blocked.changes[0].reason)
        self.assertFalse(path.exists())

    def test_failed_recheck_keeps_usable_package_without_refetching(self):
        checks, prior, path = self.pending()
        self.s3.downloads.clear()
        with patch.object(self.m.cache, 'download', side_effect=Problem('暂时离线')):
            failed = self.scan()
        checks.receive('update-result', ('A', {'A':failed}, ''))
        self.assertIs(checks.report(), prior)
        apply_report(self.m, prior)
        self.assertEqual(self.m.current('A')['packages'][FIRST], '2.0')
        self.assertFalse(self.s3.downloads)
        self.assertFalse(path.exists())

    def test_confirmation_rechecks_archive_identity(self):
        _, prior, _ = self.pending()
        prior.ready[0].pin['sha256'] = self.fx.rows[FIRST]['sha256']
        with self.assertRaisesRegex(Problem, '相同'):
            apply_report(self.m, prior)
        self.assertNotIn(PREFIX+'versions.json', self.s3.objects)
        self.assertEqual(self.m.current('A')['packages'][FIRST], '1.0')


if __name__ == '__main__':
    unittest.main()
