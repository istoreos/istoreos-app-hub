#!/usr/bin/env python3
"""Deterministic, relocatable production closure. No credentials or user state.

The wire tar contains only numbered regular files. Paths and relative symlinks
are declared in its first member; the small device extractor never needs tar
extensions or extraction through symlink parents.
"""
import gzip
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import sys
import tarfile


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def pack(app, output, arch):
    assert arch in ('amd64', 'arm64')
    assert not output.exists()
    entries = []
    total = 0
    for path in sorted(app.rglob('*')):
        rel = path.relative_to(app).as_posix()
        assert not any(c in rel for c in ('\x00', '\n', '\r', '\\'))
        assert not any(p in ('.', '..', '') for p in PurePosixPath(rel).parts)
        st = path.lstat()
        item = {'path': rel}
        if stat.S_ISLNK(st.st_mode):
            target = os.readlink(path)
            assert not os.path.isabs(target) and '\\' not in target
            assert path.resolve().is_relative_to(app.resolve()), rel
            item.update(type='link', target=target)
        elif stat.S_ISDIR(st.st_mode):
            item.update(type='dir')
        else:
            assert stat.S_ISREG(st.st_mode), rel
            assert path.name not in ('.npmrc', '.env'), rel
            item.update(type='file', bytes=st.st_size, sha256=sha(path), mode=0o755 if st.st_mode & 0o111 else 0o644)
            total += st.st_size
        entries.append(item)
    lock = sha(app / 'package-lock.json')
    manifest = {'schema_version': 1, 'format': 'dsh-native-bundle/v1', 'arch': arch,
                'dsh': '0.2.2-rc.5', 'node': '24.22.1', 'npm': '11.19.1',
                'pnpm': '10.15.1', 'libc': 'glibc', 'lock_sha256': lock,
                'unpacked_bytes': total, 'entries': entries}
    body = json.dumps(manifest, separators=(',', ':'), ensure_ascii=True).encode()
    assert len(body) < 32 * 1024 * 1024
    with output.open('xb') as raw, gzip.GzipFile(fileobj=raw, mode='wb', filename='', mtime=0) as zipped:
        with tarfile.open(fileobj=zipped, mode='w', format=tarfile.USTAR_FORMAT) as tar:
            import io
            info = tarfile.TarInfo('bundle.json'); info.size = len(body); info.mode = 0o644
            tar.addfile(info, io.BytesIO(body))
            for index, item in enumerate(entries):
                if item['type'] != 'file':
                    continue
                info = tarfile.TarInfo(f'files/{index:08d}')
                info.size, info.mode = item['bytes'], item['mode']
                with (app / item['path']).open('rb') as stream:
                    tar.addfile(info, stream)
    return {'schema_version': 1, 'arch': arch, 'dsh': manifest['dsh'], 'node': manifest['node'],
            'npm': manifest['npm'], 'pnpm': manifest['pnpm'], 'lock_sha256': lock,
            'archive_sha256': sha(output), 'archive_bytes': output.stat().st_size,
            'unpacked_bytes': total, 'entry_count': len(entries)}


if __name__ == '__main__':
    app, output, arch = sys.argv[1:]
    result = pack(Path(app), Path(output), arch)
    Path(output).with_suffix('.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result))
