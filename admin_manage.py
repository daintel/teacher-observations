from datetime import date, datetime, time, timezone
from typing import Literal

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict, Field
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from auth_api import LOCAL, require_admin
from audit import audit_event, flush_audit
from observation_models import ObjectIdString

router = APIRouter(prefix="/api/admin", tags=["Management"])
UserRole = Literal["teacher", "head_of_school", "head_of_department", "admin"]
USER_FIELDS = {"fullName": 1, "email": 1, "roles": 1, "isActive": 1, "profileComplete": 1,
               "position": 1, "departmentId": 1, "lastLoginAt": 1, "revision": 1}


def encode(document):
    return jsonable_encoder(document, custom_encoder={ObjectId: str})


def ensure_period_indexes(database):
    periods = database.academic_periods
    integer = {"bsonType": ["int", "long"]}
    validator = {"$and": [
        {"$jsonSchema": {"bsonType": "object",
                        "required": ["academicYear", "periodType", "periodNumber", "startDate", "endDate", "visitsRequired"],
                        "properties": {
                            "academicYear": {"bsonType": "string", "pattern": "^[0-9]{4}-[0-9]{4}$"},
                            "periodType": {"enum": ["semester", "trimester"]},
                            "periodNumber": {**integer, "minimum": 1, "maximum": 3},
                            "semester": {**integer, "minimum": 1, "maximum": 2},
                            "startDate": {"bsonType": "date"}, "endDate": {"bsonType": "date"},
                            "visitsRequired": {**integer, "minimum": 0},
                            "isDemo": {"bsonType": "bool"},
                            "createdAt": {"bsonType": "date"}, "updatedAt": {"bsonType": "date"},
                        }}},
        {"$expr": {"$and": [{"$lte": ["$startDate", "$endDate"]},
                            {"$or": [{"$eq": ["$periodType", "trimester"]}, {"$lte": ["$periodNumber", 2]}]}]}},
    ]}
    if "academic_periods" in database.list_collection_names():
        periods.update_many({"periodNumber": {"$exists": False}, "semester": {"$exists": True}},
                            [{"$set": {"periodType": {"$ifNull": ["$periodType", "semester"]}, "periodNumber": "$semester"}}])
        existing = database.command("listCollections", filter={"name": "academic_periods"})["cursor"]["firstBatch"][0]["options"]
        if existing.get("validator") != validator:
            database.command("collMod", "academic_periods", validator=validator, validationLevel="strict", validationAction="error")
    else:
        database.create_collection("academic_periods", validator=validator, validationLevel="strict", validationAction="error")
    periods.create_index([("isDemo", 1), ("academicYear", 1), ("periodType", 1), ("periodNumber", 1)],
                         unique=True, name="academic_period_by_type")
    old_keys = [[("academicYear", 1), ("semester", 1)],
                [("isDemo", 1), ("academicYear", 1), ("semester", 1)]]
    for index in periods.list_indexes():
        if index.get("unique") and list(index["key"].items()) in old_keys:
            periods.drop_index(index["name"])


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    roles: list[UserRole] = Field(min_length=1, max_length=4)
    isActive: bool
    departmentId: ObjectIdString | None = None
    revision: int = Field(ge=0)


@router.get("/users")
def users(request: Request):
    require_admin(request)
    rows = request.app.state.database.users.find({"isDemo": LOCAL}, USER_FIELDS).sort("fullName", 1)
    return encode(list(rows))


@router.patch("/users/{user_id}")
def update_user(request: Request, user_id: ObjectIdString, payload: UserUpdate):
    actor = require_admin(request)
    database = request.app.state.database
    current = database.users.find_one({"_id": ObjectId(user_id), "isDemo": LOCAL})
    if not current:
        raise HTTPException(404, "Пользователь не найден.")
    if len(set(payload.roles)) != len(payload.roles):
        raise HTTPException(422, "Роли не должны повторяться.")
    if current["_id"] == actor["_id"] and ("admin" not in payload.roles or not payload.isActive):
        raise HTTPException(422, "Нельзя отключить собственную учётную запись администратора или снять с себя роль администратора.")
    if payload.revision != current.get("revision", 0):
        raise HTTPException(409, "Данные пользователя изменились. Обновите список.")
    department = None
    if payload.departmentId:
        department = database.departments.find_one({"_id": ObjectId(payload.departmentId), "isDemo": LOCAL})
        if not department:
            raise HTTPException(422, "Выберите доступное подразделение.")
    if current.get("profileComplete") and department is None:
        raise HTTPException(422, "У заполненного профиля должно быть подразделение.")
    if "head_of_school" in payload.roles and (not department or department["type"] != "school"):
        raise HTTPException(422, "Для руководителя школы выберите школу.")
    if "head_of_department" in payload.roles and (not department or department["type"] != "department"):
        raise HTTPException(422, "Для заведующего кафедрой выберите кафедру.")
    changes = {"roles": payload.roles, "isActive": payload.isActive,
               "departmentId": department["_id"] if department else None,
               "updatedAt": datetime.now(timezone.utc)}
    revision = current["revision"] if "revision" in current else {"$exists": False}
    event = audit_event(request, actor, "update_user", "user", current["_id"],
                        {"previousRoles": current["roles"], "roles": payload.roles,
                         "isActive": payload.isActive, "departmentId": changes["departmentId"]})
    result = database.users.find_one_and_update(
        {"_id": current["_id"], "isDemo": LOCAL, "revision": revision},
        {"$set": changes, "$inc": {"revision": 1}, "$push": {"auditOutbox": event}},
        return_document=ReturnDocument.AFTER, projection=USER_FIELDS,
    )
    if result is None:
        raise HTTPException(409, "Данные пользователя изменились.")
    flush_audit(database, "users", current["_id"], event)
    return encode(result)


class PeriodInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    academicYear: str = Field(pattern=r"^[0-9]{4}-[0-9]{4}$")
    periodType: Literal["semester", "trimester"] = "semester"
    periodNumber: int | None = Field(default=None, ge=1, le=3)
    semester: int | None = Field(default=None, ge=1, le=2)
    startDate: date
    endDate: date
    visitsRequired: int = Field(ge=0, le=100)


class PeriodUpdate(PeriodInput):
    revision: int = Field(ge=0)


def period_fields(payload):
    start_year, end_year = map(int, payload.academicYear.split("-"))
    if end_year != start_year + 1:
        raise HTTPException(422, "Учебный год должен состоять из двух последовательных лет.")
    if payload.startDate > payload.endDate:
        raise HTTPException(422, "Дата окончания должна быть не раньше даты начала.")
    if not (start_year <= payload.startDate.year <= end_year and start_year <= payload.endDate.year <= end_year):
        raise HTTPException(422, "Даты должны попадать в выбранный учебный год.")
    number = payload.periodNumber if payload.periodNumber is not None else payload.semester
    maximum = 3 if payload.periodType == "trimester" else 2
    if number is None or number > maximum or (payload.semester is not None and
            (payload.periodType != "semester" or payload.semester != number)):
        raise HTTPException(422, "Выберите допустимый номер учебного периода.")
    fields = {"academicYear": payload.academicYear, "periodType": payload.periodType, "periodNumber": number,
              "startDate": datetime.combine(payload.startDate, time.min, tzinfo=timezone.utc),
              "endDate": datetime.combine(payload.endDate, time.min, tzinfo=timezone.utc),
              "visitsRequired": payload.visitsRequired}
    if payload.periodType == "semester":
        fields["semester"] = number
    return fields


@router.get("/periods")
def periods(request: Request):
    require_admin(request)
    return encode(list(request.app.state.database.academic_periods.find({"isDemo": LOCAL}, {"auditOutbox": 0}).sort("startDate", -1)))


@router.post("/periods", status_code=201)
def create_period(request: Request, payload: PeriodInput):
    actor = require_admin(request)
    database = request.app.state.database
    fields = period_fields(payload)
    now = datetime.now(timezone.utc)
    document = {"_id": ObjectId(), **fields, "isDemo": LOCAL, "revision": 1, "createdAt": now, "updatedAt": now}
    event = audit_event(request, actor, "create_period", "academic_period", document["_id"], fields, at=now)
    document["auditOutbox"] = [event]
    try:
        database.academic_periods.insert_one(document)
    except DuplicateKeyError as error:
        raise HTTPException(409, "Такой учебный период уже существует.") from error
    flush_audit(database, "academic_periods", document["_id"], event)
    return encode({key: value for key, value in document.items() if key != "auditOutbox"})


@router.patch("/periods/{period_id}")
def update_period(request: Request, period_id: ObjectIdString, payload: PeriodUpdate):
    actor = require_admin(request)
    database = request.app.state.database
    current = database.academic_periods.find_one({"_id": ObjectId(period_id), "isDemo": LOCAL})
    if not current:
        raise HTTPException(404, "Учебный период не найден.")
    if payload.revision != current.get("revision", 0):
        raise HTTPException(409, "Учебный период изменился. Обновите список.")
    fields = period_fields(payload)
    calendar_keys = ("academicYear", "periodType", "periodNumber", "startDate", "endDate")
    if any(fields[key] != current[key] for key in calendar_keys) and database.observations.find_one(
        {"academicPeriodId": current["_id"], "isDemo": LOCAL}, {"_id": 1}
    ):
        raise HTTPException(409, "Для периода с листами можно менять только норму посещений.")
    revision = current["revision"] if "revision" in current else {"$exists": False}
    event = audit_event(request, actor, "update_period", "academic_period", current["_id"], fields)
    update = {"$set": {**fields, "updatedAt": datetime.now(timezone.utc)}, "$inc": {"revision": 1},
              "$push": {"auditOutbox": event}}
    if fields["periodType"] == "trimester":
        update["$unset"] = {"semester": ""}
    try:
        result = database.academic_periods.find_one_and_update(
            {"_id": current["_id"], "isDemo": LOCAL, "revision": revision},
            update,
            return_document=ReturnDocument.AFTER,
        )
    except DuplicateKeyError as error:
        raise HTTPException(409, "Такой учебный период уже существует.") from error
    if result is None:
        raise HTTPException(409, "Учебный период изменился.")
    flush_audit(database, "academic_periods", current["_id"], event)
    return encode({key: value for key, value in result.items() if key != "auditOutbox"})
