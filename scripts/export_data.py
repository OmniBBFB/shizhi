#!/usr/bin/env python3
"""Export only files the reader uses; never package videos or build caches."""
import argparse
import tarfile
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from web.material_paths import material_directories, material_path, reading_directories, season_metadata


def reading_files(source):
    seasons = set()
    for _, video in material_directories(source):
        if (metadata := season_metadata(video)) and metadata not in seasons:
            seasons.add(metadata)
            yield metadata
        for folder in reading_directories(video):
            for path in sorted(folder.iterdir()):
                if not path.is_symlink() and path.is_file() and material_path(path.relative_to(source)):
                    yield path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    source = args.source.resolve(strict=True)
    files = list(reading_files(source))
    if not files:
        parser.error('没有找到可导出的 BV 阅读材料')
    output = args.output.resolve()
    if output.is_relative_to(source) and any(output.is_relative_to(folder) for _, folder in material_directories(source)):
        parser.error('导出包不能写入 BV 材料目录')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(output, 'w:gz', compresslevel=3) as archive:
        for path in files:
            archive.add(path, arcname=path.relative_to(source), recursive=False)
    print(f'{len(files)} files, {sum(p.stat().st_size for p in files):,} bytes -> {output}')


if __name__ == '__main__':
    main()
