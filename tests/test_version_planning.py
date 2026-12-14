"""Version planning across temporary profiles with an in-memory S3 repository."""
import json
import unittest

import repository
from tests import test_incremental as fixtures
from manager import Manager, PREFIX, Problem, token
from tests.test_incremental import FIRST, SECOND, FRAMEWORK, STANDALONE
from updates import Preferences, apply_report, check
from versions import INDEX, latest, load_history


EXTRA = '890005'
BASE = {FIRST:'1.0', FRAMEWORK:'1.0'}
CHAIN = {**BASE, FIRST:'2.0', SECOND:'2.0', STANDALONE:'1.0'}


class VersionPlanning(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.IncrementalInstall()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.m, self.s3 = self.fx.m, self.fx.s3

    def release(self, key, *dependencies):
        old = self.m.lib.items[key]
        requires = old['requiresModIds'] + [int(d) for d in dependencies]
        uid = 'Fixture.'+key
        manifest = dict(Name=uid, UniqueID=uid, Version='2.0', EntryDll='Test.dll',
                        Dependencies=[dict(UniqueID='Fixture.'+str(d)) for d in requires if d!=2400])
        archive = self.fx.archive(uid, {'Test/manifest.json':json.dumps(manifest), 'Test/Test.dll':uid+'2.0'})
        return dict(old, **archive, version='2.0', fileId=old['fileId']+10000, requiresModIds=requires,
                    components=[dict(uniqueId=uid, version='2.0')])

    def history(self, *rows):
        packages = {}
        for row in rows:
            key = token(row)
            pin = {field:row[field] for field in ('version','key','sha256','bytes','fileName')}
            pin.update(updateSource='S3', updateFileId=row['fileId'], updateRequires=row['requiresModIds'])
            packages[key] = dict(base=self.m.lib.items[key]['sha256'], versions=[pin])
        self.s3.objects[PREFIX+INDEX] = (json.dumps(dict(format=1, packages=packages)).encode(), {})

    def apply(self, name, *keys, chinese=False):
        self.m.apply(name, self.m.lib.plan(keys, chinese))
        return self.m.current(name)

    def restart(self):
        self.m = Manager(home=self.m.home, game=self.m.game, seed=None,
                         saves_root=self.m.saves.root, log=lambda _:None)
        self.m.cache.remote = self.s3

    def test_confirmed_update_changes_new_installs_without_upgrading_existing_profile(self):
        repository.commit_catalog(self.m, [self.fx.package(EXTRA)])
        self.apply('A', FIRST)
        self.m.create('Publisher')
        self.apply('Publisher', FIRST, SECOND, STANDALONE)
        rows = [self.release(FIRST, SECOND), self.release(SECOND, STANDALONE)]
        self.s3.objects[PREFIX+'index.json'] = (json.dumps(rows).encode(), {})
        report = check(self.m, ['Publisher'], Preferences(upstream=False))['Publisher']
        self.assertCountEqual([item.key for item in report.ready], [FIRST, SECOND])
        apply_report(self.m, report)
        self.restart()
        self.assertEqual(self.apply('A', FIRST, EXTRA)['packages'], {**BASE, EXTRA:'1.0'})
        self.m.create('B')
        saved = self.apply('B', FIRST)
        self.assertEqual(saved['roots'], [FIRST])
        self.assertEqual(saved['packages'], CHAIN)
        self.assertEqual(set(saved['overrides']), {FIRST, SECOND})
        self.assertEqual(self.m.current('A')['packages'][FIRST], '1.0')
        self.assertEqual(self.m.current('Publisher')['packages'], CHAIN)
        recheck = check(self.m, ['B'], Preferences(upstream=False))['B']
        self.assertFalse(recheck.issues)
        self.assertEqual(recheck.count, len(CHAIN))
        self.assertFalse(recheck.changes)

    def test_legacy_history_with_relabelled_catalog_archive_is_ignored(self):
        old = self.m.lib.items[FIRST]
        self.history(dict(old, version='9.9', fileId=1234567))
        history = load_history(self.m.cache, refresh=True)
        self.assertIsNone(latest(history, old))
        self.assertEqual(self.apply('A', FIRST)['packages'], BASE)

    def test_confirming_update_publishes_dependency_found_only_in_manifest(self):
        self.apply('A', FIRST, STANDALONE)
        row = self.release(FIRST, STANDALONE)
        row['requiresModIds'] = self.m.lib.items[FIRST]['requiresModIds']
        self.assertNotIn(int(STANDALONE), row['requiresModIds'])
        self.s3.objects[PREFIX+'index.json'] = (json.dumps([row]).encode(), {})
        report = check(self.m, ['A'], Preferences(upstream=False))['A']
        self.assertEqual([item.key for item in report.ready], [FIRST])
        apply_report(self.m, report)
        self.restart()
        history = load_history(self.m.cache, refresh=True)
        approved = latest(history, self.m.lib.items[FIRST])
        self.assertIn(int(STANDALONE), approved['updateRequires'])
        self.m.create('B')
        saved = self.apply('B', FIRST)
        self.assertEqual(saved['roots'], [FIRST])
        self.assertEqual(saved['packages'], {FRAMEWORK:'1.0', FIRST:'2.0', STANDALONE:'1.0'})

    def test_recursive_dependencies_survive_restart_edit_and_clone(self):
        repository.commit_catalog(self.m, [self.fx.package(EXTRA)])
        self.history(self.release(FIRST, SECOND), self.release(SECOND, STANDALONE))
        self.assertEqual(self.apply('A', FIRST)['packages'], CHAIN)
        self.restart()
        self.assertEqual(self.m.check_profile('A')['packages'], CHAIN)
        self.s3.downloads.clear()
        self.m.create('Copy', 'A')
        self.assertEqual(self.m.current('Copy')['hashes'], self.m.current('A')['hashes'])
        self.assertEqual(self.s3.downloads, [])
        edited = self.apply('A', FIRST, EXTRA)
        self.assertEqual(edited['packages'], {**CHAIN, EXTRA:'1.0'})
        self.assertEqual(edited['roots'], [FIRST, EXTRA])
        self.assertEqual(self.apply('A', EXTRA)['packages'], {EXTRA:'1.0'})
        self.assertEqual(self.m.current('Copy')['packages'], CHAIN)

    def test_explicit_version_and_rollback_recompute_dependencies(self):
        self.history(self.release(FIRST, SECOND), self.release(SECOND, STANDALONE))
        self.m.install_version('A', FIRST, '2.0')
        installed = self.m.current('A')
        self.assertEqual(installed['packages'], CHAIN)
        self.m.install_version('A', FIRST, '1.0')
        original = self.m.current('A')
        self.assertEqual(original['packages'], BASE)
        self.assertFalse(original.get('overrides'))
        self.restart()
        self.m.rollback('A')
        self.assertEqual(self.m.current('A')['hashes'], installed['hashes'])
        self.m.rollback('A')
        self.assertEqual(self.m.current('A')['hashes'], original['hashes'])
        self.assertEqual(self.apply('A', FIRST)['packages'], BASE)

    def test_resetting_an_indirect_dependency_does_not_turn_it_into_a_root(self):
        repository.commit_catalog(self.m, [self.fx.package(EXTRA)])
        self.history(self.release(FIRST, SECOND), self.release(SECOND, STANDALONE))
        self.assertEqual(self.apply('A', FIRST)['packages'], CHAIN)
        self.m.install_version('A', SECOND, '1.0')
        reset = self.m.current('A')
        self.assertEqual(reset['roots'], [FIRST])
        self.assertEqual(reset['packages'], {FRAMEWORK:'1.0', FIRST:'2.0', SECOND:'1.0'})
        self.restart()
        self.assertEqual(self.apply('A', FIRST, EXTRA)['packages'], {**reset['packages'], EXTRA:'1.0'})

    def test_unknown_required_mod_is_rejected_before_fetching(self):
        self.history(self.release(FIRST, '889999'))
        before = self.m.state('A')
        with self.assertRaisesRegex(Problem, '889999'):
            self.apply('A', FIRST)
        self.assertEqual(self.m.state('A'), before)
        self.assertEqual(self.s3.downloads, [])

    def test_cyclic_update_dependencies_are_rejected_even_if_both_are_roots(self):
        self.history(self.release(FIRST, SECOND), self.release(SECOND, FIRST))
        before = self.m.state('A')
        with self.assertRaisesRegex(Problem, '循环'):
            self.apply('A', FIRST, SECOND)
        self.assertEqual(self.m.state('A'), before)
        self.assertEqual(self.s3.downloads, [])

    def test_east_scarp_locked_translation_selects_catalog_version_only_for_chinese(self):
        # Use the shipped East Scarp metadata for planning only. Never fetch these archives.
        base = self.m.lib.items['5787']
        newer = dict(base, **self.fx.archive('EastScarp', {'test.txt':'planning only'}),
                     version='99.0', fileId=1199555)
        self.history(newer)
        chinese = self.m.install_plan(self.m.lib.plan(['es'], True), refresh=True)
        self.assertTrue(any(z.get('targetSha256')==base['sha256'] for z in chinese.patches))
        english = self.m.install_plan(self.m.lib.plan(['es'], False), refresh=True)
        for plan, expected in ((chinese, base), (english, newer)):
            chosen = next(e for e in plan.packages if token(e)=='5787')
            self.assertEqual(chosen['sha256'], expected['sha256'])
        self.assertEqual(self.s3.downloads, [])

    def test_enabling_locked_translation_on_installed_upgrade_never_silently_downgrades(self):
        patch_id = self.fx.add_translation()
        self.fx.rows['zh']['targetSha256'] = self.fx.rows[FIRST]['sha256']
        self.history(self.release(FIRST))
        self.assertEqual(self.apply('A', FIRST)['packages'][FIRST], '2.0')
        before = self.m.state('A')
        with self.assertRaises(Problem):
            self.apply('A', FIRST, chinese=True)
        self.assertEqual(self.m.state('A'), before)
        self.m.create('B')
        saved = self.apply('B', FIRST, chinese=True)
        self.assertEqual(saved['packages'][FIRST], '1.0')
        self.assertEqual(saved['translations'], [patch_id])
        self.assertEqual(self.m.current('A')['packages'][FIRST], '2.0')

    def test_locked_translation_on_an_indirect_dependency_keeps_parent_upgrade(self):
        patch_id = self.fx.add_translation(SECOND)
        self.fx.rows['zh']['targetSha256'] = self.fx.rows[SECOND]['sha256']
        self.history(self.release(FIRST, SECOND), self.release(SECOND, STANDALONE))
        saved = self.apply('A', FIRST, chinese=True)
        self.assertEqual(saved['roots'], [FIRST])
        self.assertEqual(saved['packages'], {FRAMEWORK:'1.0', FIRST:'2.0', SECOND:'1.0'})
        self.assertEqual(saved['translations'], [patch_id])
        self.assertTrue(saved['warnings'])

    def test_corrupt_remote_history_cannot_fall_back_to_cached_defaults(self):
        self.m.create('B')
        self.history(self.release(FIRST))
        cached = load_history(self.m.cache, refresh=True)
        for name, data in [('A', b'{'), ('B', b'{"format":1,"packages":{"890002":null}}')]:
            with self.subTest(payload=data):
                before = self.m.state(name)
                self.s3.downloads.clear()
                self.s3.objects[PREFIX+INDEX] = (data, {})
                with self.assertRaises(Problem):
                    self.apply(name, FIRST)
                self.assertEqual(self.m.state(name), before)
                self.assertEqual(self.s3.downloads, [])
                self.assertEqual(load_history(self.m.cache), cached)
                self.assertEqual(self.s3.objects[PREFIX+INDEX][0], data)

    def test_corrupt_remote_history_without_a_mirror_does_not_install_catalog_version(self):
        self.s3.objects[PREFIX+INDEX] = (b'{"format":1,"packages":[]}', {})
        before = self.m.state('A')
        with self.assertRaises(Problem):
            self.apply('A', FIRST)
        self.assertEqual(self.m.state('A'), before)
        self.assertFalse(self.s3.downloads)


if __name__ == '__main__':
    unittest.main()
