"""Filesystem layout shared by the reader and both ends of publishing."""
import json
from pathlib import Path
import re

BV = re.compile(r'BV[0-9A-Za-z]{10}')
NOTE_SET = re.compile(r'kb-[A-Za-z0-9][A-Za-z0-9_-]{0,63}')
COLLECTION = re.compile(rf'(?:{BV.pattern}|{NOTE_SET.pattern})')
AUTHOR = re.compile(r'up-[1-9][0-9]*')
SEASON = re.compile(r'season-[1-9][0-9]*')
EPISODE = re.compile(rf'[0-9]*[1-9][0-9]*_({BV.pattern})')
CUSTOM = re.compile(r'custom-[0-9a-f]{32}')
PART = re.compile(r'P\d+')
PUBLIC = {'.pdf', '.jpg', '.jpeg', '.png', '.webp', '.md', '.txt', '.tex', '.zip', '.srt', '.vtt', '.jsonl'}


def season_supplements(data):
    ids = data.get('supplements', [])
    if not isinstance(ids, list) or any(not isinstance(i, str) or not NOTE_SET.fullmatch(i) for i in ids):
        raise ValueError('season supplements must be a list of kb- identifiers')
    return list(dict.fromkeys(ids))


def directories(folder):
    return (path for path in sorted(folder.iterdir()) if not path.is_symlink() and path.is_dir())


def material_directories(root):
    """Yield the public item ID and its on-disk directory."""
    for top in directories(root):
        if NOTE_SET.fullmatch(top.name):
            yield top.name, top
        elif AUTHOR.fullmatch(top.name):
            for item in directories(top):
                if BV.fullmatch(item.name):
                    yield item.name, item
                elif SEASON.fullmatch(item.name):
                    for member in directories(item):
                        if episode := EPISODE.fullmatch(member.name):
                            yield episode[1], member


def reading_directories(folder):
    yield folder
    if not EPISODE.fullmatch(folder.name):
        yield from (part for part in directories(folder) if PART.fullmatch(part.name))


def season_metadata(item):
    if EPISODE.fullmatch(item.name):
        path = item.parent / 'season.json'
        if not path.is_symlink() and path.is_file():
            return path
    return None


def is_season_metadata(path):
    parts = path.parts
    return (not path.is_absolute() and len(parts) == 3 and parts[2] == 'season.json'
            and bool(AUTHOR.fullmatch(parts[0]) and SEASON.fullmatch(parts[1])))


def is_custom_manifest(path):
    return (not path.is_absolute() and len(path.parts) == 2 and path.parts[0] == 'collections'
            and path.suffix == '.json' and bool(CUSTOM.fullmatch(path.stem)))


def custom_manifests(root):
    folder = root / 'collections'
    if folder.is_symlink() or not folder.is_dir():
        return
    for path in sorted(folder.iterdir()):
        if is_custom_manifest(path.relative_to(root)) and path.is_file() and not path.is_symlink():
            yield path


def positive_timestamp(value):
    return value if type(value) is int and value > 0 else None


def read_custom_manifest(path):
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError(f'{path.name}: expected a collection object')
    title, members = data.get('title'), data.get('members')
    if not isinstance(title, str) or not title.strip():
        raise ValueError(f'{path.name}: title is required')
    if data.get('sort', 'pubdate') != 'pubdate':
        raise ValueError(f'{path.name}: sort must be pubdate')
    if (not isinstance(members, list) or not members
            or any(not isinstance(bv, str) or not BV.fullmatch(bv) for bv in members)
            or len(set(members)) != len(members)):
        raise ValueError(f'{path.name}: members must be unique BV IDs')
    dates = data.get('pubdates', {})
    if not isinstance(dates, dict) or any(bv not in members or positive_timestamp(ts) is None
                                          for bv, ts in dates.items()):
        raise ValueError(f'{path.name}: invalid publication timestamps')
    return {'title': title.strip(), 'members': members, 'sort': 'pubdate', 'pubdates': dates}


def published_collection(path, folders):
    data = read_custom_manifest(path)
    for bvid in data['members']:
        if bvid not in folders:
            continue
        metadata = folders[bvid] / 'metadata.json'
        if metadata.is_symlink() or not metadata.is_file():
            continue
        try:
            details = json.loads(metadata.read_text(encoding='utf-8'))
            published = positive_timestamp(details.get('data', details).get('pubdate'))
        except (ValueError, AttributeError):
            continue
        if published is not None:
            data['pubdates'][bvid] = published
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':')) + '\n').encode()


def material_path(path):
    """Check a relative path to one public file or its display metadata."""
    parts = path.parts
    if path.is_absolute() or '..' in parts or len(parts) < 2 or parts[-1].startswith('.'):
        return False
    if is_season_metadata(path) or is_custom_manifest(path):
        return True
    if parts[-1] != 'metadata.json' and path.suffix.lower() not in PUBLIC:
        return False
    if NOTE_SET.fullmatch(parts[0]):
        return len(parts) == 2 or (len(parts) == 3 and bool(PART.fullmatch(parts[1])))
    if not AUTHOR.fullmatch(parts[0]):
        return False
    if BV.fullmatch(parts[1]):
        return len(parts) == 3 or (len(parts) == 4 and bool(PART.fullmatch(parts[2])))
    return len(parts) == 4 and bool(SEASON.fullmatch(parts[1]) and EPISODE.fullmatch(parts[2]))
