import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from datetime import datetime, timedelta, timezone
import unittest
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backup import verify, expire_backups
from verify_restore import remap_references


class BackupTests(unittest.TestCase):
    def archive(self, directory, corrupt=False):
        path = Path(directory) / 'test.zip'
        payload = b'original signed bytes'
        checksum = hashlib.sha256(payload).hexdigest()
        entries = [dict(path='mongodb.archive.gz', sha256=hashlib.sha256(b'dump').hexdigest(), size=4),
                   dict(path='objects/one', sha256=checksum, size=len(payload))]
        manifest = dict(database='test', bucket='original', files=entries,
                        objects=[dict(key='one.pdf', versionId='old', path='objects/one', sha256=checksum)])
        with ZipFile(path, 'w') as archive:
            archive.writestr('mongodb.archive.gz', b'dump')
            archive.writestr('objects/one', b'tampered' if corrupt else payload)
            archive.writestr('manifest.json', json.dumps(manifest))
        return path

    def test_backup_integrity_accepts_original_and_rejects_tampering(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(verify(self.archive(directory))['database'], 'test')
            with self.assertRaisesRegex(RuntimeError, 'integrity'):
                verify(self.archive(directory, corrupt=True))

    def test_retention_preserves_latest_recent_and_unrelated_files(self):
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory)
            names = ['teacher-observations-old.zip', 'teacher-observations-new.zip', 'teacher-observations-latest.zip', 'manual.zip']
            paths = [destination / name for name in names]
            for path in paths:
                path.touch()
            old = (datetime.now(timezone.utc) - timedelta(days=31)).timestamp()
            for path in (paths[0], paths[2], paths[3]):
                os.utime(path, (old, old))
            expire_backups(destination, paths[2])
            self.assertFalse(paths[0].exists())
            self.assertTrue(all(path.exists() for path in paths[1:]))

    def test_restore_repairs_version_references_without_changing_signed_content(self):
        original = dict(bucket='source', key='signed.pdf', versionId='old-version', sha256='abc', size=12)
        document = dict(signedFiles=dict(pdf=original), history=[dict(file=original)], signedPdf=b'unchanged')
        versions = {('signed.pdf', 'old-version'): dict(versionId='new-version', sha256='abc', size=12)}
        result = remap_references(document, 'source', 'restore-check-test', versions)
        self.assertEqual(result['signedFiles']['pdf']['versionId'], 'new-version')
        self.assertEqual(result['history'][0]['file']['bucket'], 'restore-check-test')
        self.assertEqual(result['signedPdf'], b'unchanged')
        self.assertEqual(original['versionId'], 'old-version')

    def test_restore_rejects_missing_version_or_wrong_metadata(self):
        reference = dict(bucket='source', key='signed.pdf', versionId='old', sha256='correct', size=4)
        with self.assertRaisesRegex(RuntimeError, 'missing'):
            remap_references(reference, 'source', 'test', {})
        with self.assertRaisesRegex(RuntimeError, 'metadata'):
            remap_references(reference, 'source', 'test', {('signed.pdf', 'old'): dict(sha256='wrong', size=4)})


if __name__ == '__main__':
    unittest.main()
