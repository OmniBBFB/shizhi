"""Filesystem layout shared by the reader and both ends of publishing."""
from pathlib import Path
import re

BV = re.compile(r'BV[0-9A-Za-z]{10}')
NOTE_SET = re.compile(r'kb-[A-Za-z0-9][A-Za-z0-9_-]{0,63}')
COLLECTION = re.compile(rf'(?:{BV.pattern}|{NOTE_SET.pattern})')
AUTHOR = re.compile(r'up-[1-9][0-9]*')
SEASON = re.compile(r'season-[1-9][0-9]*')
EPISODE = re.compile(rf'[0-9]*[1-9][0-9]*_({BV.pattern})')
PART = re.compile(r'P\d+')
PUBLIC = {'.pdf', '.jpg', '.jpeg', '.png', '.webp', '.md', '.txt', '.tex', '.zip', '.srt', '.vtt', '.jsonl'}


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


def material_path(path):
    """Check a relative path to one public file or its display metadata."""
    parts = path.parts
    if path.is_absolute() or '..' in parts or len(parts) < 2 or parts[-1].startswith('.'):
        return False
    if is_season_metadata(path):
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
