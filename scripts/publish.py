#!/usr/bin/env python3
"""Publish reading materials with Git ignore rules and rsync over SSH."""
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from web.material_paths import (
    custom_manifests, is_custom_manifest, material_directories, material_path, published_collection,
    reading_directories, season_metadata,
)
from publish_receiver import digest, metadata_bytes

REPOSITORY = Path(__file__).resolve().parents[1]

def run(command, **kwargs):
    return subprocess.run(command, check=True, **kwargs)


def candidates(source, only):
    matched = False
    seasons = set()
    for path in custom_manifests(source):
        relative = path.relative_to(source).as_posix()
        if not only or only in {path.stem, relative}:
            yield path, relative
            matched = True
    for item_id, item in material_directories(source):
        relative = item.relative_to(source)
        selectors = {item_id, relative.as_posix(), *[parent.as_posix() for parent in relative.parents if parent.parts]}
        if only and only not in selectors:
            continue
        matched = True
        if (metadata := season_metadata(item)) and metadata not in seasons:
            seasons.add(metadata)
            yield metadata, metadata.relative_to(source).as_posix()
        for folder in reading_directories(item):
            for path in sorted(folder.iterdir()):
                name = path.relative_to(source)
                if not path.is_symlink() and path.is_file() and material_path(name):
                    yield path, name.as_posix()
    if only and not matched:
        raise ValueError('--only must name an existing BV, kb- item, author/season path or custom collection')


def selected_files(source, only, ignore_file, temporary):
    paths = list(candidates(source, only))
    matcher = temporary / 'matcher'
    matcher.mkdir()
    # Use Git itself so !, **, directory patterns and escaped # behave as documented.
    environment = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    environment.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull)
    run(['git', 'init', '-q', '--template=', str(matcher)],
        stdout=subprocess.DEVNULL, env=environment)
    rules = (REPOSITORY / '.shizhiignore').read_text(encoding='utf-8')
    if ignore_file.exists():
        rules += '\n' + ignore_file.read_text(encoding='utf-8')
    (matcher / '.gitignore').write_text(rules, encoding='utf-8')
    names = [path.relative_to(source).as_posix() for path, _ in paths]
    if not names:
        return []
    result = subprocess.run(['git', '-C', str(matcher), '-c', f'core.excludesFile={os.devnull}',
                             'check-ignore', '--no-index', '-z', '--stdin'],
                            input=b''.join(os.fsencode(n) + b'\0' for n in names),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=environment)
    if result.returncode not in (0, 1):
        raise ValueError(result.stderr.decode(errors='replace'))
    ignored = set(os.fsdecode(n) for n in result.stdout.split(b'\0') if n)
    return [p for p, name in zip(paths, names) if name not in ignored]


class Destination:
    def __init__(self, target, ssh_options):
        self.host = None
        self.options = ssh_options
        if ':' in target and not target.startswith('/'):
            self.host, target = target.split(':', 1)
            if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.@-]*', self.host):
                raise ValueError('use an SSH config alias or user@host as destination host')
        self.root = Path(target).expanduser().as_posix() if not self.host else target
        if not self.root.startswith('/') or any(c in self.root for c in '\n\r\0'):
            raise ValueError('destination path must be absolute')

    def request(self, action, files, **kwargs):
        payload = dict(action=action, root=self.root, files=files, **kwargs)
        code = '\n'.join((REPOSITORY / path).read_text(encoding='utf-8')
                         for path in ('web/material_paths.py', 'scripts/publish_receiver.py'))
        command = [sys.executable, '-c', code]
        if self.host:
            command = ['ssh', *self.options, self.host, 'python3 -c ' + shlex.quote(code)]
        result = run(command, input=json.dumps(payload), text=True, capture_output=True)
        return json.loads(result.stdout)

    def upload(self, source, stage):
        target = f'{self.host}:{stage}/' if self.host else stage + '/'
        command = ['rsync', '-rt', '--protect-args', '--itemize-changes']
        if self.host:
            command += ['-e', shlex.join(['ssh', *self.options])]
        run([*command, '--', str(source) + '/', target])


def show_plan(result):
    for key, label in [('new', '新增'), ('same', '相同，跳过'), ('conflict', '冲突')]:
        print(f'{label}: {len(result[key])}')
        if key != 'same':
            for name in result[key]:
                print('  ' + name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=REPOSITORY / 'publish.local.json')
    parser.add_argument('--source', type=Path)
    parser.add_argument('--destination', help='SSH_ALIAS:/absolute/data/path, or a local absolute directory')
    parser.add_argument('--only', help='publish one BV, kb- item, author/season path or custom collection')
    parser.add_argument('--ignore-file', type=Path, help='default: SOURCE/.shizhiignore')
    parser.add_argument('--dry-run', action='store_true', help='compare without writing to the destination')
    parser.add_argument('--overwrite', action='store_true', help='explicitly replace conflicting files')
    args = parser.parse_args()
    config = json.loads(args.config.expanduser().read_text()) if args.config.expanduser().exists() else {}
    if not isinstance(config, dict):
        parser.error('config must be a JSON object')
    source_value = args.source or config.get('source')
    target = args.destination or config.get('destination')
    if not source_value or not target:
        parser.error('set --source and --destination, or configure publish.local.json')
    for dependency in ('git', 'rsync'):
        if not shutil.which(dependency):
            parser.error(f'{dependency} is required')
    source = Path(source_value).expanduser().resolve(strict=True)
    if not source.is_dir():
        parser.error('source must be a directory')
    options = config.get('ssh_options', [])
    if not isinstance(options, list) or any(not isinstance(v, str) for v in options):
        parser.error('ssh_options must be an array of strings')
    destination = Destination(target, options)
    ignore = (args.ignore_file.expanduser() if args.ignore_file else source / '.shizhiignore')
    if args.ignore_file and not ignore.is_file():
        parser.error('--ignore-file must exist')
    with tempfile.TemporaryDirectory(prefix='shizhi-publish-') as temp:
        temporary = Path(temp)
        selected = selected_files(source, args.only, ignore, temporary)
        stage = temporary / 'materials'
        stage.mkdir()
        manifest = {}
        folders = dict(material_directories(source))
        for path, name in selected:
            if name in manifest:
                if manifest[name] != digest(path):
                    raise ValueError(f'多个本地文件映射到 {name}，且内容不同：{path.relative_to(source)}')
                continue
            copy = stage / name
            copy.parent.mkdir(parents=True, exist_ok=True)
            if is_custom_manifest(Path(name)):
                copy.write_bytes(published_collection(path, folders))
            elif path.name in {'metadata.json', 'season.json'}:
                copy.write_bytes(metadata_bytes(path))
            else:
                shutil.copyfile(path, copy)
            manifest[name] = digest(copy)
        size = sum(p.stat().st_size for p in stage.rglob('*') if p.is_file())
        print(f'已筛选 {len(manifest)} 个文件，{size / 1024 ** 2:.2f} MiB', flush=True)
        if not manifest:
            return 0
        result = destination.request('plan', manifest)
        show_plan(result)
        if result['conflict'] and not args.overwrite:
            print('存在冲突，未发布任何文件。核对后使用 --overwrite 显式覆盖。', file=sys.stderr)
            return 2
        if args.dry_run:
            print('预览完成，目标目录未改动。')
            return 0
        changed = result['new'] + result['conflict']
        if not changed:
            print('全部相同，无需上传。')
            return 0
        # Transfer only changed files. The receiver still rechecks the full manifest.
        for name in result['same']:
            (stage / name).unlink()
        token = uuid.uuid4().hex
        remote_stage = destination.request('prepare', manifest, token=token)['stage']
        try:
            destination.upload(stage, remote_stage)
        except BaseException:
            try:
                destination.request('cleanup', {}, token=token)
            except Exception:
                print(f'临时目录待清理: {remote_stage}', file=sys.stderr)
            raise
        committed = destination.request('commit', manifest, token=token,
                                        overwrite=args.overwrite, owner=config.get('owner', '10001:10001'))
        if committed.get('blocked'):
            show_plan(committed)
            print('传输期间目标发生冲突，未发布任何文件。', file=sys.stderr)
            return 2
        print(f'发布完成：新增 {len(committed["new"])}，覆盖 {len(committed["conflict"])}；刷新网页即可查看。')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, AttributeError, subprocess.CalledProcessError) as error:
        if isinstance(error, subprocess.CalledProcessError):
            print(f'publish: {error.cmd[0]} failed (exit {error.returncode})', file=sys.stderr)
            if error.stderr:
                print(error.stderr, file=sys.stderr)
        else:
            print(f'publish: {error}', file=sys.stderr)
        sys.exit(1)
