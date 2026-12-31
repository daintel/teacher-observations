import asyncio
import logging
from datetime import datetime, timezone

from bson import ObjectId
from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError, PyMongoError

logger = logging.getLogger("uvicorn.error")
OUTBOX_COLLECTIONS = ("users", "observations", "academic_periods", "reports", "departments", "catalog_entries", "system_settings", "templates")


def audit_event(request, actor, action, object_type, object_id, details=None, *, at=None, ip=None):
    return {"_id": ObjectId(), "actorId": actor["_id"], "actorName": actor.get("fullName", ""),
            "at": at or datetime.now(timezone.utc),
            "ip": request.client.host if request is not None and request.client else ip,
            "objectType": object_type, "objectId": object_id, "action": action,
            "details": details or {}, "isDemo": bool(actor.get("isDemo", False))}


def append_event(database, event):
    try:
        database.audit_logs.insert_one(event)
    except DuplicateKeyError:
        # Every event has a stable immutable ID; retrying an outbox insert is idempotent.
        pass


def flush_audit(database, collection, object_id, *events):
    for event in events:
        try:
            append_event(database, event)
            database[collection].update_one({"_id": object_id},
                                            {"$pull": {"auditOutbox": {"_id": event["_id"]}}})
        except PyMongoError:
            logger.warning("Audit outbox remains pending; recovery will retry.")


def record_audit(request, actor, action, object_type, object_id, details=None):
    event = audit_event(request, actor, action, object_type, object_id, details)
    try:
        append_event(request.app.state.database, event)
    except PyMongoError as error:
        raise HTTPException(503, "Журнал действий временно недоступен.") from error


def audit_indexes(database):
    database.audit_logs.create_index([("isDemo", 1), ("at", -1)])
    database.audit_logs.create_index([("isDemo", 1), ("actorId", 1), ("at", -1)])
    database.audit_logs.create_index([("isDemo", 1), ("action", 1), ("at", -1)])


def recover_audit(database, is_demo):
    for collection in OUTBOX_COLLECTIONS:
        for document in database[collection].find({"isDemo": is_demo, "auditOutbox.0": {"$exists": True}},
                                                   {"auditOutbox": 1}):
            flush_audit(database, collection, document["_id"], *document.get("auditOutbox", []))


async def audit_worker(database, is_demo, stop):
    while not stop.is_set():
        try:
            await asyncio.to_thread(recover_audit, database, is_demo)
        except PyMongoError:
            logger.exception("Audit recovery failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=10)
        except TimeoutError:
            pass
