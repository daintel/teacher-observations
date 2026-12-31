import re
from datetime import date, datetime, time, timedelta, timezone

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder

from auth_api import LOCAL, require_admin

router = APIRouter(prefix="/api/admin/audit", tags=["Audit log"])


@router.get("/filters")
def filters(request: Request):
    require_admin(request)
    database = request.app.state.database
    actors = list(database.users.find({"isDemo": LOCAL}, {"fullName": 1, "email": 1}).sort("fullName", 1))
    query = {"isDemo": LOCAL}
    return jsonable_encoder({"actors": actors, "actions": sorted(database.audit_logs.distinct("action", query)),
                             "objectTypes": sorted(database.audit_logs.distinct("objectType", query))},
                            custom_encoder={ObjectId: str})


@router.get("")
def audit_log(request: Request, actorId: str | None = Query(None, pattern=r"^[0-9a-fA-F]{24}$"),
              action: str | None = Query(None, max_length=80), objectType: str | None = Query(None, max_length=80),
              fromDate: date | None = None, toDate: date | None = None, search: str | None = Query(None, max_length=100),
              limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
    require_admin(request)
    database = request.app.state.database
    query = {"isDemo": LOCAL}
    if actorId:
        query["actorId"] = ObjectId(actorId)
    if action:
        query["action"] = action
    if objectType:
        query["objectType"] = objectType
    if fromDate and toDate and fromDate > toDate:
        raise HTTPException(422, "Дата окончания должна быть не раньше даты начала.")
    dates = {}
    if fromDate:
        dates["$gte"] = datetime.combine(fromDate, time.min, tzinfo=timezone.utc)
    if toDate:
        dates["$lte"] = datetime.combine(toDate, time.max, tzinfo=timezone.utc)
    if dates:
        query["at"] = dates
    if search and search.strip():
        regex = re.escape(search.strip())
        matching_actors = database.users.find({"isDemo": LOCAL, "$or": [
            {"fullName": {"$regex": regex, "$options": "i"}}, {"email": {"$regex": regex, "$options": "i"}}]}, {"_id": 1})
        matches = [{"actorId": {"$in": [user["_id"] for user in matching_actors]}}]
        matches += [{field: {"$regex": regex, "$options": "i"}} for field in (
            "actorName", "action", "objectType", "ip", "details.number")]
        if ObjectId.is_valid(search):
            matches.extend([{"objectId": ObjectId(search)}, {"_id": ObjectId(search)}])
        query["$or"] = matches
    items = list(database.audit_logs.find(query).sort([("at", -1), ("_id", -1)]).skip(offset).limit(limit))
    names = {user["_id"]: user["fullName"] for user in database.users.find(
        {"_id": {"$in": list({item["actorId"] for item in items if item.get("actorId")})}, "isDemo": LOCAL},
        {"fullName": 1})}
    for item in items:
        if not item.get("actorName"):
            item["actorName"] = names.get(item.get("actorId"), "—")
    return jsonable_encoder({"items": items, "total": database.audit_logs.count_documents(query)},
                            custom_encoder={ObjectId: str})
