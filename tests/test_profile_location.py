"""Profile location changes with temporary game, save and manager directories."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from manager import Cache, Manager, Problem, io_path


def contents(root):
    return {p.relative_to(root):p.read_bytes() for p in root.rglob('*') if p.is_file()}


class ProfileLocationTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=Path(temp.name).resolve()
        network=patch.object(Cache,'connect',side_effect=AssertionError('unexpected S3 access'))
        network.start()
        self.addCleanup(network.stop)
        self.m=self.reopen()
        self.old=self.m.home/'profiles'
        self.dest=self.base/'我的 Profiles'
        self.m.create('甲',offline=True)

    def reopen(self):
        return Manager(home=self.base/'local',game=self.base/'game',seed=None,
                       saves_root=self.base/'Saves',log=lambda _:None)

    def test_migration_keeps_selection_history_and_new_profiles_separate(self):
        m=self.m
        m.create('乙',offline=True)
        m.use('乙')
        old_rev=m.state('乙')['current']
        m.apply('乙',m.lib.plan([],chinese=False),offline=True)
        previous=contents(self.old)
        m.set_profile_folder(self.dest)
        self.assertEqual(m.folder,self.dest)
        self.assertEqual(contents(self.dest),previous)
        self.assertEqual(m.default(),'乙')
        fresh=self.reopen()
        self.assertEqual(fresh.folder,self.dest)
        self.assertEqual(fresh.default(),'乙')
        self.assertCountEqual(fresh.names(),['甲','乙'])
        self.assertFalse(fresh.current('乙')['chinese'])
        fresh.rollback('乙')
        self.assertEqual(fresh.state('乙')['current'],old_rev)
        self.assertTrue(fresh.current('乙')['chinese'])
        fresh.create('丙',offline=True)
        self.assertTrue((self.dest/'丙'/'state.json').is_file())
        self.assertEqual(fresh.default(),'乙')
        self.assertEqual(contents(self.old),previous)

    def test_empty_destination_and_identical_return(self):
        self.dest.mkdir()
        self.m.set_profile_folder(self.dest)
        self.assertEqual(self.reopen().folder,self.dest)
        self.m.set_profile_folder(self.old)
        self.assertEqual(self.reopen().folder,self.old)
        self.assertEqual(contents(self.dest),contents(self.old))

    def test_same_names_and_sizes_but_changed_bytes_block_return(self):
        cfg=self.m.release('甲')/'Mods'/'config.json'
        cfg.write_bytes(b'{"speed":1}')
        self.m.set_profile_folder(self.dest)
        new_cfg=self.m.release('甲')/'Mods'/'config.json'
        new_cfg.write_bytes(b'{"speed":2}')
        with self.assertRaises(Problem):self.m.set_profile_folder(self.old)
        self.assertEqual(self.m.folder,self.dest)
        self.assertEqual(self.reopen().folder,self.dest)
        self.assertEqual(cfg.read_bytes(),b'{"speed":1}')
        self.assertEqual(new_cfg.read_bytes(),b'{"speed":2}')

    def test_rejects_nonempty_target_without_overwriting(self):
        self.dest.mkdir()
        (self.dest/'keep.txt').write_bytes(b'other files')
        before=contents(self.dest)
        with self.assertRaises(Problem):self.m.set_profile_folder(self.dest)
        self.assertEqual(contents(self.dest),before)
        self.assertEqual(self.reopen().folder,self.old)

    def test_rejects_overlap_and_reserved_paths(self):
        m=self.m
        before=contents(self.old)
        for dest in (self.old/'nested',self.old.parent,m.saves.root,m.saves.root/'nested',
                     m.saves.backups,m.saves.links,m.cache.folder):
            with self.subTest(path=dest):
                with self.assertRaises(Problem):m.set_profile_folder(dest)
                self.assertEqual(m.folder,self.old)
        self.assertEqual(contents(self.old),before)
        self.assertEqual(self.reopen().folder,self.old)

    def test_rejects_nested_source_link(self):
        link=self.m.release('甲')/'Mods'/'shortcut'
        other=self.base/'other'
        other.mkdir()
        (other/'private').write_bytes(b'unrelated')
        try:
            link.symlink_to(other,target_is_directory=True)
        except (OSError,NotImplementedError):
            # Unprivileged Windows accounts may not be able to create symlinks.
            link.mkdir()
            original=Path.is_symlink
            fake=patch.object(Path,'is_symlink',lambda p:p in (link,io_path(link)) or original(p))
            fake.start()
            self.addCleanup(fake.stop)
        with self.assertRaises(Problem):self.m.set_profile_folder(self.dest)
        self.assertEqual(self.reopen().folder,self.old)
        self.assertFalse(contents(self.dest))

    def test_running_game_prevents_migration(self):
        with patch.object(self.m.saves,'check_idle',side_effect=Problem('busy')) as check:
            with self.assertRaises(Problem):self.m.set_profile_folder(self.dest)
            check.assert_called()
        self.assertEqual(self.reopen().folder,self.old)
        self.assertFalse(contents(self.dest))

    def test_already_open_window_cannot_write_to_old_profiles(self):
        stale=self.reopen()
        self.m.set_profile_folder(self.dest)
        with self.assertRaises(Problem):stale.create('旧窗口',offline=True)
        self.assertFalse((self.old/'旧窗口').exists())
        self.assertEqual(self.m.names(),['甲'])

    def test_corrupt_copy_leaves_source_and_empty_destination(self):
        before=contents(self.old)
        self.dest.mkdir()
        def bad_copy(src,dst):
            data=src.read_bytes()
            dst.write_bytes(b'?'*len(data))
        with patch('profile_location.shutil.copy2',side_effect=bad_copy):
            with self.assertRaises(Problem):self.m.set_profile_folder(self.dest)
        self.assertEqual(self.reopen().folder,self.old)
        self.assertEqual(contents(self.old),before)
        self.assertFalse(list(self.dest.iterdir()))

    def test_failed_second_profile_publish_can_retry_in_same_folder(self):
        self.m.create('乙',offline=True)
        before=contents(self.old)
        original=Path.rename
        published=[]
        def locked_second(p,target):
            if target.parent==self.dest:
                if published:raise PermissionError('busy')
                published.append(target.name)
            return original(p,target)
        with patch.object(Path,'rename',locked_second):
            with self.assertRaises(PermissionError):self.m.set_profile_folder(self.dest)
        self.assertEqual(len(published),1)
        self.assertFalse(list(self.dest.iterdir()))
        self.assertEqual(contents(self.old),before)
        self.assertEqual(self.reopen().folder,self.old)
        self.m.set_profile_folder(self.dest)
        self.assertEqual(self.reopen().folder,self.dest)
        self.assertEqual(contents(self.dest),before)

    def test_partial_publication_never_removes_external_writes(self):
        self.m.create('乙',offline=True)
        original=Path.rename
        published=[]
        def interrupt(p,target):
            if target.parent==self.dest:
                if published:
                    (published[0]/'notes.txt').write_text('new content')
                    raise PermissionError('busy')
                published.append(target)
            return original(p,target)
        with patch.object(Path,'rename',interrupt):
            with self.assertRaisesRegex(Problem,'已保留'):self.m.set_profile_folder(self.dest)
        self.assertEqual((published[0]/'notes.txt').read_text(),'new content')
        self.assertEqual(self.reopen().folder,self.old)

    def test_failed_setting_write_keeps_current_folder(self):
        before=contents(self.old)
        with patch('profile_location.write',side_effect=PermissionError('read only')):
            with self.assertRaises((Problem,OSError)):self.m.set_profile_folder(self.dest)
        self.assertEqual(self.m.folder,self.old)
        self.assertEqual(self.reopen().folder,self.old)
        self.assertEqual(contents(self.old),before)
        self.assertEqual(self.m.names(),['甲'])

    def test_missing_custom_folder_never_falls_back_or_recreates(self):
        self.m.set_profile_folder(self.dest)
        self.dest.rename(self.base/'offline')
        with self.assertRaises(Problem):self.m.names()
        self.old.rename(self.base/'original')
        fresh=self.reopen()
        with self.assertRaises(Problem):fresh.names()
        self.assertFalse(self.dest.exists())
        self.assertFalse(self.old.exists())

    def test_launch_routes_mods_and_save_binding_to_different_roots(self):
        m=self.m
        slot='测试_123'
        save=m.saves.root/slot
        save.mkdir(parents=True)
        (save/slot).write_bytes(b'<SaveGame/>')
        (save/'SaveGameInfo').write_bytes(b'<Farmer/>')
        m.saves.assign(slot,'甲')
        m.set_profile_folder(self.dest)
        fresh=self.reopen()
        self.assertEqual(fresh.saves.get(slot).profile,'甲')
        self.assertEqual(fresh.saves.links,m.home/'save-links')
        self.assertEqual(fresh.cache.folder,m.home/'cache')
        fresh.game.mkdir(exist_ok=True)
        (fresh.game/'StardewModdingAPI.exe').touch()
        with patch('manager.subprocess.Popen') as start:
            fresh.launch('甲')
            start.assert_called_once()
        args=start.call_args.args[0]
        self.assertEqual(args[1:],['--mods-path',str(fresh.release('甲')/'Mods')])
        self.assertTrue(fresh.release('甲').is_relative_to(self.dest))
        env=start.call_args.kwargs['env']
        self.assertEqual(env['FARMMODS_HOME'],str(m.home))
        self.assertEqual(env['FARMMODS_PROFILES'],str(self.dest))


if __name__=='__main__':unittest.main()
