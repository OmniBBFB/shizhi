"""Model: mounted collection directories are the only content store."""
import json
from threading import Lock
from pathlib import Path
from urllib.parse import quote

from .material_paths import (
    BV, COLLECTION, EPISODE, NOTE_SET, PART, PUBLIC, material_directories,
    custom_manifests, material_path, positive_timestamp, read_custom_manifest, reading_directories, season_supplements,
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
                           'pubdate': positive_timestamp(data.get('pubdate')),
                           'pages': [{'page': p.get('page'), 'part': p.get('part')}
                                     for p in pages if isinstance(p, dict)]}
                if filename == 'season.json':
                    display['supplements'] = season_supplements(data)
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
        notes = {v['id']: v for v in videos if NOTE_SET.fullmatch(v['id'])}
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
            for note_id in data.get('supplements', []):
                if note := notes.get(note_id):
                    units.append(dict(note, supplement=True, chapters=note['units'] or [self.empty_unit()],
                                      pdfs=[pdf for chapter in note['units'] for pdf in chapter['pdfs']]))
            shelf.append({'id': f'season-{mid}-{season}', 'title': str(data.get('title') or f'合集 {season}'),
                          'author': next((v['author'] for _, v in members if v['author']), ''),
                          'cover': next((unit['cover'] for unit in units if unit['cover']), None),
                          'units': units, 'pdf_count': sum(v['pdf_count'] for _, v in members),
                          'part_count': len(members), 'season': season})
        linked = {u['id'] for v in shelf if 'season' in v for u in v['units'] if u.get('supplement')}
        return sorted((v for v in shelf if v['id'] not in linked), key=lambda item: item['id'])

    def custom_collections(self, videos, folders):
        by_id = {video['id']: video for video in videos}
        for path in custom_manifests(self.root):
            try:
                data = read_custom_manifest(path)
            except (OSError, ValueError):
                continue
            members = []
            authors = {}
            for bvid in data['members']:
                video = by_id.get(bvid)
                published = data['pubdates'].get(bvid)
                if video:
                    metadata, _ = self.metadata(folders[bvid])
                    published = metadata.get('pubdate') or published
                    chapters = video['units'] or [self.empty_unit()]
                    author_id = folders[bvid].relative_to(self.root).parts[0]
                    if author_id not in authors or video['author']:
                        authors[author_id] = video['author']
                    member = {'id': bvid, 'title': video['title'], 'author': video['author'],
                              'cover': video['cover'], 'warning': video['warning'], 'chapters': chapters,
                              'pdfs': [pdf for chapter in chapters for pdf in chapter['pdfs']]}
                else:
                    member = {'id': bvid, 'title': f'{bvid}（暂未发布）', 'author': '', 'cover': None,
                              'warning': '这集的材料暂未发布。', 'chapters': [self.empty_unit()], 'pdfs': []}
                members.append((published is None, published or 0, bvid, member))
            units = [dict(member, episode=number) for number, (_, _, _, member)
                     in enumerate(sorted(members), 1)]
            yield {'id': path.stem, 'title': data['title'], 'custom': True, 'units': units,
                   'author': next(iter(authors.values()), '') if len(authors) <= 1 else '跨 UP 主',
                   'cover': next((unit['cover'] for unit in units if unit['cover']), None),
                   'pdf_count': sum(len(unit['pdfs']) for unit in units), 'part_count': len(units)}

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
        if not grouped:
            return videos
        return [*self.group_seasons(videos, folders), *self.custom_collections(videos, folders)]

    def document(self, relative):
        path = self.safe_file(relative)
        if path.suffix.lower() not in {'.md', '.txt', '.jsonl'}:
            raise FileNotFoundError(relative)
        if path.stat().st_size > 8_000_000:
            return '文件较大，请从材料列表下载阅读。'
        return path.read_text(encoding='utf-8', errors='replace')
