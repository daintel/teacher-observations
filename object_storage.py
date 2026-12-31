import hashlib
import io
import json
import logging
import os
from functools import lru_cache
from pathlib import Path

from fastapi import HTTPException
from minio import Minio
from minio.commonconfig import ENABLED
from minio.error import S3Error
from minio.versioningconfig import VersioningConfig
from urllib3 import PoolManager, Timeout

logger = logging.getLogger("uvicorn.error")
LOCAL_CONFIG = (Path(__file__).resolve().parent / ".." / ".." / "work" / "minio-config.json").resolve()
CONTENT_TYPES = {"pdf": "application/pdf", "cms": "application/pkcs7-mime",
                 "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


def configuration():
    if os.getenv("MINIO_ENDPOINT"):
        return (os.environ["MINIO_ENDPOINT"], os.getenv("MINIO_ACCESS_KEY"), os.getenv("MINIO_SECRET_KEY"),
                os.getenv("MINIO_BUCKET", "teacher-observations"), os.getenv("MINIO_SECURE", "true").lower() == "true")
    if LOCAL_CONFIG.is_file():
        data = json.loads(LOCAL_CONFIG.read_text(encoding="utf-8-sig"))
        return data["endpoint"], data["accessKey"], data["secretKey"], data["bucket"], data["secure"]
    raise HTTPException(503, "Объектное хранилище не настроено.")


@lru_cache(maxsize=4)
def client_for(endpoint, access_key, secret_key, secure):
    if not access_key or not secret_key:
        raise HTTPException(503, "Объектное хранилище не настроено.")
    return Minio(endpoint, access_key=access_key, secret_key=secret_key, secure=secure,
                 http_client=PoolManager(timeout=Timeout(connect=3, read=25), retries=False))


def connection():
    endpoint, access_key, secret_key, bucket, secure = configuration()
    return client_for(endpoint, access_key, secret_key, secure), bucket


def initialize_bucket():
    client, bucket = connection()
    if not client.bucket_exists(bucket):
        try:
            client.make_bucket(bucket, object_lock=True)
        except S3Error as error:
            if error.code not in ("BucketAlreadyOwnedByYou", "BucketAlreadyExists"):
                raise
    if client.get_bucket_versioning(bucket).status != ENABLED:
        client.set_bucket_versioning(bucket, VersioningConfig(ENABLED))
    return bucket


def sha256(content):
    return hashlib.sha256(content).hexdigest()


def read_object(reference, expected=None):
    try:
        client, _ = connection()
        response = client.get_object(reference["bucket"], reference["key"], version_id=reference["versionId"])
        try:
            content = response.read()
        finally:
            response.close()
            response.release_conn()
    except HTTPException:
        raise
    except Exception:
        logger.exception("Object storage read failed")
        raise HTTPException(503, "Объектное хранилище временно недоступно.") from None
    digest = sha256(content)
    if digest != reference["sha256"] or (expected and digest != expected) or len(content) != reference["size"]:
        raise HTTPException(409, "Нарушена целостность файла в хранилище.")
    return content


def store_object(database, document, category, kind, content, *, immutable=False):
    digest = sha256(content)
    mode = "demo" if document.get("isDemo") else "corporate"
    key = f"{database.name}/{mode}/{category}/{document['_id']}/{digest}.{kind}"
    content_type = CONTENT_TYPES[kind]
    try:
        client, bucket = connection()
        if client.get_bucket_versioning(bucket).status != ENABLED:
            raise RuntimeError("Object bucket versioning is required")
        try:
            existing = client.stat_object(bucket, key)
        except S3Error as error:
            if error.code not in ("NoSuchKey", "NoSuchObject", "NotFound"):
                raise
            existing = None
        if existing and existing.version_id and existing.version_id != "null":
            reference = {"bucket": bucket, "key": key, "versionId": existing.version_id, "sha256": digest,
                         "size": len(content), "contentType": content_type}
            read_object(reference, digest)
            if immutable and not client.is_object_legal_hold_enabled(bucket, key, version_id=existing.version_id):
                client.enable_object_legal_hold(bucket, key, version_id=existing.version_id)
            return reference
        # All writes are versioned. A reference always identifies the exact stored version.
        result = client.put_object(bucket, key, io.BytesIO(content), len(content), content_type=content_type,
                                   metadata={"sha256": digest}, legal_hold=immutable)
        if not result.version_id or result.version_id == "null":
            raise RuntimeError("Object bucket versioning is required")
        reference = {"bucket": bucket, "key": key, "versionId": result.version_id, "sha256": digest,
                     "size": len(content), "contentType": content_type}
        read_object(reference, digest)
        return reference
    except HTTPException:
        raise
    except Exception:
        logger.exception("Object storage write failed")
        raise HTTPException(503, "Объектное хранилище временно недоступно.") from None


def read_file(document, references, kind, legacy, expected=None):
    reference = document.get(references, {}).get(kind)
    if reference:
        return read_object(reference, expected)
    if document.get(legacy) is None:
        raise HTTPException(409, "Файл отсутствует.")
    content = bytes(document[legacy])
    if expected and sha256(content) != expected:
        raise HTTPException(409, "Нарушена целостность файла в хранилище.")
    return content


def storage_status():
    try:
        client, bucket = connection()
        if client.bucket_exists(bucket) and client.get_bucket_versioning(bucket).status == ENABLED:
            return "ok"
        return "not_ready"
    except Exception:
        return "unavailable"
