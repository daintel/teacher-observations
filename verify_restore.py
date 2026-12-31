"""Restore a backup to an isolated database and bucket, then verify file hashes."""
import argparse
import hashlib
import os
import shutil
import subprocess
import uuid
from pathlib import Path
from zipfile import ZipFile

from pymongo import MongoClient

from backup import verify
from object_storage import connection
from minio.commonconfig import ENABLED
from minio.versioningconfig import VersioningConfig


def remap_references(value, source_bucket, target_bucket, versions):
    """MinIO assigns new version IDs on restore; repair references in the test DB."""
    if isinstance(value, list):
        return [remap_references(item, source_bucket, target_bucket, versions) for item in value]
    if not isinstance(value, dict):
        return value
    result = {key: remap_references(item, source_bucket, target_bucket, versions) for key, item in value.items()}
    if result.get("bucket") == source_bucket and "key" in result and "versionId" in result:
        original = (result["key"], result["versionId"])
        if original not in versions:
            raise RuntimeError("A database file reference is missing from the backup")
        restored = versions[original]
        if result.get("sha256") != restored["sha256"] or result.get("size") != restored["size"]:
            raise RuntimeError("Database file metadata differs from the restored object")
        result.update(bucket=target_bucket, versionId=restored["versionId"])
    return result


def check(path):
    manifest = verify(path)
    suffix = uuid.uuid4().hex[:12]
    source = manifest["database"]
    database_name = "restore_check_" + suffix
    bucket_name = "restore-check-" + suffix
    restore = shutil.which("mongorestore") or r"C:\MongoDB\DatabaseTools\mongodb-database-tools-windows-x86_64-100.20.1\bin\mongorestore.exe"
    mongo = MongoClient(os.getenv("MONGO_URI", "mongodb://127.0.0.1:27017"), tz_aware=True)
    storage, _ = connection()
    objects = {}
    try:
        with ZipFile(path) as archive:
            result = subprocess.run([restore, "--uri", os.getenv("MONGO_URI", "mongodb://127.0.0.1:27017"),
                                     "--archive", "--gzip", "--nsFrom", source + ".*",
                                     "--nsTo", database_name + ".*"], input=archive.read("mongodb.archive.gz"),
                                    capture_output=True)
            if result.returncode:
                raise RuntimeError("MongoDB restore failed: " + result.stderr.decode(errors="replace")[-1000:])
            counts = {name: mongo[database_name][name].count_documents({})
                      for name in mongo[database_name].list_collection_names()}
            for name, expected in manifest.get("collections", {}).items():
                if counts.get(name, 0) != expected:
                    raise RuntimeError("Restored collection count differs: " + name)
            storage.make_bucket(bucket_name, object_lock=True)
            storage.set_bucket_versioning(bucket_name, VersioningConfig(ENABLED))
            # MinIO lists newest versions first. Replay oldest first per key.
            for entry in reversed(manifest["objects"]):
                key = entry["key"]
                if entry.get("isDeleteMarker"):
                    storage.remove_object(bucket_name, key)
                    continue
                size = archive.getinfo(entry["path"]).file_size
                with archive.open(entry["path"]) as stream:
                    restored = storage.put_object(bucket_name, key, stream, size,
                                                  content_type=entry.get("contentType") or "application/octet-stream",
                                                  legal_hold=entry.get("legalHold", False))
                response = storage.get_object(bucket_name, key, version_id=restored.version_id)
                try:
                    checksum = hashlib.sha256()
                    for chunk in iter(lambda: response.read(1024 * 1024), b""):
                        checksum.update(chunk)
                    if checksum.hexdigest() != entry["sha256"]:
                        raise RuntimeError("Restored object checksum mismatch")
                finally:
                    response.close()
                    response.release_conn()
                if entry.get("legalHold") and not storage.is_object_legal_hold_enabled(bucket_name, key, version_id=restored.version_id):
                    raise RuntimeError("Restored object legal hold was not preserved")
                objects[(key, entry["versionId"])] = {"versionId": restored.version_id,
                                                       "sha256": entry["sha256"], "size": size}
            for name in mongo[database_name].list_collection_names():
                collection = mongo[database_name][name]
                for document in collection.find({}):
                    mapped = remap_references(document, manifest["bucket"], bucket_name, objects)
                    if mapped != document:
                        collection.replace_one({"_id": document["_id"]}, mapped)
        return counts, len(objects)
    finally:
        try:
            if storage.bucket_exists(bucket_name):
                for item in storage.list_objects(bucket_name, recursive=True, include_version=True):
                    if not item.is_delete_marker and storage.is_object_legal_hold_enabled(bucket_name, item.object_name, version_id=item.version_id):
                        storage.disable_object_legal_hold(bucket_name, item.object_name, version_id=item.version_id)
                    storage.remove_object(bucket_name, item.object_name, version_id=item.version_id)
                storage.remove_bucket(bucket_name)
        finally:
            mongo.drop_database(database_name)
            mongo.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    counts, objects = check(args.archive)
    print("Restore verified. Collections:", counts, "Objects:", objects)
