from datetime import datetime, timezone
from typing import Literal

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from admin_manage import encode
from audit import audit_event, flush_audit
from auth_api import LOCAL, require_admin, workspace_user
from observation_models import ObjectIdString
from settings_data import current_template, system_settings, template_scope

router = APIRouter(tags=["Directories and settings"])


class Translation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    RU: str = Field(min_length=1, max_length=2000)
    KZ: str = Field(min_length=1, max_length=2000)
    EN: str = Field(min_length=1, max_length=2000)


class Entry(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    code: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
    name: Translation
    revision: int = Field(default=0, ge=0)


class Unit(Entry):
    type: Literal["school", "department"]
    parentId: ObjectIdString | None = None


class CatalogEntry(Entry):
    isActive: bool = True


def ensure_indexes(database):
    database.catalog_entries.create_index([("isDemo", 1), ("kind", 1), ("code", 1)], unique=True)
    database.system_settings.create_index("isDemo", unique=True)
    database.departments.create_index("code", unique=True)
    database.templates.create_index([("key", 1), ("version", 1)], unique=True)


def save_entry(request, collection, kind, fields, revision, identifier=None):
    actor = require_admin(request)
    database = request.app.state.database
    now = datetime.now(timezone.utc)
    if identifier:
        current = collection.find_one({"_id": ObjectId(identifier), "isDemo": LOCAL})
        if not current or ("kind" in fields and current.get("kind") != fields["kind"]):
            raise HTTPException(404, "Запись не найдена.")
        if current.get("revision", 0) != revision:
            raise HTTPException(409, "Запись изменена. Обновите список.")
        if kind == "department" and current["code"] != fields["code"]:
            raise HTTPException(422, "Код существующего подразделения нельзя менять.")
        if kind == "department" and (current["type"] != fields["type"] or current.get("parentId") != fields["parentId"]):
            raise HTTPException(422, "Нельзя менять тип или родительское подразделение существующей записи.")
        oid = current["_id"]
        event = audit_event(request, actor, "update_directory", kind, oid, fields, at=now)
        try:
            result = collection.find_one_and_update({"_id": oid, "revision": current.get("revision", {"$exists": False})},
                {"$set": {**fields, "updatedAt": now}, "$inc": {"revision": 1}, "$push": {"auditOutbox": event}},
                return_document=ReturnDocument.AFTER, projection={"auditOutbox": 0})
        except DuplicateKeyError as error:
            raise HTTPException(409, "Такой код уже существует.") from error
        if not result:
            raise HTTPException(409, "Запись изменена. Обновите список.")
    else:
        oid = ObjectId()
        result = {"_id": oid, **fields, "isDemo": LOCAL, "revision": 1, "createdAt": now, "updatedAt": now}
        event = audit_event(request, actor, "create_directory", kind, oid, fields, at=now)
        try:
            collection.insert_one({**result, "auditOutbox": [event]})
        except DuplicateKeyError as error:
            raise HTTPException(409, "Такой код уже существует.") from error
    flush_audit(database, collection.name, oid, event)
    return encode(result)


@router.get("/api/admin/directories/departments")
def units(request: Request):
    require_admin(request)
    return encode(list(request.app.state.database.departments.find({"isDemo": LOCAL}, {"auditOutbox": 0}).sort("code", 1)))


def save_unit(request, payload, identifier=None):
    require_admin(request)
    database = request.app.state.database
    parent = ObjectId(payload.parentId) if payload.parentId else None
    if (payload.type == "school" and parent) or (payload.type == "department" and not database.departments.find_one({"_id": parent, "type": "school", "isDemo": LOCAL})):
        raise HTTPException(422, "Для кафедры выберите школу.")
    fields = {"code": payload.code.upper(), "name": payload.name.model_dump(), "type": payload.type, "parentId": parent}
    return save_entry(request, database.departments, "department", fields, payload.revision, identifier)


@router.post("/api/admin/directories/departments", status_code=201)
def create_unit(request: Request, payload: Unit):
    return save_unit(request, payload)


@router.patch("/api/admin/directories/departments/{identifier}")
def update_unit(request: Request, identifier: ObjectIdString, payload: Unit):
    return save_unit(request, payload, identifier)


CatalogKind = Literal["discipline", "group"]


@router.get("/api/catalogs")
def available_catalogs(request: Request):
    workspace_user(request)
    return encode(list(request.app.state.database.catalog_entries.find({"isDemo": LOCAL, "isActive": True}, {"auditOutbox": 0}).sort("code", 1)))


@router.get("/api/admin/directories/catalogs")
def catalogs(request: Request):
    require_admin(request)
    return encode(list(request.app.state.database.catalog_entries.find({"isDemo": LOCAL}, {"auditOutbox": 0}).sort("code", 1)))


@router.post("/api/admin/directories/catalogs/{kind}", status_code=201)
def create_catalog(request: Request, kind: CatalogKind, payload: CatalogEntry):
    return save_entry(request, request.app.state.database.catalog_entries, kind,
                      {**payload.model_dump(exclude={"revision"}), "code": payload.code.upper(), "kind": kind}, payload.revision)


@router.patch("/api/admin/directories/catalogs/{kind}/{identifier}")
def update_catalog(request: Request, kind: CatalogKind, identifier: ObjectIdString, payload: CatalogEntry):
    return save_entry(request, request.app.state.database.catalog_entries, kind,
                      {**payload.model_dump(exclude={"revision"}), "code": payload.code.upper(), "kind": kind}, payload.revision, identifier)


class SettingsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approvalDays: int = Field(ge=1, le=60)
    emailDomains: list[str] = Field(min_length=1, max_length=30)
    revision: int = Field(ge=0)

    @field_validator("emailDomains")
    @classmethod
    def domains(cls, domains):
        import re
        values = [item.strip().lower().removeprefix("@") for item in domains]
        if any(not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", item) for item in values):
            raise ValueError("Invalid email domain")
        return list(dict.fromkeys(values))


@router.get("/api/admin/settings")
def settings(request: Request):
    require_admin(request)
    return system_settings(request.app.state.database, LOCAL)


@router.put("/api/admin/settings")
def update_settings(request: Request, payload: SettingsInput):
    actor = require_admin(request)
    database = request.app.state.database
    if actor["email"].lower().rpartition("@")[2] not in payload.emailDomains:
        raise HTTPException(422, "Сохраните домен своей учётной записи администратора.")
    existing = database.system_settings.find_one({"isDemo": LOCAL})
    if payload.revision != (existing or {}).get("revision", 0):
        raise HTTPException(409, "Запись изменена. Обновите список.")
    oid = existing["_id"] if existing else ObjectId()
    fields = payload.model_dump(exclude={"revision"})
    event = audit_event(request, actor, "update_settings", "settings", oid, fields)
    try:
        result = database.system_settings.update_one({"_id": oid, "revision": payload.revision},
            {"$set": {**fields, "isDemo": LOCAL}, "$inc": {"revision": 1}, "$push": {"auditOutbox": event}}, upsert=existing is None)
    except DuplicateKeyError as error:
        raise HTTPException(409, "Запись изменена. Обновите список.") from error
    if not result.matched_count and not result.upserted_id:
        raise HTTPException(409, "Запись изменена. Обновите список.")
    flush_audit(database, "system_settings", oid, event)
    return system_settings(database, LOCAL)


def translation_nodes(value, path=""):
    if isinstance(value, dict):
        if set(value) == {"RU", "KZ", "EN"} and all(isinstance(text, str) for text in value.values()):
            yield path, value
        else:
            for key, child in value.items():
                yield from translation_nodes(child, f"{path}/{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from translation_nodes(child, f"{path}/{index}")


@router.get("/api/admin/template-versions")
def template_versions(request: Request):
    require_admin(request)
    return encode(list(request.app.state.database.templates.find({**template_scope(LOCAL), "status": "published"}, {"auditOutbox": 0}).sort("version", -1)))


class TemplatePublication(BaseModel):
    model_config = ConfigDict(extra="forbid")
    baseId: ObjectIdString
    translations: dict[str, Translation]


@router.post("/api/admin/template-versions", status_code=201)
def publish_template(request: Request, payload: TemplatePublication):
    actor = require_admin(request)
    database = request.app.state.database
    base = current_template(database, LOCAL)
    if not base or str(base["_id"]) != payload.baseId:
        raise HTTPException(409, "Версия шаблона изменилась. Обновите список.")
    fields = {key: base[key] for key in ("title", "languages", "ratingScale", "sections")}
    nodes = dict(translation_nodes(fields))
    if set(payload.translations) != set(nodes):
        raise HTTPException(422, "Заполните все переводы шаблона.")
    for path, translation in payload.translations.items():
        nodes[path].update(translation.model_dump())
    now = datetime.now(timezone.utc)
    oid = ObjectId()
    document = {"_id": oid, **fields, "key": "classroom_observation_demo" if LOCAL else "classroom_observation_corporate",
                "version": base["version"] + 1, "status": "published", "isDemo": LOCAL, "createdAt": now, "updatedAt": now}
    event = audit_event(request, actor, "publish_template", "template", oid, {"version": document["version"], "baseId": base["_id"]})
    try:
        database.templates.insert_one({**document, "auditOutbox": [event]})
    except DuplicateKeyError as error:
        raise HTTPException(409, "Версия шаблона изменилась. Обновите список.") from error
    flush_audit(database, "templates", oid, event)
    return encode(document)
