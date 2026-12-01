import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid

from scripts.publish_receiver import receive
from web.model import Library


REPOSITORY = Path(__file__).resolve().parents[1]
BV = 'BV144nc6KEA4'
VIDEO = f'up-1/{BV}'


@unittest.skipUnless(shutil.which('git') and shutil.which('rsync'), 'requires git and rsync')
class PublishTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.source = root / 'machine one'
        self.target = root / 'server data'
        self.source.mkdir()
        self.target.mkdir()
        self.part = self.source / VIDEO / 'P01'
        self.part.mkdir(parents=True)
        (self.part / '中文 讲义.pdf').write_bytes(b'%PDF example')

    def publish(self, *options, source=None, expected=0):
        result = subprocess.run([sys.executable, str(REPOSITORY / 'scripts/publish.py'),
                                 '--source', str(source or self.source), '--destination', str(self.target),
                                 *options], text=True, capture_output=True)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result

    def test_minimal_files_trim_metadata_and_preserve_source(self):
        video = self.part.parent
        metadata = {'data': {'title': '课程', 'owner': {'name': '作者', 'mid': 1},
                             'pages': [{'page': 1, 'part': '第一讲', 'cid': 123}],
                             'cookie': 'must not publish', 'formats': ['large']}}
        (video / 'metadata.json').write_text(json.dumps(metadata))
        (video / 'cover.jpg').write_bytes(b'cover')
        (self.part / 'transcript.jsonl').write_text('{"text":"字幕"}')
        for name in ['source.mp4', 'archive.zip', 'preview.jpg', 'notes.tex', 'notes.md', 'playurl.json']:
            (self.part / name).write_text('excluded')
        (self.part / 'frames').mkdir()
        (self.part / 'frames/private.pdf').write_bytes(b'excluded')
        (self.part / 'linked.pdf').symlink_to(self.part / '中文 讲义.pdf')
        (video / 'P02').symlink_to(self.part)
        self.publish()
        actual = {p.relative_to(self.target).as_posix() for p in self.target.rglob('*')
                  if p.is_file() and not p.relative_to(self.target).parts[0].startswith('.')}
        self.assertEqual(actual, {f'{VIDEO}/P01/中文 讲义.pdf', f'{VIDEO}/metadata.json',
                                  f'{VIDEO}/cover.jpg', f'{VIDEO}/P01/transcript.jsonl'})
        self.assertEqual(json.loads((self.target / VIDEO / 'metadata.json').read_text()),
                         {'title': '课程', 'owner': {'name': '作者'}, 'pages': [{'page': 1, 'part': '第一讲'}]})
        self.assertEqual(json.loads((video / 'metadata.json').read_text()), metadata)
        self.assertEqual((self.target / VIDEO / 'P01').stat().st_mode & 0o777, 0o755)
        self.assertEqual((self.target / VIDEO / 'P01/中文 讲义.pdf').stat().st_mode & 0o777, 0o644)

    def test_dry_run_never_writes_destination(self):
        self.publish('--dry-run')
        self.assertEqual(list(self.target.iterdir()), [])

    def test_gitignore_negation_and_extra_notes(self):
        (self.part / 'private.pdf').write_text('excluded')
        (self.part / 'notes.md').write_text('include')
        (self.source / '.shizhiignore').write_text('*.pdf\n!**/中文 讲义.pdf\n!*.md\n')
        self.publish()
        self.assertTrue((self.target / VIDEO / 'P01/notes.md').is_file())
        self.assertTrue((self.target / VIDEO / 'P01/中文 讲义.pdf').is_file())
        self.assertFalse((self.target / VIDEO / 'P01/private.pdf').exists())

    def test_two_machines_conflicts_overwrite_and_no_deletion(self):
        self.publish()
        second = self.source.parent / 'machine two'
        other = second / VIDEO / 'P01'
        other.mkdir(parents=True)
        (other / 'second.pdf').write_bytes(b'new')
        self.publish(source=second)
        self.assertTrue((self.target / VIDEO / 'P01/中文 讲义.pdf').is_file())
        self.assertTrue((self.target / VIDEO / 'P01/second.pdf').is_file())
        (other / '中文 讲义.pdf').write_bytes(b'conflicting revision')
        (other / 'third.pdf').write_bytes(b'new third')
        self.publish(source=second, expected=2)
        self.assertFalse((self.target / VIDEO / 'P01/third.pdf').exists())
        self.assertEqual((self.target / VIDEO / 'P01/中文 讲义.pdf').read_bytes(), b'%PDF example')
        self.publish('--overwrite', source=second)
        self.assertEqual((self.target / VIDEO / 'P01/中文 讲义.pdf').read_bytes(), b'conflicting revision')
        self.assertIn('无需上传', self.publish('--overwrite', source=second).stdout)

    def test_existing_full_metadata_semantically_matches_trimmed_upload(self):
        metadata = {'title': '课程', 'owner': {'name': '作者', 'mid': 1}, 'irrelevant': 'large'}
        (self.part.parent / 'metadata.json').write_text(json.dumps(metadata))
        video = self.target / VIDEO
        video.mkdir(parents=True)
        (video / 'metadata.json').write_text(json.dumps(metadata, indent=2))
        self.publish()
        self.assertIn('irrelevant', json.loads((video / 'metadata.json').read_text()))

    def test_only_limits_collections_and_missing_only_fails(self):
        other = self.source / 'kb-other'
        other.mkdir()
        (other / 'other.pdf').write_bytes(b'other')
        self.publish('--only', BV)
        self.assertFalse((self.target / 'kb-other').exists())
        self.publish('--only', 'kb-missing', expected=1)

    def test_numbered_video_episodes_preserve_paths_and_public_bv_links(self):
        season = 'up-1/season-7988121'
        collection = self.source / season
        collection.mkdir()
        (collection / 'season.json').write_text(json.dumps({'title': '课程合集', 'private': True}))
        episodes = ('BV1HuZcBEEyy', 'BV1z6Mu6LE7i')
        for number, bvid in enumerate(episodes, 1):
            folder = collection / f'{number:02d}_{bvid}'
            folder.mkdir()
            (folder / '分集讲义.pdf').write_bytes(f'%PDF episode {number}'.encode())
            (folder / 'cover.jpg').write_bytes(b'cover')
            (folder / 'metadata.json').write_text(json.dumps({'title': f'第 {number} 集'}))
            (folder / 'source.ai-zh.srt').write_text('excluded by default')
            (folder / '草稿.pdf').write_bytes(b'excluded')
        (collection / '03_BV1rRYM65ENj').symlink_to(folder, target_is_directory=True)
        (self.source / '.shizhiignore').write_text(f'{season}/*_BV*/草稿.pdf\n')

        preview = self.publish('--only', season, '--dry-run')
        self.assertIn(f'{season}/02_{episodes[1]}/分集讲义.pdf', preview.stdout)
        self.assertEqual(list(self.target.iterdir()), [])
        self.publish('--only', season)
        self.assertFalse((self.target / VIDEO).exists())
        self.assertEqual(json.loads((self.target / season / 'season.json').read_text()), {'title': '课程合集'})
        lib = Library(self.target)
        for number, bvid in enumerate(episodes, 1):
            published = self.target / season / f'{number:02d}_{bvid}'
            self.assertEqual({p.name for p in published.iterdir()}, {'分集讲义.pdf', 'metadata.json', 'cover.jpg'})
            self.assertEqual(lib.safe_file(f'{bvid}/分集讲义.pdf'), published / '分集讲义.pdf')
        self.assertFalse((self.target / season / '03_BV1rRYM65ENj').exists())
        library = {video['id']: video for video in lib.catalog()}
        self.assertEqual(library[episodes[1]]['title'], '第 2 集')
        self.assertEqual(library[episodes[1]]['pdf_count'], 1)
        self.assertIn('无需上传', self.publish('--only', episodes[1]).stdout)

    def test_custom_manifest_only_publish_enriches_dates_and_replaces_members(self):
        name = 'custom-' + 'a' * 32
        folder = self.source / 'collections'
        folder.mkdir()
        path = folder / f'{name}.json'
        (self.part.parent / 'metadata.json').write_text(json.dumps({'pubdate': 100, 'private': True}))
        missing = 'BV1rRYM65ENj'
        path.write_text(json.dumps({'title': 'Lauren Tan', 'members': [missing, BV]}))
        self.publish('--only', name)
        published = self.target / path.relative_to(self.source)
        self.assertEqual(json.loads(published.read_text()), {
            'title': 'Lauren Tan', 'members': [missing, BV], 'pubdates': {BV: 100}, 'sort': 'pubdate',
        })
        self.assertFalse((self.target / 'up-1').exists())
        self.assertIn('无需上传', self.publish('--only', name).stdout)
        path.write_text(json.dumps({'title': 'Lauren Tan', 'members': [BV]}))
        self.publish('--only', name, expected=2)
        self.publish('--only', name, '--overwrite')
        self.assertEqual(json.loads(published.read_text())['members'], [BV])
        path.write_text(json.dumps({'title': 'Lauren Tan', 'members': [BV, BV]}))
        self.publish('--only', name, expected=1)
        self.assertEqual(json.loads(published.read_text())['members'], [BV])

    def test_same_bv_cannot_publish_to_a_second_directory(self):
        self.publish('--only', BV)
        nested = self.source / f'up-2/season-7/01_{BV}'
        nested.mkdir(parents=True)
        (nested / 'note.pdf').write_bytes(b'%PDF same')
        result = self.publish('--only', 'up-2', '--overwrite', expected=1)
        self.assertIn('different path', result.stderr)
        self.assertFalse((self.target / 'up-2').exists())

    def request(self, action, files, **kwargs):
        return receive(dict(root=str(self.target), action=action, files=files, **kwargs))

    def test_receiver_rechecks_conflict_after_transfer(self):
        name = f'{VIDEO}/P01/race.pdf'
        files = {name: hashlib.sha256(b'ours').hexdigest()}
        self.assertEqual(self.request('plan', files)['new'], [name])
        token = uuid.uuid4().hex
        stage = Path(self.request('prepare', files, token=token)['stage'])
        incoming = stage / name
        incoming.parent.mkdir(parents=True)
        incoming.write_bytes(b'ours')
        target = self.target / name
        target.parent.mkdir(parents=True)
        target.write_bytes(b'another publisher')
        result = self.request('commit', files, token=token)
        self.assertTrue(result['blocked'])
        self.assertEqual(target.read_bytes(), b'another publisher')
        self.assertFalse(stage.exists())

    def test_checksum_failure_publishes_no_files(self):
        names = [f'{VIDEO}/P01/first.pdf', f'{VIDEO}/P01/broken.pdf']
        files = dict.fromkeys(names, hashlib.sha256(b'complete').hexdigest())
        token = uuid.uuid4().hex
        stage = Path(self.request('prepare', files, token=token)['stage'])
        for name, content in zip(names, [b'complete', b'truncated']):
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        with self.assertRaisesRegex(ValueError, 'checksum'):
            self.request('commit', files, token=token)
        self.assertFalse((self.target / VIDEO).exists())
        self.assertFalse(stage.exists())

    def test_destination_symlink_cannot_write_outside_library(self):
        outside = self.target.parent / 'outside'
        outside.mkdir()
        (self.target / 'up-1').symlink_to(outside)
        self.publish(expected=1)
        self.assertEqual(list(outside.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
