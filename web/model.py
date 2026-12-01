"""Model: mounted collection directories are the only content store."""
import json
from threading import Lock
from pathlib import Path
from urllib.parse import quote

from .material_paths import (
    BV, COLLECTION, EPISODE, NOTE_SET, PART, PUBLIC, material_directories,
    material_path, reading_directories,
)


class Library:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self._metadata_cache = {}
        self._metadata_lock = Lock()

    def item_folders(self):
        items = {}
        for item_id, folder in material_directories(self.root):
            if item_id in items:
                raise ValueError(f'duplicate reading item: {item_id}')
            items[item_id] = folder
        return items

    def folder_for(self, item_id):
        if NOTE_SET.fullmatch(item_id):
            folder = self.root / item_id
            return folder if folder.is_dir() and not folder.is_symlink() else None
        return self.item_folders().get(item_id) if BV.fullmatch(item_id) else None

    def safe_file(self, relative):
        path = Path(relative)
        if path.is_absolute() or len(path.parts) < 2 or '..' in path.parts:
            raise FileNotFoundError(relative)
        if BV.fullmatch(path.parts[0]):
            folder = self.folder_for(path.parts[0])
            if folder is None:
                raise FileNotFoundError(relative)
            path = folder.relative_to(self.root).joinpath(*path.parts[1:])
        if not material_path(path) or path.suffix.lower() not in PUBLIC:
            raise FileNotFoundError(relative)
        target = self.root / path
        if any(p.is_symlink() for p in (target, *target.parents) if self.root in p.parents):
            raise FileNotFoundError(relative)
        if not target.is_file():
            raise FileNotFoundError(relative)
        return target

    def files(self, folder):
        return sorted((p for p in folder.iterdir() if p.is_file() and not p.is_symlink()
                       and not p.name.startswith('.') and p.suffix.lower() in PUBLIC), key=lambda p: p.name)

    def link(self, path):
        relative = path.relative_to(self.root)
        if len(relative.parts) >= 3:
            if BV.fullmatch(relative.parts[1]):
                relative = Path(*relative.parts[1:])
            elif episode := EPISODE.fullmatch(relative.parts[2]):
                relative = Path(episode[1], *relative.parts[3:])
        return '/files/' + quote(relative.as_posix(), safe='/')

    def metadata(self, folder, filename='metadata.json'):
        # Download metadata can contain megabytes unrelated to the reader.
        # Keep only display fields in memory, and still check the file on every
        # request so SCP replacements and edits are visible without a TTL.
        path = folder / filename
        with self._metadata_lock:
            try:
                if path.is_symlink():
                    self._metadata_cache.pop(path, None)
                    return {}, '元数据为符号链接，未读取'
                stat = path.stat()
                version = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
                cached = self._metadata_cache.get(path)
                if cached and cached[0] == version:
                    return cached[1], ''
                data = json.loads(path.read_text(encoding='utf-8'))
                data = data.get('data', data)
                if not isinstance(data, dict):
                    raise ValueError('metadata must be an object')
                pages = data.get('pages') if isinstance(data.get('pages'), list) else []
                owner = data.get('owner') if isinstance(data.get('owner'), dict) else {}
                display = {'title': data.get('title'), 'owner': {'name': owner.get('name')},
                           'pages': [{'page': p.get('page'), 'part': p.get('part')}
                                     for p in pages if isinstance(p, dict)]}
                self._metadata_cache[path] = version, display
                return display, ''
            except (OSError, ValueError, AttributeError):
                self._metadata_cache.pop(path, None)
                return {}, '元数据缺失或无法读取，使用目录名称'

    def unit(self, folder, title):
        files = self.files(folder)
        def group(extension):
            return [{'name': p.name, 'url': self.link(p)} for p in files if p.suffix.lower() in extension]
        return {'id': folder.name, 'title': title, 'pdfs': group({'.pdf'}), 'documents': group({'.md', '.txt'}),
                'downloads': [{'name': p.name, 'url': self.link(p)} for p in files
                              if p.stem != 'cover' and p.suffix.lower() in PUBLIC],
                'transcript': next((self.link(p) for p in files if p.name == 'transcript.jsonl'), None)}

    def group_seasons(self, videos, folders):
        shelf = []
        seasons = {}
        for video in videos:
            folder = folders[video['id']]
            if not EPISODE.fullmatch(folder.name):
                shelf.append(video)
                continue
            seasons.setdefault(folder.parent, []).append((int(folder.name.split('_', 1)[0]), video))
        for folder, members in seasons.items():
            members.sort(key=lambda member: (member[0], member[1]['id']))
            season = folder.name.removeprefix('season-')
            mid = folder.parent.name.removeprefix('up-')
            data, _ = self.metadata(folder, filename='season.json')
            units = []
            for number, video in members:
                material = video['units'][0] if video['units'] else self.empty_unit()
                units.append(dict(material, id=video['id'], title=video['title'], episode=number,
                                  cover=video['cover'], warning=video['warning']))
            shelf.append({'id': f'season-{mid}-{season}', 'title': str(data.get('title') or f'合集 {season}'),
                          'author': next((v['author'] for _, v in members if v['author']), ''),
                          'cover': next((unit['cover'] for unit in units if unit['cover']), None),
                          'units': units, 'pdf_count': sum(v['pdf_count'] for _, v in members),
                          'part_count': len(units), 'season': season})
        return sorted(shelf, key=lambda item: item['id'])

    @staticmethod
    def empty_unit():
        return {'id': 'main', 'title': '视频讲义', 'pdfs': [], 'documents': [],
                'downloads': [], 'transcript': None}

    def catalog(self, *, grouped=False):
        videos = []
        folders = self.item_folders()
        for item_id, folder in sorted(folders.items()):
            data, warning = self.metadata(folder)
            pages = {f"P{int(p['page']):02d}": p for p in data.get('pages', []) if isinstance(p, dict) and str(p.get('page', '')).isdigit()}
            units = []
            base = self.unit(folder, '视频讲义' if BV.fullmatch(item_id) else '资料集')
            if base['downloads']:
                base['id'] = 'main'
                units.append(base)
            for part in reading_directories(folder):
                if part == folder:
                    continue
                meta, _ = self.metadata(part)
                page = pages.get(part.name, {})
                title = page.get('part') or meta.get('title') or part.name
                units.append(self.unit(part, str(title)))
            covers = [p for p in self.files(folder) if p.stem == 'cover' and p.suffix in {'.jpg', '.png', '.webp'}]
            videos.append({'id': item_id, 'title': str(data.get('title') or item_id),
                           'author': str((data.get('owner') or {}).get('name') or ''),
                           'cover': self.link(covers[0]) if covers else None, 'warning': warning,
                           'units': units, 'pdf_count': sum(len(u['pdfs']) for u in units),
                           'part_count': sum(u['id'] != 'main' for u in units)})
        return self.group_seasons(videos, folders) if grouped else videos

    def document(self, relative):
        path = self.safe_file(relative)
        if path.suffix.lower() not in {'.md', '.txt', '.jsonl'}:
            raise FileNotFoundError(relative)
        if path.stat().st_size > 8_000_000:
            return '文件较大，请从材料列表下载阅读。'
        return path.read_text(encoding='utf-8', errors='replace')
