"""One-shot receiver sent over SSH by publish.py; no server installation needed."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys

if 'material_path' not in globals():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from web.material_paths import is_custom_manifest, is_season_metadata, material_path, material_directories, read_custom_manifest, season_supplements


def display_metadata(data):
    data = data.get('data', data)
    if not isinstance(data, dict):
        raise ValueError('metadata must be an object')
    owner = data.get('owner') if isinstance(data.get('owner'), dict) else {}
    pages = data.get('pages') if isinstance(data.get('pages'), list) else []
    return {'title': data.get('title'), 'owner': {'name': owner.get('name')},
            'pages': [{'page': p.get('page'), 'part': p.get('part')}
                      for p in pages if isinstance(p, dict)]}


def metadata_bytes(path):
    data = json.loads(path.read_text(encoding='utf-8'))
    display = display_metadata(data)
    if path.name == 'season.json':
        title = display['title']
        if not isinstance(title, str) or not title.strip():
            raise ValueError('season.json requires a nonempty title')
        display = {'title': title.strip()}
        if supplements := season_supplements(data.get('data', data)):
            display['supplements'] = supplements
    return (json.dumps(display, ensure_ascii=False, sort_keys=True, separators=(',', ':')) + '\n').encode()


def digest(path):
    if path.name in {'metadata.json', 'season.json'}:
        try:
            return hashlib.sha256(metadata_bytes(path)).hexdigest()
        except (ValueError, AttributeError, UnicodeError):
            pass  # An invalid existing file is a conflict, never silently replaced.
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def checked_path(root, name):
    relative = Path(name)
    if not material_path(relative):
        raise ValueError(f'invalid material path: {name}')
    path = root / relative
    for item in (path, *path.parents):
        if item == root:
            break
        if item.is_symlink():
            raise ValueError(f'symlink is not allowed: {item}')
    return path


def plan(root, files):
    known = {}
    for item_id, folder in material_directories(root):
        known.setdefault(item_id, set()).add(folder.relative_to(root))
    proposed = {}
    result = {'new': [], 'same': [], 'conflict': []}
    for name, expected in files.items():
        target = checked_path(root, name)
        relative = target.relative_to(root)
        if relative.parts[0].startswith('up-') and not is_season_metadata(relative):
            grouped = relative.parts[1].startswith('season-')
            item = Path(*relative.parts[:3 if grouped else 2])
            item_id = item.name.split('_', 1)[-1]
            homes = known.get(item_id, set()) | {proposed.setdefault(item_id, item)}
            if homes != {item}:
                raise ValueError(f'{item_id} already has a different path; migrate it before publishing')
        for parent in target.parents:
            if parent == root:
                break
            if parent.exists() and not parent.is_dir():
                raise ValueError(f'not a directory: {parent}')
        if target.exists() and not target.is_file():
            raise ValueError(f'not a regular file: {target}')
        state = 'new' if not target.exists() else 'same' if digest(target) == expected else 'conflict'
        result[state].append(name)
    return result


def receive(request):
    root = Path(request['root']).expanduser()
    if not root.is_absolute() or not root.is_dir() or root.is_symlink():
        raise ValueError('destination must be an existing absolute directory, not a symlink')
    root = root.resolve()
    files = request['files']
    action = request['action']
    if action == 'plan':
        return plan(root, files)
    token = request['token']
    if not re.fullmatch(r'[0-9a-f]{32}', token):
        raise ValueError('invalid staging token')
    workspace = root / '.shizhi-publish'
    if workspace.is_symlink():
        raise ValueError('staging directory must not be a symlink')
    workspace.mkdir(mode=0o700, exist_ok=True)
    stage = workspace / token
    if action == 'prepare':
        stage.mkdir(mode=0o700)
        return {'stage': str(stage)}
    if stage.is_symlink() or not stage.is_dir():
        raise ValueError('staging directory is missing or invalid')
    if action == 'cleanup':
        shutil.rmtree(stage)
        return {'cleaned': True}
    if action != 'commit':
        raise ValueError('unknown action')
    lock = workspace / 'publish.lock'
    if lock.is_symlink():
        raise ValueError('lock must not be a symlink')
    try:
        with lock.open('a') as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            result = plan(root, files)  # Recheck under the lock, after transfer.
            if result['conflict'] and not request.get('overwrite'):
                return dict(result, blocked=True)
            changed = sorted(result['new'] + result['conflict'],
                             key=lambda name: is_custom_manifest(Path(name)))
            # Validate the entire upload before publishing any file.
            for name in changed:
                incoming = checked_path(stage, name)
                if not incoming.is_file() or digest(incoming) != files[name]:
                    raise ValueError(f'uploaded file failed checksum: {name}')
                if is_custom_manifest(Path(name)):
                    read_custom_manifest(incoming)
            owner = tuple(map(int, request.get('owner', '10001:10001').split(':')))
            if len(owner) != 2 or min(owner) < 0:
                raise ValueError('owner must be UID:GID')
            for name in changed:
                target = checked_path(root, name)
                incoming = checked_path(stage, name)
                for parent in reversed(target.parents):
                    if parent == root or root not in parent.parents:
                        continue
                    if not parent.exists():
                        parent.mkdir(mode=0o755)
                        parent.chmod(0o755)
                        if os.geteuid() == 0:
                            os.chown(parent, *owner)
                incoming.chmod(0o644)
                if os.geteuid() == 0:
                    os.chown(incoming, *owner)
                os.replace(incoming, target)
            return dict(result, blocked=False)
    finally:
        shutil.rmtree(stage)


if __name__ == '__main__':
    try:
        print(json.dumps(receive(json.load(sys.stdin)), ensure_ascii=False))
    except (OSError, ValueError, AttributeError) as error:
        print(f'publish receiver: {error}', file=sys.stderr)
        sys.exit(1)
