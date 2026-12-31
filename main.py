import asyncio
import os
from base64 import b64encode
from contextlib import asynccontextmanager
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from typing import Literal

from bson import Binary, ObjectId
from fastapi import FastAPI, HTTPException, Request, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
from collections import defaultdict, deque
from threading import Lock
from time import monotonic
from pymongo import MongoClient, ReturnDocument
from pymongo.errors import PyMongoError

from observation_models import CmsFileInspectionRequest, Language, ObjectIdString, ObservationCreate, ObservationUpdate, SigningInspectionRequest, SigningTestRequest, WorkflowRequest, normalize_choice_values, normalize_observation_choices
from observation_pdf import render_pdf
from signing_test import inspect_cms
from nca_sdk import public_test_chain, test_sdk_available
from admin_api import router as admin_router
from admin_manage import router as management_router, ensure_period_indexes
from directories_api import router as directories_router, ensure_indexes as ensure_directory_indexes
from settings_data import current_template, system_settings, template_scope
from object_storage import storage_status
from auth_api import BASE_URL, LOCAL, install, demo_user, workspace_user, require_teacher, observation_filter, read_observation, admin_scope
from profile_api import router as profile_router, seed_schools
from approval_api import public_observation, register_approval
from notification_api import router as notification_router, indexes as notification_indexes, notification_worker, notify_after_change
from report_api import router as report_router, report_indexes, report_worker
from document_exports import router as document_exports_router
from audit import audit_event, flush_audit, record_audit, audit_indexes, audit_worker
from audit_api import router as audit_router
from teacher_directory import directory


MONGO_URI = os.getenv("MONGO_URI", "mongodb://127.0.0.1:27017")
DATABASE_NAME = os.getenv("MONGO_DATABASE", "teacher_observations")


@asynccontextmanager
async def lifespan(app: FastAPI):
    client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=3000, tz_aware=True)
    try:
        client.admin.command("ping")
        app.state.database = client[DATABASE_NAME]
        if not LOCAL:
            seed_schools(app.state.database)
        notification_indexes(app.state.database)
        ensure_period_indexes(app.state.database)
        ensure_directory_indexes(app.state.database)
        report_indexes(app.state.database)
        audit_indexes(app.state.database)
        stop_workers = asyncio.Event()
        workers = [asyncio.create_task(notification_worker(app.state.database, stop_workers)),
                   asyncio.create_task(report_worker(app.state.database, stop_workers)),
                   asyncio.create_task(audit_worker(app.state.database, LOCAL, stop_workers))]
        try:
            yield
        finally:
            stop_workers.set()
            await asyncio.gather(*workers)
    finally:
        client.close()


app = FastAPI(
    title="Teacher Observations API",
    description="Учебный API системы учёта взаимопосещений преподавателей.",
    version="0.4.0",
    lifespan=lifespan,
)


_request_times = defaultdict(deque)
_request_lock = Lock()


async def security_headers(request, call_next):
    if request.url.path.startswith(("/auth/", "/api/")):
        key = (request.client.host if request.client else "unknown", request.url.path.startswith("/auth/"))
        now = monotonic()
        limit = 30 if key[1] else 300
        with _request_lock:
            recent = _request_times[key]
            while recent and now - recent[0] > 60:
                recent.popleft()
            if len(recent) >= limit:
                return JSONResponse({"detail": "Слишком много запросов. Повторите через минуту."}, status_code=429,
                                    headers={"Retry-After": "60"})
            recent.append(now)
    if request.method in {"POST", "PUT", "PATCH", "DELETE"} and request.url.path.startswith("/api/"):
        origin = request.headers.get("origin")
        if origin and origin != BASE_URL:
            return JSONResponse({"detail": "Invalid request origin"}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self' ws://127.0.0.1:13579 wss://127.0.0.1:13579; object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
    if request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


app.add_middleware(BaseHTTPMiddleware, dispatch=security_headers)


def encode(document):
    return jsonable_encoder(document, custom_encoder={ObjectId: str})


@app.get("/", tags=["System"])
def home():
    return {"service": "teacher_observations", "docs": "/docs"}


@app.get("/health", tags=["System"])
def health(request: Request):
    try:
        request.app.state.database.command("ping")
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="MongoDB is unavailable") from error
    return {"status": "ok", "database": DATABASE_NAME}


@app.get("/health/storage", tags=["System"])
def health_storage():
    status = storage_status()
    if status != "ok":
        raise HTTPException(503, "Объектное хранилище временно недоступно.")
    return {"status": status, "storage": "S3"}


@app.get("/api/teachers", tags=["Demo data"])
@app.get("/api/demo/teachers", tags=["Demo data"])
def list_teachers(request: Request, search: str = Query("", max_length=120),
                  schoolId: ObjectIdString | None = None, departmentId: ObjectIdString | None = None,
                  academicPeriodId: ObjectIdString | None = None):
    workspace_user(request)
    return encode(directory(request.app.state.database, LOCAL, search=search, school_id=schoolId,
                            department_id=departmentId, period_id=academicPeriodId))


@app.get("/api/departments", tags=["Demo data"])
@app.get("/api/demo/departments", tags=["Demo data"])
def list_departments(request: Request):
    workspace_user(request)
    departments = request.app.state.database.departments.find({"isDemo": LOCAL}, {"auditOutbox": 0}).sort("code", 1)
    return encode(list(departments))


@app.get("/api/academic-periods", tags=["Demo data"])
@app.get("/api/demo/academic-periods", tags=["Demo data"])
def list_academic_periods(request: Request):
    workspace_user(request)
    periods = request.app.state.database.academic_periods.find({"isDemo": LOCAL}, {"auditOutbox": 0}).sort("startDate", -1)
    return encode(list(periods))


@app.get("/api/templates", tags=["Templates"])
def list_templates(request: Request):
    workspace_user(request)
    templates = request.app.state.database.templates.find({**template_scope(LOCAL), "status": {"$in": ["published", "archived"]}}, {"auditOutbox": 0}).sort("version", -1)
    return encode(list(templates))


@app.get("/api/observations", tags=["Demo data"])
@app.get("/api/demo/observations", tags=["Demo data"])
def list_observations(request: Request):
    database = request.app.state.database
    observations = database.observations.aggregate([
        {"$match": {"isDemo": LOCAL, **observation_filter(request)}},
        {"$project": {"signedPdf": 0, "signedCms": 0, "signedFiles": 0, "verificationToken": 0, "auditOutbox": 0}},
        {"$sort": {"createdAt": -1}},
        {
            "$lookup": {
                "from": "users",
                "localField": "observerId",
                "foreignField": "_id",
                "as": "observer",
                "pipeline": [
                    {"$match": {"isDemo": LOCAL}},
                    {"$project": {"fullName": 1, "position": 1}},
                ],
            }
        },
        {
            "$lookup": {
                "from": "users",
                "localField": "observedTeacherId",
                "foreignField": "_id",
                "as": "observedTeacher",
                "pipeline": [
                    {"$match": {"isDemo": LOCAL}},
                    {"$project": {"fullName": 1, "position": 1}},
                ],
            }
        },
        {
            "$set": {
                "observer": {"$arrayElemAt": ["$observer", 0]},
                "observedTeacher": {"$arrayElemAt": ["$observedTeacher", 0]},
            }
        },
    ])
    return encode([public_observation(item) for item in observations])


EDITABLE_STATUSES = {"draft", "returned", "recalled"}
NESTED_FIELDS = {"students", "lessonTime", "scores"}


def normalize_changes(changes: dict) -> dict:
    result = dict(changes)
    for field in ("observerId", "observedTeacherId", "academicPeriodId", "templateId"):
        if result.get(field) is not None:
            result[field] = ObjectId(result[field])
    if result.get("observationDate") is not None:
        result["observationDate"] = datetime.combine(result["observationDate"], time.min, tzinfo=timezone.utc)
    for field in ("activities", "practiceElements"):
        if field in result:
            result[field] = normalize_choice_values(result[field])
    return result


def merge_draft_fields(current: dict, changes: dict) -> dict:
    # Old drafts may contain the empty checkbox placeholder written by the UI.
    draft = normalize_observation_choices(current)
    for field, value in changes.items():
        if field in ("language", "observedTeacherId") and value is None:
            raise HTTPException(status_code=422, detail=f"{field} is required")
        if value is None:
            draft.pop(field, None)
        elif field in NESTED_FIELDS:
            nested = dict(draft.get(field, {}))
            for key, item in value.items():
                if item is None:
                    nested.pop(key, None)
                else:
                    nested[key] = item
            draft[field] = nested
        else:
            draft[field] = value
    return draft


def prepare_draft_update(current: dict, changes: dict) -> tuple[dict, set[str]]:
    """Merge autosave fields and include legacy checkbox cleanup in the write."""
    normalized_current = normalize_observation_choices(current)
    cleanup_fields = {
        field for field in ("activities", "practiceElements")
        if current.get(field) != normalized_current.get(field)
    }
    draft = merge_draft_fields(normalized_current, changes)
    return draft, set(changes) | cleanup_fields


def validate_draft(database, draft: dict, *, creating: bool):
    if draft["observerId"] == draft["observedTeacherId"]:
        raise HTTPException(status_code=422, detail="A teacher cannot observe their own lesson")

    match = {
        "_id": {"$in": [draft["observerId"], draft["observedTeacherId"]]},
        "isDemo": LOCAL,
        "isActive": True,
        "roles": "teacher",
    }
    if not LOCAL:
        match["profileComplete"] = True
    teachers = database.users.count_documents(match)
    if teachers != 2:
        raise HTTPException(status_code=422, detail="Select two active teachers with completed profiles")

    period = database.academic_periods.find_one({"_id": draft["academicPeriodId"], "isDemo": LOCAL})
    if period is None:
        raise HTTPException(status_code=422, detail="Academic period was not found")

    template_statuses = ["published"] if creating else ["published", "archived"]
    template = database.templates.find_one({**template_scope(LOCAL), "_id": draft["templateId"], "status": {"$in": template_statuses}})
    if template is None or draft["language"] not in template["languages"]:
        raise HTTPException(status_code=422, detail="Template or template language is unavailable")
    if creating and template["_id"] != current_template(database, LOCAL)["_id"]:
        raise HTTPException(409, "Версия шаблона изменилась. Обновите список.")

    if "observationDate" in draft:
        observation_date = draft["observationDate"].date()
        if observation_date > date.today() or not period["startDate"].date() <= observation_date <= period["endDate"].date():
            raise HTTPException(status_code=422, detail="Observation date must fall within the academic period and cannot be in the future")

    students = draft.get("students", {})
    if "enrolled" in students and "present" in students and students["present"] > students["enrolled"]:
        raise HTTPException(status_code=422, detail="Present students cannot exceed enrolled students")

    lesson_time = draft.get("lessonTime", {})
    if "start" in lesson_time and "end" in lesson_time and lesson_time["end"] <= lesson_time["start"]:
        raise HTTPException(status_code=422, detail="Lesson end time must be later than start time")

    for field in ("activities", "practiceElements"):
        selected = draft.get(field, [])
        if len(selected) != len(set(selected)):
            raise HTTPException(status_code=422, detail=f"Duplicate values are not allowed in {field}")
    return template


def find_observation(database, observation_id: str) -> dict:
    document = database.observations.find_one({"_id": ObjectId(observation_id), "isDemo": LOCAL})
    if document is None:
        raise HTTPException(status_code=404, detail="Observation was not found")
    return document


@app.get("/api/observations/{observation_id}", tags=["Drafts"])
@app.get("/api/demo/observations/{observation_id}", tags=["Drafts"])
def get_observation(request: Request, observation_id: ObjectIdString):
    document = find_observation(request.app.state.database, observation_id)
    read_observation(request, document)
    return encode(public_observation(document))


@app.post("/api/observations", status_code=201, tags=["Drafts"])
@app.post("/api/demo/observations", status_code=201, tags=["Drafts"])
def create_observation(request: Request, payload: ObservationCreate):
    user = require_teacher(request, ObjectId(payload.observerId))
    database = request.app.state.database
    observation_id = ObjectId()
    now = datetime.now(timezone.utc)
    draft = merge_draft_fields({
        "_id": observation_id,
        "number": f"OBS-{'DEMO-' if LOCAL else ''}{observation_id}",
        "language": payload.language,
        "status": "draft",
        "isDemo": LOCAL,
        "revision": 1,
        "createdAt": now,
        "updatedAt": now,
    }, normalize_changes(payload.model_dump(exclude_unset=True)))
    validate_draft(database, draft, creating=True)
    draft["statusHistory"] = [{"action": "create", "fromStatus": None, "toStatus": "draft", "actorId": draft["observerId"], "at": now, "mode": "demo" if LOCAL else "corporate"}]
    event = audit_event(request, user, "create_observation", "observation", observation_id,
                        {"number": draft["number"], "language": draft["language"]}, at=now)
    draft["auditOutbox"] = [event]
    database.observations.insert_one(draft)
    flush_audit(database, "observations", observation_id, event)
    return encode(public_observation(draft))


@app.patch("/api/observations/{observation_id}", tags=["Drafts"])
@app.patch("/api/demo/observations/{observation_id}", tags=["Drafts"])
def update_observation(request: Request, observation_id: ObjectIdString, payload: ObservationUpdate):
    database = request.app.state.database
    current = find_observation(database, observation_id)
    user = require_teacher(request, current["observerId"])
    if current["status"] not in EDITABLE_STATUSES:
        raise HTTPException(status_code=409, detail="This observation cannot be edited in its current status")

    changes = normalize_changes(payload.model_dump(exclude_unset=True))
    normalized_current = normalize_observation_choices(current)
    cleanup_fields = {
        field for field in ("activities", "practiceElements")
        if current.get(field) != normalized_current.get(field)
    }
    if not changes and not cleanup_fields:
        return encode(public_observation(current))
    draft, fields_to_write = prepare_draft_update(current, changes)
    validate_draft(database, draft, creating=False)

    fields_to_set = {field: draft[field] for field in fields_to_write if field in draft}
    fields_to_unset = {field: "" for field in fields_to_write if field not in draft}
    fields_to_set["updatedAt"] = datetime.now(timezone.utc)
    event = audit_event(request, user, "update_observation", "observation", current["_id"],
                        {"number": current["number"], "fields": sorted(fields_to_write)})
    update = {"$set": fields_to_set, "$inc": {"revision": 1}, "$push": {"auditOutbox": event}}
    if fields_to_unset:
        update["$unset"] = fields_to_unset

    revision = current["revision"] if "revision" in current else {"$exists": False}
    saved = database.observations.find_one_and_update({
        "_id": current["_id"],
        "isDemo": LOCAL,
        "status": current["status"],
        "revision": revision,
    }, update, return_document=ReturnDocument.AFTER)
    if saved is None:
        raise HTTPException(status_code=409, detail="The observation has changed. Reload it and try again")
    flush_audit(database, "observations", current["_id"], event)
    return encode(public_observation(saved))


@app.delete("/api/observations/{observation_id}", status_code=204, tags=["Drafts"])
def delete_recalled(request: Request, observation_id: ObjectIdString):
    database = request.app.state.database
    document = find_observation(database, observation_id)
    actor = require_teacher(request, document["observerId"])
    if document["status"] != "recalled":
        raise HTTPException(409, "Удалить можно только отозванный лист.")
    event = audit_event(request, actor, "delete_observation", "observation", document["_id"],
                        {"number": document["number"]})
    revision = document["revision"] if "revision" in document else {"$exists": False}
    result = database.observations.delete_one({"_id": document["_id"], "isDemo": LOCAL,
                                               "status": "recalled", "revision": revision})
    if not result.deleted_count:
        raise HTTPException(409, "Лист изменился. Обновите страницу.")
    from audit import append_event
    append_event(database, event)
    return Response(status_code=204)


def validate_submission(database, document: dict):
    template = validate_draft(database, document, creating=False)
    missing = []
    for section in template["sections"]:
        for field in section["fields"]:
            code, kind = field["code"], field["type"]
            value = document.get(code)
            if kind == "score":
                valid = document.get("scores", {}).get(code) in range(4)
            elif kind == "attendance":
                valid = all((value or {}).get(key) is not None for key in ("enrolled", "present"))
            elif kind == "time_interval":
                valid = all((value or {}).get(key) for key in ("start", "end"))
            elif kind == "text_list":
                valid = any(entry.strip() for entry in (value or []))
            elif isinstance(value, str):
                valid = bool(value.strip())
            else:
                valid = value is not None
            if field["required"] and not valid:
                missing.append(field["label"]["RU"])
            if field.get("otherTextField") and (value == "other" or isinstance(value, list) and "other" in value):
                if not document.get(field["otherTextField"], "").strip():
                    missing.append(f"{field['label']['RU']} (Иное)")
    if missing:
        raise HTTPException(status_code=422, detail={"message": "Complete required fields before sending", "fields": missing})


def business_days_after(moment: datetime, days: int = 5) -> datetime:
    result = moment
    while days:
        result += timedelta(days=1)
        if result.weekday() < 5:
            days -= 1
    return result


@app.post("/api/demo/observations/{observation_id}/workflow/{action}", tags=["Demo workflow"])
def workflow(request: Request, observation_id: ObjectIdString,
             action: Literal["submit", "confirm", "return", "recall"], payload: WorkflowRequest):
    demo_user(request)
    database = request.app.state.database
    document = find_observation(database, observation_id)
    actor = ObjectId(payload.actorId)
    user = require_teacher(request, actor)
    allowed_actor = document["observerId"] if action in {"submit", "recall"} else document["observedTeacherId"]
    if actor != allowed_actor or database.users.find_one({"_id": actor, "isDemo": True, "isActive": True, "roles": "teacher"}) is None:
        raise HTTPException(status_code=403, detail="This teacher cannot perform the selected action")

    current_status = document["status"]
    if action == "submit":
        if current_status not in EDITABLE_STATUSES:
            raise HTTPException(status_code=409, detail="Only an editable draft can be submitted")
        validate_submission(database, document)
    elif current_status != "pending":
        raise HTTPException(status_code=409, detail="Only a pending observation can be processed")

    new_status = {"submit": "pending", "confirm": "confirmed", "return": "returned", "recall": "recalled"}[action]
    now = datetime.now(timezone.utc)
    comment = (payload.comment or "").strip()
    if action == "return" and not comment:
        raise HTTPException(status_code=422, detail="A return reason is required")

    fields = {"status": new_status, "updatedAt": now, "approvalMode": "demo"}
    clear = {}
    if action == "submit":
        fields.update({"submittedAt": now, "deadline": business_days_after(now, system_settings(database, LOCAL)["approvalDays"])})
        clear.update({"returnReason": "", "observedTeacherComment": "", "confirmedAt": ""})
    elif action == "confirm":
        fields.update({"confirmedAt": now, "observedTeacherComment": comment})
    elif action == "return":
        fields.update({"returnReason": comment, "deadline": None})
        clear.update({"confirmedAt": "", "observedTeacherComment": ""})
    else:
        fields["deadline"] = None
        clear.update({"confirmedAt": "", "observedTeacherComment": ""})

    event = {"eventId": ObjectId(), "action": action, "fromStatus": current_status, "toStatus": new_status, "actorId": actor, "at": now, "mode": "demo"}
    if comment and action in {"confirm", "return"}:
        event["comment"] = comment
    audit = audit_event(request, user, action, "observation", document["_id"],
                        {"number": document["number"], "fromStatus": current_status, "toStatus": new_status}, at=now)
    update = {"$set": fields, "$inc": {"revision": 1}, "$push": {"statusHistory": event, "auditOutbox": audit}}
    if clear:
        update["$unset"] = clear
    revision = document["revision"] if "revision" in document else {"$exists": False}
    result = database.observations.find_one_and_update({
        "_id": document["_id"], "isDemo": True, "status": current_status, "revision": revision,
    }, update, return_document=ReturnDocument.AFTER)
    if result is None:
        raise HTTPException(status_code=409, detail="The observation has changed. Reload it and try again")
    flush_audit(database, "observations", document["_id"], audit)
    notify_after_change(database, result, event)
    return encode(public_observation(result))


def document_pdf(database, document, output_language):
    template = database.templates.find_one({"_id": document["templateId"]})
    if template is None or output_language not in template["languages"]:
        raise HTTPException(status_code=404, detail="Template or template language was not found")
    observer = database.users.find_one({"_id": document["observerId"], "isDemo": True}, {"fullName": 1})
    teacher = database.users.find_one({"_id": document["observedTeacherId"], "isDemo": True}, {"fullName": 1})
    if observer is None or teacher is None:
        raise HTTPException(status_code=404, detail="A demo teacher was not found")
    return render_pdf(document, template, observer["fullName"], teacher["fullName"], output_language)


@app.get("/api/demo/observations/{observation_id}/pdf", tags=["Documents"])
def observation_pdf(request: Request, observation_id: ObjectIdString, language: Language | None = None):
    demo_user(request)
    database = request.app.state.database
    document = find_observation(database, observation_id)
    user = demo_user(request)
    if "teacher" in user["roles"]:
        read_observation(request, document)
    else:
        scope = admin_scope(request)
        teacher = database.users.find_one({"_id": document["observedTeacherId"]})
        department = database.departments.find_one({"_id": teacher.get("departmentId")}) if teacher else None
        if document["status"] != "confirmed" or (scope and (not department or (
            department["_id"] != user["departmentId"] and
            ("head_of_school" not in user["roles"] or department.get("parentId") != user["departmentId"])
        ))):
            raise HTTPException(403, "Observation access denied")
    output_language = language or document["language"]
    data = document_pdf(database, document, output_language)
    filename = f"{document['number']}-{output_language}.pdf"
    record_audit(request, user, "export_observation", "observation", document["_id"],
                 {"number": document["number"], "language": output_language, "format": "pdf"})
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.get("/api/signing/status", tags=["NCALayer"])
def signing_status():
    return {
        "ncalayerUrl": "wss://127.0.0.1:13579/",
        "testModeAvailable": True,
        "serverCertificateVerification": "test_sdk_ready" if test_sdk_available() else "sdk_required",
        "acceptedForApproval": False,
    }


@app.post("/api/demo/observations/{observation_id}/signing-test", status_code=201, tags=["NCALayer"])
def prepare_signing_test(request: Request, observation_id: ObjectIdString, payload: SigningTestRequest):
    demo_user(request)
    database = request.app.state.database
    document = find_observation(database, observation_id)
    actor = ObjectId(payload.actorId)
    user = require_teacher(request, actor)
    if actor not in (document["observerId"], document["observedTeacherId"]) or database.users.find_one({"_id": actor, "isDemo": True, "isActive": True, "roles": "teacher"}) is None:
        raise HTTPException(status_code=403, detail="This teacher cannot perform the selected action")
    validate_submission(database, document)
    language = document["language"]
    pdf = document_pdf(database, document, language)
    digest = sha256(pdf).hexdigest()
    now = datetime.now(timezone.utc)
    session_id = ObjectId()
    database.signing_tests.create_index("expiresAt", expireAfterSeconds=0)
    database.signing_tests.insert_one({
        "_id": session_id, "observationId": document["_id"], "actorId": actor,
        "documentRevision": document.get("revision"), "language": language, "pdf": Binary(pdf),
        "sha256": digest, "createdAt": now, "expiresAt": now + timedelta(minutes=30), "isDemo": True,
    })
    record_audit(request, user, "prepare_signing_test", "observation", document["_id"], {"number": document["number"]})
    return {
        "sessionId": str(session_id), "pdfBase64": b64encode(pdf).decode("ascii"), "sha256": digest,
        "filename": f"{document['number']}-{language}-test.pdf", "language": language,
        "expiresAt": (now + timedelta(minutes=30)).isoformat(), "mode": "demo",
        "certificateChain": public_test_chain(), "tsaUrl": "http://test.pki.gov.kz/tsp/" if test_sdk_available() else None,
    }


@app.post("/api/demo/signing-tests/{session_id}/inspect", tags=["NCALayer"])
def inspect_signing_test(request: Request, session_id: ObjectIdString, payload: SigningInspectionRequest):
    demo_user(request)
    user = require_teacher(request, ObjectId(payload.actorId))
    session = request.app.state.database.signing_tests.find_one({
        "_id": ObjectId(session_id), "actorId": ObjectId(payload.actorId), "isDemo": True,
        "expiresAt": {"$gt": datetime.now(timezone.utc)},
    })
    if session is None:
        raise HTTPException(status_code=404, detail="Signing test session is unavailable or expired")
    result = inspect_cms(payload.cmsBase64, bytes(session["pdf"]))
    record_audit(request, user, "verify_signing_test", "observation", session["observationId"],
                 {"verificationStatus": result["verificationStatus"]})
    return result


@app.post("/api/demo/signing/verify-file", tags=["NCALayer"])
def inspect_saved_cms(request: Request, payload: CmsFileInspectionRequest):
    user = demo_user(request)
    result = inspect_cms(payload.cmsBase64, expected_sha256=payload.expectedSha256)
    record_audit(request, user, "verify_cms_test", "signing_test", ObjectId(),
                 {"verificationStatus": result["verificationStatus"]})
    return result


install(app)
app.include_router(admin_router, prefix="/api/admin")
app.include_router(admin_router, prefix="/api/demo/admin", include_in_schema=False)
app.include_router(management_router)
app.include_router(directories_router)
app.include_router(profile_router)
app.include_router(notification_router)
app.include_router(report_router)
app.include_router(document_exports_router)
app.include_router(audit_router)
register_approval(app, validate_submission, business_days_after)

frontend = Path(__file__).parent / "frontend" / "dist"
if frontend.is_dir():
    app.mount("/app", StaticFiles(directory=frontend, html=True), name="frontend")
