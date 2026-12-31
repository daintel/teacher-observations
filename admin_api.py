from datetime import datetime, timezone
from io import BytesIO
import re
from typing import Literal

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from auth_api import LOCAL, admin_scope, admin_department_filter, workspace_user
from audit import record_audit
from analytics_data import compute_analytics
from analytics_exports import chart_png, chart_xlsx, matrix_png, matrix_xlsx, followups_xlsx
from ui_localization import request_language, translate


router = APIRouter(tags=["Administration"])


def filtered_pipeline(request: Request, include_status=True):
    return build_filtered_pipeline(request.query_params, admin_scope(request), LOCAL, include_status)


def observation_match(query, is_demo, include_status=True):
    match = {"isDemo": is_demo}
    for name in ("academicPeriodId", "observerId", "observedTeacherId"):
        value = query.get(name)
        if value:
            if not ObjectId.is_valid(value):
                raise HTTPException(422, f"Invalid {name}")
            match[name] = ObjectId(value)
    for name in ("language", "lessonType", "conclusion", "status"):
        if query.get(name) and (name != "status" or include_status):
            match[name] = query[name]
    dates = {}
    try:
        if query.get("fromDate"):
            dates["$gte"] = datetime.fromisoformat(query["fromDate"]).replace(tzinfo=timezone.utc)
        if query.get("toDate"):
            dates["$lte"] = datetime.fromisoformat(query["toDate"]).replace(hour=23, minute=59, second=59, tzinfo=timezone.utc)
    except ValueError as error:
        raise HTTPException(422, "Invalid date") from error
    if dates:
        match["observationDate"] = dates
    return match


def build_filtered_pipeline(query, scope, is_demo, include_status=True):
    match = observation_match(query, is_demo, include_status)
    pipeline = [{"$match": match}, {"$project": {"signedPdf": 0, "signedCms": 0, "signedFiles": 0, "verificationToken": 0, "auditOutbox": 0}}]
    for field, alias in (("observerId", "observer"), ("observedTeacherId", "teacher")):
        pipeline.extend([
            {"$lookup": {"from": "users", "localField": field, "foreignField": "_id", "as": alias,
                         "pipeline": [{"$project": {"fullName": 1, "departmentId": 1}}]}},
            {"$set": {alias: {"$first": f"${alias}"}}},
        ])
    pipeline.extend([
        {"$lookup": {"from": "departments", "localField": "teacher.departmentId", "foreignField": "_id", "as": "department"}},
        {"$set": {"department": {"$first": "$department"}}},
    ])
    if scope:
        pipeline.append({"$match": scope})
    if query.get("departmentId"):
        if not ObjectId.is_valid(query["departmentId"]):
            raise HTTPException(422, "Invalid departmentId")
        department = ObjectId(query["departmentId"])
        pipeline.append({"$match": {"$or": [{"department._id": department}, {"department.parentId": department}]}})
    if query.get("search"):
        regex = re.escape(query["search"][:100])
        pipeline.append({"$match": {"$or": [{field: {"$regex": regex, "$options": "i"}} for field in ("number", "lessonTopic", "observer.fullName", "teacher.fullName")]}})
    return pipeline


def registry_rows(request):
    language = request_language(request)
    return list(request.app.state.database.observations.aggregate(filtered_pipeline(request) + [
        {"$sort": {"updatedAt": -1}},
        {"$project": {"number": 1, "lessonTopic": 1, "observationDate": 1, "status": 1, "language": 1, "conclusion": 1,
                      "observer": "$observer.fullName", "teacher": "$teacher.fullName", "department": f"$department.name.{language}",
                      "deadline": 1, "approvalMode": 1, "scores": 1, "statusHistory": 1,
                      "exportable": {"$and": [{"$eq": ["$status", "confirmed"]},
                          {"$or": [{"$eq": ["$isDemo", True]}, {"$and": [
                              {"$eq": ["$approvalMode", "corporate"]},
                              {"$eq": [{"$size": {"$ifNull": ["$signatures", []]}}, 2]},
                              {"$setEquals": [{"$ifNull": ["$signatures.role", []]}, ["observer", "teacher"]]}
                          ]}]}]}}},
    ]))


@router.get("/registry")
def registry(request: Request):
    return jsonable_encoder(registry_rows(request), custom_encoder={ObjectId: str})


def analytics_result(request: Request):
    return compute_analytics(request.app.state.database, observation_match(request.query_params, LOCAL, include_status=False),
                             request.query_params, admin_department_filter(request), LOCAL)


@router.get("/analytics")
def analytics(request: Request):
    return jsonable_encoder(analytics_result(request), custom_encoder={ObjectId: str})


@router.get("/analytics/charts/{chart_id}/{format}")
def export_analytics_chart(request: Request, chart_id: str, format: Literal["png", "xlsx"],
                           offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=50),
                           rowOffset: int = Query(0, ge=0), columnOffset: int = Query(0, ge=0)):
    result = analytics_result(request)
    if chart_id == "matrix":
        content = matrix_png(result["matrixView"], rowOffset, columnOffset, min(limit, 20)) if format == "png" else matrix_xlsx(result["matrixView"])
    elif chart_id == "followups":
        if format != "xlsx":
            raise HTTPException(422, "Список повторных посещений выгружается в XLSX.")
        content = followups_xlsx(result["followups"], result["uiLanguage"])
    else:
        selected = next((item for item in result["charts"] if item["id"] == chart_id), None)
        if not selected:
            raise HTTPException(404, "График не найден.")
        content = chart_png(selected, offset, limit) if format == "png" else chart_xlsx(selected)
    record_audit(request, workspace_user(request), "export_analytics", "observation_export", ObjectId(),
                 {"chart": chart_id, "format": format,
                  "filters": {key: request.query_params[key] for key in (
                      "academicPeriodId", "departmentId", "observerId", "observedTeacherId",
                      "language", "lessonType", "conclusion", "fromDate", "toDate") if key in request.query_params}})
    mime = "image/png" if format == "png" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(content, media_type=mime,
                    headers={"Content-Disposition": f'attachment; filename="analytics-{chart_id}.{format}"',
                             "Cache-Control": "no-store"})


@router.get("/registry.xlsx")
def export_registry(request: Request):
    rows = registry_rows(request)
    book = Workbook()
    sheet = book.active
    language = request_language(request)
    sheet.title = translate("Реестр", language)
    codes = [f"{prefix}{number}" for prefix, count in (("P", 5), ("M", 8), ("E", 3)) for number in range(1, count + 1)]
    sheet.append([*[translate(label, language) for label in ("Номер", "Тема", "Дата", "Наблюдатель", "Преподаватель", "Подразделение", "Статус", "Язык", "Заключение")], *codes])
    for row in rows:
        sheet.append([row.get("number"), row.get("lessonTopic"), str(row["observationDate"].date()) if row.get("observationDate") else "", row.get("observer"), row.get("teacher"), row.get("department"), row.get("status"), row.get("language"), row.get("conclusion"), *[row.get("scores", {}).get(code) for code in codes]])
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="11675D")
    for index, width in enumerate([24, 46, 15, 26, 26, 30, 18, 10, 14] + [8] * len(codes), 1):
        sheet.column_dimensions[sheet.cell(1,index).column_letter].width = width
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    buffer = BytesIO()
    book.save(buffer)
    record_audit(request, workspace_user(request), "export_registry", "observation_export", ObjectId(),
                 {"format": "xlsx", "count": len(rows), "filters": {key: request.query_params[key] for key in
                  ("academicPeriodId", "departmentId", "observerId", "observedTeacherId", "language", "lessonType",
                   "conclusion", "status", "fromDate", "toDate") if key in request.query_params},
                  "searchApplied": bool(request.query_params.get("search"))})
    return Response(buffer.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": 'attachment; filename="observations.xlsx"'})


@router.get("/context")
def context(request: Request):
    database = request.app.state.database
    scope = admin_scope(request)
    departments = list(database.departments.find(admin_department_filter(request), {"name": 1, "type": 1, "parentId": 1}).sort("code", 1))
    teachers_filter = {"isDemo": LOCAL, "isActive": True, "roles": "teacher"}
    if not LOCAL:
        teachers_filter["profileComplete"] = True
    if scope:
        teachers_filter["departmentId"] = {"$in": [unit["_id"] for unit in departments]}
    teachers = list(database.users.find(teachers_filter, {"fullName": 1, "position": 1, "departmentId": 1}).sort("fullName", 1))
    periods = list(database.academic_periods.find({"isDemo": LOCAL}, {"auditOutbox": 0}).sort("startDate", -1))
    return jsonable_encoder({"teachers": teachers, "departments": departments, "periods": periods}, custom_encoder={ObjectId: str})
