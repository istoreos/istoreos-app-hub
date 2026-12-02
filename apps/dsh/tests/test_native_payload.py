import gzip
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('dsh_pack', ROOT / 'tools/native-payload/pack.py')
pack = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pack)


class NativePayload(unittest.TestCase):
    def test_shipped_policy_matches_lock_and_target_identities(self):
        share = ROOT / 'dsh/files/native'
        policy = json.loads((share / 'payload-policy.json').read_text())
        lock = hashlib.sha256((share / 'package-lock.json').read_bytes()).hexdigest()
        self.assertEqual(set(policy['artifacts']), {'amd64', 'arm64'})
        for arch, artifact in policy['artifacts'].items():
            self.assertEqual(artifact['arch'], arch)
            self.assertEqual(artifact['lock_sha256'], lock)
            self.assertRegex(artifact['reference'], r'^linkease/dsh-native-deps@sha256:[a-f0-9]{64}$')
            self.assertRegex(artifact['config_id'], r'^sha256:[a-f0-9]{64}$')

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR'))
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.app = self.base / 'build-A'
        self.app.mkdir()
        (self.app / 'package-lock.json').write_text('{}')
        (self.app / 'node_modules/deep/directory').mkdir(parents=True)
        (self.app / 'node_modules/deep/directory/large.bin').write_bytes(bytes(range(256)) * 2048)
        (self.app / 'node_modules/.bin').mkdir()
        (self.app / 'node_modules/.bin/tool').symlink_to('../deep/directory/large.bin')
        self.archive = self.base / 'payload.gz'
        self.meta = pack.pack(self.app, self.archive, 'amd64')
        self.dest = self.base / 'unrelated-B'
        self.dest.mkdir()

    def extract(self, meta=None):
        m = meta or self.meta
        return subprocess.run(['node', str(ROOT / 'dsh/files/native/extract.cjs'), str(self.archive),
                               str(self.dest), 'amd64', m['lock_sha256'], m['archive_sha256'],
                               str(m['archive_bytes']), str(m['unpacked_bytes'])], capture_output=True)

    def test_relocation_and_relative_symlink(self):
        self.app.rename(self.base / 'build-A-unavailable')
        result = self.extract()
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertEqual((self.dest / 'node_modules/.bin/tool').read_bytes(), bytes(range(256)) * 2048)

    def test_corruption_rejected(self):
        b = bytearray(self.archive.read_bytes())
        b[-8] ^= 1
        self.archive.write_bytes(b)
        self.assertNotEqual(self.extract().returncode, 0)

    def test_archive_hash_rejected(self):
        m = dict(self.meta, archive_sha256='0' * 64)
        self.assertNotEqual(self.extract(m).returncode, 0)

    def test_traversal_manifest_rejected(self):
        raw = gzip.decompress(self.archive.read_bytes())
        with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
            manifest = json.load(tar.extractfile('bundle.json'))
        manifest['entries'][0]['path'] = '../outside'
        output = io.BytesIO()
        with tarfile.open(fileobj=output, mode='w', format=tarfile.USTAR_FORMAT) as tar:
            body = json.dumps(manifest).encode()
            info = tarfile.TarInfo('bundle.json'); info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
        self.archive.write_bytes(gzip.compress(output.getvalue()))
        m = dict(self.meta, archive_bytes=self.archive.stat().st_size,
                 archive_sha256=hashlib.sha256(self.archive.read_bytes()).hexdigest())
        self.assertNotEqual(self.extract(m).returncode, 0)
        self.assertFalse((self.base / 'outside').exists())

    def test_external_build_link_rejected(self):
        (self.app / 'external').symlink_to('/etc/passwd')
        with self.assertRaises(AssertionError):
            pack.pack(self.app, self.base / 'bad.gz', 'amd64')


if __name__ == '__main__':
    unittest.main()
