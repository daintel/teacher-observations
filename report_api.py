import asyncio
import hashlib
import logging
from datetime import datetime, timedelta, timezone
from typing import Literal

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict
from pymongo import ReturnDocument

from audit import audit_event, flush_audit, record_audit
from auth_api import LOCAL, require_admin, workspace_user
from observation_models import Language, ObjectIdString
from report_documents import pdf_report, report_data, xlsx_report
from object_storage import read_file, store_object

logger = logging.getLogger("uvicorn.error")
router = APIRouter(prefix="/api/admin/reports", tags=["Reports"])
PRIVATE = {"pdf": 0, "xlsx": 0, "files": 0, "runToken": 0, "leaseUntil": 0, "notificationSent": 0, "auditOutbox": 0, "createdIP": 0}
REPORT_MESSAGES = {
    "RU": ("Отчёт готов", "Общий отчёт по взаимопосещениям сформирован."),
    "KZ": ("Есеп дайын", "Өзара сабаққа қатысу бойынша жалпы есеп қалыптастырылды."),
    "EN": ("Report ready", "The classroom observation report is ready."),
}


def now_utc():
    return datetime.now(timezone.utc)


def report_indexes(database):
    database.reports.create_index([("isDemo", 1), ("createdAt", -1)])
    database.reports.create_index([("isDemo", 1), ("status", 1), ("leaseUntil", 1)])
    database.reports.create_index([("isDemo", 1), ("parameters.departmentId", 1), ("createdAt", -1)])


def report_access(request):
    """Use current roles and hierarchy for every list, detail and file request."""
    user = workspace_user(request)
    query = {"isDemo": LOCAL}
    roles = user.get("roles", [])
    if "admin" in roles:
        return user, query
    if not any(role in roles for role in ("head_of_school", "head_of_department")):
        raise HTTPException(403, "Administration access denied")
    database = request.app.state.database
    unit = database.departments.find_one({"_id": user.get("departmentId"), "isDemo": LOCAL}, {"type": 1})
    if not unit:
        raise HTTPException(403, "Administration access denied")
    if "head_of_school" in roles and unit.get("type") == "school":
        allowed = [unit["_id"], *[child["_id"] for child in database.departments.find(
            {"parentId": unit["_id"], "type": "department", "isDemo": LOCAL}, {"_id": 1})]]
    elif "head_of_department" in roles and unit.get("type") == "department":
        allowed = [unit["_id"]]
    else:
        raise HTTPException(403, "Administration access denied")
    # None/missing scope denotes a university-wide report; leaders cannot read it.
    query["parameters.departmentId"] = {"$in": allowed}
    return user, query


class ReportInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    academicPeriodId: ObjectIdString
    departmentId: ObjectIdString | None = None
    language: Language = "RU"


def serialize(report):
    return jsonable_encoder({key: value for key, value in report.items() if key not in PRIVATE},
                            custom_encoder={ObjectId: str})


@router.post("", status_code=202)
def create_report(request: Request, payload: ReportInput):
    user = require_admin(request)
    database = request.app.state.database
    period = database.academic_periods.find_one({"_id": ObjectId(payload.academicPeriodId), "isDemo": LOCAL})
    if not period:
        raise HTTPException(422, "Учебный период не найден.")
    unit = None
    if payload.departmentId:
        unit = database.departments.find_one({"_id": ObjectId(payload.departmentId), "isDemo": LOCAL})
        if not unit:
            raise HTTPException(422, "Подразделение не найдено.")
    report = {
        "_id": ObjectId(), "isDemo": LOCAL, "createdAt": now_utc(), "createdBy": user["_id"], "authorName": user["fullName"],
        "createdIP": request.client.host if request.client else None,
        "status": "queued", "attempts": 0, "notificationSent": False,
        "parameters": {"academicPeriodId": period["_id"], "academicYear": period["academicYear"],
                       "periodType": period.get("periodType", "semester"),
                       "periodNumber": period.get("periodNumber", period.get("semester")),
                       "visitsRequired": period["visitsRequired"], "startDate": period["startDate"], "endDate": period["endDate"],
                       "departmentId": unit["_id"] if unit else None,
                       "departmentName": unit["name"][payload.language] if unit else None, "language": payload.language},
    }
    event = audit_event(request, user, "create_report", "report", report["_id"], report["parameters"])
    report["auditOutbox"] = [event]
    database.reports.insert_one(report)
    flush_audit(database, "reports", report["_id"], event)
    return serialize(report)


@router.get("")
def list_reports(request: Request, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
    _, query = report_access(request)
    database = request.app.state.database
    reports = list(database.reports.find(query, PRIVATE).sort("createdAt", -1).skip(offset).limit(limit))
    return {"items": [serialize(report) for report in reports], "total": database.reports.count_documents(query)}


@router.get("/{report_id}")
def get_report(request: Request, report_id: ObjectIdString):
    _, query = report_access(request)
    report = request.app.state.database.reports.find_one({**query, "_id": ObjectId(report_id)}, PRIVATE)
    if not report:
        raise HTTPException(404, "Отчёт не найден.")
    return serialize(report)


@router.get("/{report_id}/files/{kind}")
def download_report(request: Request, report_id: ObjectIdString, kind: Literal["pdf", "xlsx"]):
    user, query = report_access(request)
    report = request.app.state.database.reports.find_one({**query, "_id": ObjectId(report_id), "status": "ready"},
        {kind: 1, "files": 1, "fileHashes": 1, "parameters": 1})
    if not report:
        raise HTTPException(404, "Готовый отчёт не найден.")
    content = read_file(report, "files", kind, kind, report["fileHashes"][kind])
    if hashlib.sha256(content).hexdigest() != report["fileHashes"][kind]:
        raise HTTPException(409, "Нарушена целостность файла отчёта.")
    record_audit(request, user, "download_report", "report", report["_id"], {"format": kind})
    params = report["parameters"]
    filename = f"report-{params['academicYear']}-{params['periodType']}-{params['periodNumber']}-{params['language']}-{report_id}.{kind}"
    mime = "application/pdf" if kind == "pdf" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(content, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"})


def notify_ready(database):
    for report in database.reports.find({"isDemo": LOCAL, "status": "ready", "notificationSent": {"$ne": True}},
                                          {"createdBy": 1, "parameters": 1, "readyAt": 1, "isDemo": 1}):
        language = report["parameters"]["language"]
        title, message = REPORT_MESSAGES[language]
        database.notifications.update_one({"_id": "report:" + str(report["_id"])},
            {"$setOnInsert": {"recipientId": report["createdBy"], "reportId": report["_id"], "observationId": None,
                              "number": "", "kind": "report_ready", "language": language, "title": title, "message": message,
                              "createdAt": report["readyAt"], "readAt": None, "isDemo": report["isDemo"], "emailStatus": "not_required"}},
            upsert=True)
        database.reports.update_one({"_id": report["_id"]}, {"$set": {"notificationSent": True}})


def process_reports(database):
    moment = now_utc()
    database.reports.update_many(
        {"isDemo": LOCAL, "status": "processing", "leaseUntil": {"$lte": moment}, "attempts": {"$gte": 3}},
        {"$set": {"status": "failed", "error": "Формирование отчёта прервано.", "failedAt": moment}},
    )
    run_token = ObjectId()
    job = database.reports.find_one_and_update(
        {"isDemo": LOCAL, "attempts": {"$lt": 3}, "$or": [
            {"status": "queued"}, {"status": "processing", "leaseUntil": {"$lte": moment}}]},
        {"$set": {"status": "processing", "runToken": run_token, "leaseUntil": moment + timedelta(minutes=5),
                  "startedAt": moment}, "$inc": {"attempts": 1}},
        sort=[("createdAt", 1)], return_document=ReturnDocument.AFTER)
    if job:
        try:
            data = report_data(database, job)
            pdf = pdf_report(data)
            xlsx = xlsx_report(data)
            files = {"files": {"pdf": store_object(database, job, "reports", "pdf", pdf),
                               "xlsx": store_object(database, job, "reports", "xlsx", xlsx)},
                     "fileHashes": {"pdf": hashlib.sha256(pdf).hexdigest(), "xlsx": hashlib.sha256(xlsx).hexdigest()},
                     "fileSizes": {"pdf": len(pdf), "xlsx": len(xlsx)}}
            actor = {"_id": job["createdBy"], "fullName": job["authorName"], "isDemo": job["isDemo"]}
            event = audit_event(None, actor, "generate_report", "report", job["_id"],
                                {"language": job["parameters"]["language"], "confirmedCount": len(data["confirmed"])},
                                ip=job.get("createdIP"))
            saved = database.reports.update_one({"_id": job["_id"], "status": "processing", "runToken": run_token},
                {"$set": {**files, "status": "ready", "readyAt": now_utc(),
                          "confirmedCount": len(data["confirmed"]), "overdueCount": len(data["overdue"])},
                 "$unset": {"runToken": "", "leaseUntil": ""}, "$push": {"auditOutbox": event}})
            if saved.modified_count:
                flush_audit(database, "reports", job["_id"], event)
        except Exception:
            logger.exception("Report generation failed")
            database.reports.update_one({"_id": job["_id"], "status": "processing", "runToken": run_token},
                {"$set": {"status": "failed", "error": "Не удалось сформировать отчёт.", "failedAt": now_utc()},
                 "$unset": {"runToken": "", "leaseUntil": ""}})
    notify_ready(database)


async def report_worker(database, stop):
    while not stop.is_set():
        try:
            await asyncio.to_thread(process_reports, database)
        except Exception:
            logger.exception("Report background processing failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=2)
        except TimeoutError:
            pass
