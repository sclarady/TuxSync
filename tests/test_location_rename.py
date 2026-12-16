# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""Renaming or moving something inside an additional backup location renames the copy on Drive instead of
uploading a second one. Backups still never delete anything."""
import os, random, sqlite3, tempfile, threading, unittest
from contextlib import closing
from pathlib import Path
from cleardrive.config import Config, Paths
from cleardrive.locations import add_location, backup
from fake_drive import FakeDrive


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name)
        self.src = d / 'external'; self.src.mkdir()
        self.cfg = Config(root=str(d / 'main'))
        self.paths = Paths(d / 'cfg', d / 'data', d / 'state')
        self.entry = add_location(self.cfg, self.src)
        self.cfg.save(self.paths)
        self.drive = FakeDrive(); self.stop = threading.Event()

    def run_backup(self):
        return backup(self.entry, self.drive, self.stop, self.paths)

    def write(self, rel, data):
        p = self.src / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(data); return p

    def files(self):
        """Files on Drive below the backup folder: {relative path: content}."""
        return {k[len('external/'):]: v for k, v in self.drive.tree().items()
                if k.startswith('external/') and v is not None}

    def folders(self):
        return {k[len('external/'):-1] for k, v in self.drive.tree().items() if k.startswith('external/') and k != 'external/' and v is None}

    def scramble_inodes(self):
        """Make the saved identities useless, as on a drive whose inode numbers change between runs."""
        with closing(sqlite3.connect(self.paths.state_dir / 'backup-hashes.db')) as db:
            db.execute('update u set ino=ino+7777777'); db.commit()


class FileRename(Base):
    def test_renamed_file_is_renamed_on_drive(self):
        self.write('a.txt', 'hello'); self.run_backup()
        ident = self.drive.find('external/a.txt')['id']; uploads = self.drive.calls['upload_new']
        os.rename(self.src / 'a.txt', self.src / 'b.txt')
        self.assertIn('moved=1', self.run_backup())
        self.assertEqual(self.files(), {'b.txt': b'hello'})
        self.assertEqual(self.drive.find('external/b.txt')['id'], ident)
        self.assertEqual(self.drive.calls['upload_new'], uploads)
        self.assertEqual(self.drive.calls['trash'], 0)

    def test_file_moved_into_a_folder(self):
        self.write('a.txt', 'hello'); self.write('keep.txt', 'k'); self.run_backup()
        ident = self.drive.find('external/a.txt')['id']
        (self.src / 'sub').mkdir(); os.rename(self.src / 'a.txt', self.src / 'sub' / 'a.txt')
        self.run_backup()
        self.assertEqual(self.files(), {'sub/a.txt': b'hello', 'keep.txt': b'k'})
        self.assertEqual(self.drive.find('external/sub/a.txt')['id'], ident)

    def test_rename_found_by_content_when_inodes_change(self):
        self.write('a.txt', 'hello'); self.run_backup(); self.scramble_inodes()
        ident = self.drive.find('external/a.txt')['id']
        os.rename(self.src / 'a.txt', self.src / 'b.txt'); self.run_backup()
        self.assertEqual(self.files(), {'b.txt': b'hello'})
        self.assertEqual(self.drive.find('external/b.txt')['id'], ident)

    def test_renamed_and_edited_is_a_new_file_and_the_old_one_stays(self):
        p = self.write('a.txt', 'hello'); self.run_backup()
        p.write_text('hello again'); os.rename(p, self.src / 'b.txt'); self.run_backup()
        self.assertEqual(self.files(), {'a.txt': b'hello', 'b.txt': b'hello again'})
        self.assertEqual(self.drive.calls['trash'], 0)

    def test_identical_files_are_never_paired_by_guess(self):
        a = self.write('a.txt', 'same'); b = self.write('b.txt', 'same')
        os.utime(a, ns=(10**18, 10**18)); os.utime(b, ns=(10**18, 10**18)); self.run_backup(); self.scramble_inodes()
        moves = self.drive.calls['move']
        os.rename(a, self.src / 'c.txt'); os.rename(b, self.src / 'd.txt'); self.run_backup()
        self.assertEqual(self.drive.calls['move'], moves)
        self.assertEqual(set(self.files()), {'a.txt', 'b.txt', 'c.txt', 'd.txt'})

    def test_a_move_never_lands_on_a_name_that_is_taken(self):
        self.write('a.txt', 'mine'); self.run_backup()
        self.drive.put('external/b.txt', b'someone elses')
        os.rename(self.src / 'a.txt', self.src / 'b.txt'); self.run_backup()
        files = self.files()
        self.assertEqual(files['a.txt'], b'mine'); self.assertEqual(files['b.txt'], b'someone elses')
        self.assertIn(b'mine', [v for k, v in files.items() if k.startswith('b.txt.version-')])

    def test_a_copy_renamed_in_the_drive_website_is_left_alone(self):
        self.write('a.txt', 'hello'); self.run_backup()
        self.drive.rename('external/a.txt', 'external/a-web.txt')
        os.rename(self.src / 'a.txt', self.src / 'b.txt'); self.run_backup()
        self.assertEqual(self.files(), {'a-web.txt': b'hello', 'b.txt': b'hello'})

    def test_failed_move_waits_instead_of_uploading_a_second_copy(self):
        self.write('a.txt', 'hello'); self.run_backup()
        os.rename(self.src / 'a.txt', self.src / 'b.txt')
        real = self.drive.move
        def broken(*a, **k): raise OSError('network down')
        self.drive.move = broken
        self.assertTrue(self.run_backup().startswith('Partial backup'))
        self.assertEqual(self.files(), {'a.txt': b'hello'})
        self.drive.move = real
        self.assertTrue(self.run_backup().startswith('Backup complete'))
        self.assertEqual(self.files(), {'b.txt': b'hello'})

    def test_switch_off(self):
        self.write('a.txt', 'hello'); self.run_backup(); self.entry['follow_renames'] = False
        os.rename(self.src / 'a.txt', self.src / 'b.txt'); self.run_backup()
        self.assertEqual(set(self.files()), {'a.txt', 'b.txt'})

    def test_items_backed_up_before_the_records_existed_are_picked_up(self):
        self.write('a.txt', 'hello'); self.run_backup()
        with closing(sqlite3.connect(self.paths.state_dir / 'backup-hashes.db')) as db:
            db.execute('delete from u'); db.commit()
        self.run_backup()                       # unchanged files are noticed and remembered again
        os.rename(self.src / 'a.txt', self.src / 'b.txt'); self.run_backup()
        self.assertEqual(self.files(), {'b.txt': b'hello'})


class NameClash(Base):
    def test_a_taken_folder_name_does_not_stop_the_backup_or_rename_tracking(self):
        self.drive.mkdirs('external')                       # something else in My Drive already has the wanted name
        self.write('a.txt', 'hello')
        result = self.run_backup()
        self.assertTrue(result.startswith('Backup complete'))
        self.assertIn('already used', result); self.assertIn(self.entry['name'], result)
        dest = self.drive.find(self.entry['name'])
        self.assertEqual(self.drive.read(self.entry['name'] + '/a.txt'), b'hello')
        os.rename(self.src / 'a.txt', self.src / 'b.txt'); self.assertIn('moved=1', self.run_backup())
        self.assertEqual(self.drive.read(self.entry['name'] + '/b.txt'), b'hello')
        self.assertIsNone(self.drive.find(self.entry['name'] + '/a.txt'))
        self.assertEqual(self.drive.find(self.entry['name'])['id'], dest['id'])
        self.assertEqual(self.drive.calls['trash'], 0)

    def test_the_name_is_taken_over_once_it_is_free(self):
        other = self.drive.mkdirs('external'); self.write('a.txt', 'hello'); self.run_backup()
        self.drive.items[other]['trashed'] = True; self.drive._bump(other)
        result = self.run_backup()
        self.assertNotIn('already used', result)
        self.assertEqual(self.drive.read('external/a.txt'), b'hello')


class FolderRename(Base):
    def tree(self):
        self.write('photos/x.jpg', 'xx'); self.write('photos/deep/y.jpg', 'yy'); self.write('other.txt', 'o')

    def test_renamed_folder_keeps_everything_in_it(self):
        self.tree(); self.run_backup()
        fid = self.drive.find('external/photos')['id']; uploads = self.drive.calls['upload_new']
        os.rename(self.src / 'photos', self.src / 'pics'); self.run_backup()
        self.assertEqual(self.files(), {'pics/x.jpg': b'xx', 'pics/deep/y.jpg': b'yy', 'other.txt': b'o'})
        self.assertEqual(self.drive.find('external/pics')['id'], fid)
        self.assertEqual(self.drive.calls['upload_new'], uploads)
        self.assertNotIn('photos', self.folders())

    def test_renamed_folder_found_by_content_when_inodes_change(self):
        self.tree(); self.run_backup(); self.scramble_inodes()
        fid = self.drive.find('external/photos')['id']
        os.rename(self.src / 'photos', self.src / 'pics'); self.run_backup()
        self.assertEqual(self.drive.find('external/pics')['id'], fid)
        self.assertEqual(self.drive.calls['upload_new'], 3)

    def test_moved_folder(self):
        self.tree(); (self.src / 'archive').mkdir(); self.run_backup()
        fid = self.drive.find('external/photos')['id']
        os.rename(self.src / 'photos', self.src / 'archive' / 'photos'); self.run_backup()
        self.assertEqual(self.drive.find('external/archive/photos')['id'], fid)
        self.assertEqual(self.files()['archive/photos/deep/y.jpg'], b'yy')

    def test_one_file_leaving_a_folder_does_not_rename_the_folder(self):
        self.write('old/a.txt', 'aa'); self.write('old/b.txt', 'bb'); self.run_backup()
        aid = self.drive.find('external/old/a.txt')['id']
        os.rename(self.src / 'old' / 'a.txt', self.write('y/tmp', 't').parent / 'a.txt'); (self.src / 'y' / 'tmp').unlink()
        (self.src / 'old' / 'b.txt').unlink(); (self.src / 'old').rmdir(); self.run_backup()
        self.assertEqual(self.files(), {'old/b.txt': b'bb', 'y/a.txt': b'aa'})
        self.assertEqual(self.drive.find('external/y/a.txt')['id'], aid)
        self.assertEqual(self.drive.calls['trash'], 0)


class EmptyFolders(Base):
    def test_renamed_empty_folder(self):
        (self.src / 'empty').mkdir(); self.write('other.txt', 'o'); self.run_backup()
        fid = self.drive.find('external/empty')['id']
        os.rename(self.src / 'empty', self.src / 'void'); self.assertIn('moved=1', self.run_backup())
        self.assertEqual(self.folders(), {'void'}); self.assertEqual(self.drive.find('external/void')['id'], fid)

    def test_renamed_folder_that_only_holds_empty_folders(self):
        (self.src / 'a' / 'b' / 'c').mkdir(parents=True); (self.src / 'a' / 'd').mkdir(); self.run_backup()
        ids = {x: self.drive.find('external/' + x)['id'] for x in ('a', 'a/b', 'a/b/c', 'a/d')}
        os.rename(self.src / 'a', self.src / 'z'); self.run_backup()
        self.assertEqual(self.folders(), {'z', 'z/b', 'z/b/c', 'z/d'})
        self.assertEqual({x: self.drive.find('external/' + y)['id'] for x, y in
                          (('a', 'z'), ('a/b', 'z/b'), ('a/b/c', 'z/b/c'), ('a/d', 'z/d'))}, ids)

    def test_a_new_empty_folder_is_not_mistaken_for_a_rename(self):
        (self.src / 'one').mkdir(); self.run_backup()
        (self.src / 'one').rmdir(); (self.src / 'two').mkdir(); (self.src / 'three').mkdir()
        self.run_backup()
        self.assertEqual(self.folders(), {'one', 'two', 'three'})    # nothing deleted, nothing renamed on a guess

    def test_the_folder_name_is_not_followed_once_the_folder_is_not_empty(self):
        (self.src / 'e').mkdir(); self.run_backup()
        os.rename(self.src / 'e', self.src / 'f'); self.write('f/new.txt', 'n'); self.run_backup()
        self.assertEqual(self.files(), {'f/new.txt': b'n'})
        self.assertEqual(self.drive.calls['trash'], 0)


class Fuzz(Base):
    def test_random_renames_keep_drive_equal_to_the_computer(self):
        for seed in range(int(os.environ.get("FUZZ_START", "0")), int(os.environ.get("FUZZ_START", "0")) + int(os.environ.get("FUZZ_SEEDS", "25"))):
            with self.subTest(seed=seed):
                self.tearDown() if False else None
                rng = random.Random(seed)
                tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
                d = Path(tmp.name); src = d / 'external'; src.mkdir()
                cfg = Config(root=str(d / 'main')); paths = Paths(d / 'cfg', d / 'data', d / 'state')
                entry = add_location(cfg, src); cfg.save(paths); drive = FakeDrive(); stop = threading.Event()
                n = [0]
                def new_file(rel):
                    n[0] += 1; p = src / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(f'unique-{seed}-{n[0]}')
                for i in range(6): new_file(f'd{i % 3}/f{i}.txt')
                backup(entry, drive, stop, paths)
                for rnd in range(6):
                    dirs = [x for x in src.rglob('*') if x.is_dir()]; files = [x for x in src.rglob('*') if x.is_file()]
                    for _ in range(rng.randint(1, 3)):
                        op = rng.choice(['rename-file', 'move-file', 'rename-dir', 'move-dir', 'new'])
                        dirs = [x for x in src.rglob('*') if x.is_dir()]; files = [x for x in src.rglob('*') if x.is_file()]
                        try:
                            if op == 'rename-file' and files:
                                f = rng.choice(files); os.rename(f, f.with_name(f'r{rng.randint(0, 10**6)}.txt'))
                            elif op == 'move-file' and files:
                                f = rng.choice(files); t = src / f'm{rng.randint(0, 10**6)}'; t.mkdir(); os.rename(f, t / f.name)
                            elif op == 'rename-dir' and dirs:
                                x = rng.choice(dirs); os.rename(x, x.with_name(f'n{rng.randint(0, 10**6)}'))
                            elif op == 'move-dir' and len(dirs) > 1:
                                x, y = rng.sample(dirs, 2)
                                if y not in x.parents and y != x and not (y / x.name).exists(): os.rename(x, y / x.name)
                            elif op == 'new':
                                new_file(f'd{rng.randint(0, 3)}/new{rng.randint(0, 10**6)}.txt')
                        except OSError:
                            pass
                    backup(entry, drive, stop, paths)
                    local = {p.relative_to(src).as_posix(): p.read_bytes() for p in src.rglob('*') if p.is_file()}
                    remote = {k[len('external/'):]: v for k, v in drive.tree().items()
                              if k.startswith('external/') and v is not None}
                    self.assertEqual(remote, local, f'seed {seed} round {rnd}')
                self.assertEqual(drive.calls['trash'], 0)


if __name__ == '__main__':
    unittest.main()
