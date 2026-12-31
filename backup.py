"""Back up MongoDB and every MinIO object version into a verified ZIP archive."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from object_storage import connection
from pymongo import MongoClient

WORKSPACE = Path(__file__).resolve().parents[min(2, len(Path(__file__).resolve().parents) - 1)]
BACKUPS = Path(os.getenv("BACKUP_DIRECTORY", str(WORKSPACE / "backups")))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def verify(path):
    with ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        files = {entry["path"]: entry for entry in manifest["files"]}
        if "mongodb.archive.gz" not in files or len(files) != len(manifest["files"]):
            raise RuntimeError("Backup manifest has missing or duplicate files")
        for entry in manifest["files"]:
            checksum = hashlib.sha256()
            size = 0
            with archive.open(entry["path"]) as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    checksum.update(chunk)
                    size += len(chunk)
            if checksum.hexdigest() != entry["sha256"] or size != entry["size"]:
                raise RuntimeError(f"Backup integrity check failed: {entry['path']}")
        for entry in manifest["objects"]:
            if entry.get("isDeleteMarker"):
                continue
            archived = files.get(entry["path"])
            if not archived or archived["sha256"] != entry["sha256"]:
                raise RuntimeError("Object reference differs from the backup manifest")
        if archive.testzip():
            raise RuntimeError("ZIP integrity check failed")
    return manifest


def expire_backups(destination, keep, retention_days=30):
    if retention_days < 1:
        raise ValueError("Retention must be at least one day")
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    for old in destination.glob("teacher-observations-*.zip"):
        if old != keep and datetime.fromtimestamp(old.stat().st_mtime, timezone.utc) < cutoff:
            old.unlink()


def make_backup(destination=BACKUPS, retention_days=30):
    if retention_days < 1:
        raise ValueError("Retention must be at least one day")
    destination.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target = destination / f"teacher-observations-{stamp}.zip"
    temporary = target.with_suffix(".zip.tmp")
    database = os.getenv("MONGO_DATABASE", "teacher_observations")
    tool = shutil.which("mongodump") or r"C:\MongoDB\DatabaseTools\mongodb-database-tools-windows-x86_64-100.20.1\bin\mongodump.exe"
    client, bucket = connection()
    mongo = MongoClient(os.getenv("MONGO_URI", "mongodb://127.0.0.1:27017"), tz_aware=True)
    entries = []
    try:
        with tempfile.TemporaryDirectory() as staging, ZipFile(temporary, "w", ZIP_DEFLATED, compresslevel=3) as archive:
            dump = Path(staging) / "mongodb.archive.gz"
            subprocess.run([tool, "--uri", os.getenv("MONGO_URI", "mongodb://127.0.0.1:27017"),
                            "--db", database, "--archive=" + str(dump), "--gzip"], check=True)
            collections = {}
            for name in mongo[database].list_collection_names():
                # Session TTL cleanup can run even while application writers are stopped.
                ttl = any("expireAfterSeconds" in index for index in mongo[database][name].list_indexes())
                if not ttl:
                    collections[name] = mongo[database][name].count_documents({})
            def add(path, stream):
                checksum = hashlib.sha256()
                size = 0
                with archive.open(path, "w", force_zip64=True) as target:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        target.write(chunk)
                        checksum.update(chunk)
                        size += len(chunk)
                entry = {"path": path, "sha256": checksum.hexdigest(), "size": size}
                entries.append(entry)
                return entry
            with dump.open("rb") as stream:
                add("mongodb.archive.gz", stream)
            versions = []
            for item in client.list_objects(bucket, recursive=True, include_version=True):
                if item.is_delete_marker:
                    versions.append({"key": item.object_name, "versionId": item.version_id, "isDeleteMarker": True})
                    continue
                info = client.stat_object(bucket, item.object_name, version_id=item.version_id)
                response = client.get_object(bucket, item.object_name, version_id=item.version_id)
                try:
                    path = "objects/" + digest((item.object_name + item.version_id).encode())
                    entry = add(path, response)
                finally:
                    response.close()
                    response.release_conn()
                versions.append({"key": item.object_name, "versionId": item.version_id,
                                 **entry, "contentType": info.content_type,
                                 "legalHold": client.is_object_legal_hold_enabled(bucket, item.object_name, version_id=item.version_id)})
            archive.writestr("manifest.json", json.dumps({"formatVersion": 2, "database": database, "bucket": bucket,
                "createdAt": stamp, "collections": collections, "files": entries, "objects": versions}, ensure_ascii=False, indent=2))
        verify(temporary)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
        mongo.close()
    expire_backups(destination, target, retention_days)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--destination", type=Path, default=BACKUPS)
    parser.add_argument("--retention-days", type=int, default=30)
    args = parser.parse_args()
    path = args.verify or make_backup(args.destination, args.retention_days)
    manifest = verify(path)
    print(path, "verified", len(manifest["objects"]), "object versions")
