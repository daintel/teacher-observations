import hashlib
import json
import re
import tempfile
from typing import Literal
from zipfile import ZIP_DEFLATED, ZipFile

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from admin_api import build_filtered_pipeline
from audit import record_audit
from auth_api import LOCAL, admin_scope, can_admin_view, workspace_user
from observation_models import Language, ObjectIdString
from observation_pdf import value_text
from signed_documents import add_signature_stamps, exportable, render_document, stored_pdf_variant, verified_artifacts

router = APIRouter(prefix="/api/admin", tags=["Document exports"])
FILTERS = {"academicPeriodId", "departmentId", "observerId", "observedTeacherId", "status",
           "language", "lessonType", "conclusion", "fromDate", "toDate", "search"}


def load_scoped_document(request, observation_id):
    admin_scope(request)
    database = request.app.state.database
    document = database.observations.find_one({"_id": ObjectId(observation_id), "isDemo": LOCAL})
    if not document:
        raise HTTPException(404, "Лист не найден.")
    can_admin_view(request, document)
    return document


def safe_stem(document):
    number = re.sub(r"[^A-Za-z0-9_-]", "_", document["number"])[:85]
    return number + "-" + str(document["_id"])[-8:]


def eligible_match(is_demo):
    match = {"status": "confirmed"}
    if not is_demo:
        match.update({"approvalMode": "corporate", "signatures.1": {"$exists": True},
                      "signatures.2": {"$exists": False}, "signatures.role": {"$all": ["observer", "teacher"]}})
    return match


@router.get("/observations/{observation_id}/card")
def card(request: Request, observation_id: ObjectIdString, language: Language | None = None):
    document = load_scoped_document(request, observation_id)
    database = request.app.state.database
    selected = language or document["language"]
    template = database.templates.find_one({"_id": document["templateId"]})
    if not template or selected not in template["languages"]:
        raise HTTPException(404, "Версия шаблона не найдена.")
    history = document.get("statusHistory", [])
    ids = {document["observerId"], document["observedTeacherId"]}
    ids.update(event["actorId"] for event in history if event.get("actorId"))
    names = {user["_id"]: user["fullName"] for user in database.users.find(
        {"_id": {"$in": list(ids)}, "isDemo": LOCAL}, {"fullName": 1})}
    teacher = names.get(document["observedTeacherId"], "—")
    observer = names.get(document["observerId"], "—")
    sections = []
    for section in template["sections"]:
        fields = []
        for field in section["fields"]:
            if field["type"] == "score":
                value = document.get("scores", {}).get(field["code"])
                value = "—" if value is None else str(value)
            else:
                value = str(value_text(field, document, selected, teacher))
            fields.append({"code": field["code"], "label": field["label"][selected], "value": value})
        sections.append({"code": section["code"], "title": section["title"][selected], "fields": fields})
    result = {"_id": document["_id"], "number": document["number"], "status": document["status"],
              "language": document["language"], "viewLanguage": selected, "title": template["title"][selected],
              "templateVersion": template["version"], "observer": observer, "teacher": teacher,
              "sections": sections, "signatures": document.get("signatures", []),
              "history": [{**{key: event[key] for key in ("action", "fromStatus", "toStatus", "at", "comment", "mode") if key in event},
                            "actorName": names.get(event.get("actorId"), "—")} for event in history],
              "exportable": exportable(document), "isDemo": document["isDemo"]}
    return jsonable_encoder(result, custom_encoder={ObjectId: str})


def pdf_for_language(database, document, language, original):
    if document["isDemo"]:
        return render_document(database, document, language)
    if language == document["language"]:
        return original
    return stored_pdf_variant(database, document, language, "translation",
                              lambda: add_signature_stamps(document, render_document(database, document, language), language))


def add_zip_entry(archive, path, content, entries):
    archive.writestr(path, content)
    entries.append({"file": path, "sha256": hashlib.sha256(content).hexdigest()})


def add_document(archive, database, document, language):
    if not exportable(document):
        raise HTTPException(409, "Выгрузка доступна для подтверждённых листов.")
    stem = safe_stem(document)
    entries = []
    if document["isDemo"]:
        add_zip_entry(archive, f"{stem}-{language}-DEMO.pdf", render_document(database, document, language), entries)
    else:
        original, cms, _, _ = verified_artifacts(database, document)
        original_language = document["language"]
        if language == original_language:
            add_zip_entry(archive, f"{stem}-{language}.pdf", original, entries)
            add_zip_entry(archive, f"{stem}.cms", cms, entries)
            add_zip_entry(archive, f"visual/{stem}-{language}-visual.pdf", stored_pdf_variant(
                database, document, language, "visual", lambda: add_signature_stamps(document, original, language)), entries)
        else:
            add_zip_entry(archive, f"{stem}-{language}-translation.pdf",
                          pdf_for_language(database, document, language, original), entries)
            add_zip_entry(archive, f"originals/{stem}-{original_language}.pdf", original, entries)
            add_zip_entry(archive, f"originals/{stem}.cms", cms, entries)
    return {"number": document["number"], "originalLanguage": document["language"], "exportLanguage": language,
            "demo": document["isDemo"], "files": entries}


def build_zip(database, documents, language):
    output = tempfile.SpooledTemporaryFile(max_size=8_000_000, mode="w+b")
    try:
        with ZipFile(output, "w", compression=ZIP_DEFLATED, compresslevel=3, allowZip64=True) as archive:
            manifest = [add_document(archive, database, document, language) for document in documents]
            archive.writestr("manifest.json", json.dumps({"language": language, "documents": manifest},
                                                          ensure_ascii=False, indent=2).encode("utf-8"))
        size = output.tell()
        output.seek(0)
        return output, size
    except Exception:
        output.close()
        raise


def zip_response(output, size, filename):
    def blocks():
        try:
            while block := output.read(256 * 1024):
                yield block
        finally:
            output.close()
    return StreamingResponse(blocks(), media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"',
                                      "Content-Length": str(size), "Cache-Control": "no-store"})


@router.get("/observations/{observation_id}/export")
def export_document(request: Request, observation_id: ObjectIdString, language: Language,
                    kind: Literal["pdf", "cms", "visual", "zip"] = "pdf"):
    document = load_scoped_document(request, observation_id)
    if not exportable(document):
        raise HTTPException(409, "Выгружаются только подтверждённые листы.")
    database = request.app.state.database
    actor = workspace_user(request)
    stem = safe_stem(document)
    if kind == "zip":
        file, size = build_zip(database, [document], language)
        try:
            record_audit(request, actor, "export_observation", "observation", document["_id"], {"number": document["number"], "language": language, "format": "zip"})
        except Exception:
            file.close()
            raise
        return zip_response(file, size, f"{stem}-{language}.zip")
    if LOCAL:
        if kind == "cms":
            raise HTTPException(404, "Учебный лист не имеет юридически значимого CMS.")
        content = render_document(database, document, language)
        filename = f"{stem}-{language}-DEMO.pdf"
        mime = "application/pdf"
    else:
        original, cms, _, _ = verified_artifacts(database, document)
        if kind == "cms":
            content, filename, mime = cms, f"{stem}.cms", "application/pkcs7-mime"
        else:
            content = stored_pdf_variant(database, document, language, "visual", lambda: add_signature_stamps(document, original, language)) if kind == "visual" and language == document["language"] else pdf_for_language(database, document, language, original)
            suffix = "-visual" if kind == "visual" and language == document["language"] else "-translation" if language != document["language"] else ""
            filename, mime = f"{stem}-{language}{suffix}.pdf", "application/pdf"
    record_audit(request, actor, "export_observation", "observation", document["_id"], {"number": document["number"], "language": language, "format": kind})
    return Response(content, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{filename}"',
                                                       "Cache-Control": "no-store"})


class ExportInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    language: Language
    filters: dict[str, str] = Field(default_factory=dict)
    ids: list[ObjectIdString] | None = None


@router.post("/observations/export-zip")
def export_zip(request: Request, payload: ExportInput):
    actor = workspace_user(request)
    scope = admin_scope(request)
    if set(payload.filters) - FILTERS:
        raise HTTPException(422, "Неизвестные параметры фильтра.")
    database = request.app.state.database
    pipeline = build_filtered_pipeline(payload.filters, scope, LOCAL)
    pipeline.append({"$match": eligible_match(LOCAL)})
    selected = set(ObjectId(value) for value in payload.ids) if payload.ids is not None else None
    if selected is not None:
        pipeline.append({"$match": {"_id": {"$in": list(selected)}}})
    pipeline.extend([{"$sort": {"number": 1}}, {"$project": {"_id": 1}}])
    ids = [row["_id"] for row in database.observations.aggregate(pipeline)]
    if not ids:
        raise HTTPException(422, "По выбранному фильтру нет подтверждённых листов.")
    if selected is not None and set(ids) != selected:
        raise HTTPException(403, "Часть выбранных листов недоступна для выгрузки.")
    def documents():
        for identity in ids:
            document = database.observations.find_one({"_id": identity, "isDemo": LOCAL})
            if not document:
                raise HTTPException(409, "Лист изменился во время выгрузки.")
            can_admin_view(request, document)
            yield document
    file, size = build_zip(database, documents(), payload.language)
    try:
        record_audit(request, actor, "export_observations_zip", "observation_export", ObjectId(),
                     {"language": payload.language, "count": len(ids),
                      "filters": {key: value for key, value in payload.filters.items() if key != "search"},
                      "searchApplied": bool(payload.filters.get("search"))})
    except Exception:
        file.close()
        raise
    return zip_response(file, size, f"observations-{payload.language}.zip")
