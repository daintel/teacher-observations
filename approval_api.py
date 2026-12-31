import base64
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from html import escape
from typing import Literal

from bson import Binary, ObjectId
from fastapi import APIRouter, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from pymongo import ReturnDocument

from approval_crypto import verify_signature
from auth_api import LOCAL, require_teacher, read_observation, workspace_user, can_admin_view
from nca_sdk import production_sdk_available
from notification_api import notify_after_change
from observation_models import ObjectIdString, normalize_observation_choices
from observation_pdf import render_pdf
from profile_crypto import decrypt_iin
from signed_documents import add_signature_stamps, archive_signed_version, stored_pdf_variant, verified_artifacts
from audit import audit_event, flush_audit, record_audit
from ui_localization import request_language, translate
from object_storage import store_object

PRIVATE_FIELDS = {"signedPdf", "signedCms", "signedFiles", "verificationToken", "notificationEventIds", "auditOutbox"}
EDITABLE = {"draft", "returned", "recalled"}


def public_observation(document):
    return normalize_observation_choices({key: value for key, value in document.items() if key not in PRIVATE_FIELDS})


def response(document):
    return jsonable_encoder(public_observation(document), custom_encoder={ObjectId: str})


def load_document(database, identifier):
    document = database.observations.find_one({"_id": ObjectId(identifier), "isDemo": False})
    if document is None:
        raise HTTPException(404, "Лист не найден.")
    return document


def corporate_actor(request):
    user = require_teacher(request)
    if LOCAL or user.get("isDemo"):
        raise HTTPException(403, "Рабочая ЭЦП доступна через корпоративный аккаунт.")
    if not user.get("iinEncrypted"):
        raise HTTPException(403, "Заполните ИИН в профиле.")
    return user


def check_action(document, user, role):
    if role == "observer":
        permitted = document["observerId"] == user["_id"] and document["status"] in EDITABLE
    else:
        permitted = document["observedTeacherId"] == user["_id"] and document["status"] == "pending"
    if not permitted:
        raise HTTPException(403, "Действие недоступно текущему пользователю или статусу листа.")


def build_original(database, document):
    template = database.templates.find_one({"_id": document["templateId"]})
    observer = database.users.find_one({"_id": document["observerId"], "isDemo": False})
    teacher = database.users.find_one({"_id": document["observedTeacherId"], "isDemo": False})
    if not (template and observer and teacher):
        raise HTTPException(404, "Данные листа недоступны.")
    return render_pdf(document, template, observer["fullName"], teacher["fullName"], document["language"])


class PrepareInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["observer", "teacher"]


class CompleteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sessionId: ObjectIdString
    cmsBase64: str = Field(min_length=64, max_length=8_000_000)


class ReturnInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    comment: str = Field(default="", max_length=2000)


def register_approval(app, validate_submission, business_days_after):
    router = APIRouter(tags=["Corporate approval"])

    @router.post("/api/observations/{observation_id}/signature/prepare")
    def prepare(request: Request, observation_id: ObjectIdString, payload: PrepareInput):
        user = corporate_actor(request)
        if not production_sdk_available():
            raise HTTPException(503, "Рабочая цепочка НУЦ РК недоступна.")
        database = request.app.state.database
        document = load_document(database, observation_id)
        check_action(document, user, payload.role)
        session_id = ObjectId()
        if payload.role == "observer":
            validate_submission(database, document)
            pdf = build_original(database, {**document, "signingNonce": str(session_id)})
            signing_input = pdf
        else:
            if len(document.get("signatures", [])) != 1 or not (document.get("signedCms") or document.get("signedFiles")):
                raise HTTPException(409, "Первая подпись отсутствует.")
            pdf, _, _, _ = verified_artifacts(database, document)
            signing_input = pdf
        if len(pdf) > 4_000_000:
            raise HTTPException(413, "PDF слишком большой.")
        now = datetime.now(timezone.utc)
        sessions = database.approval_sessions
        sessions.create_index("expiresAt", expireAfterSeconds=0)
        sessions.insert_one({"_id": session_id, "observationId": document["_id"], "userId": user["_id"],
                             "revision": document.get("revision"), "role": payload.role, "pdf": Binary(pdf),
                             "expiresAt": now + timedelta(minutes=15)})
        return {"sessionId": str(session_id), "inputBase64": base64.b64encode(signing_input).decode("ascii"),
                "pdfBase64": base64.b64encode(pdf).decode("ascii"), "sha256": hashlib.sha256(pdf).hexdigest(),
                "language": document["language"], "role": payload.role}

    @router.post("/api/observations/{observation_id}/signature/complete")
    def complete(request: Request, observation_id: ObjectIdString, payload: CompleteInput):
        user = corporate_actor(request)
        database = request.app.state.database
        document = load_document(database, observation_id)
        session = database.approval_sessions.find_one({"_id": ObjectId(payload.sessionId), "observationId": document["_id"],
                                                       "userId": user["_id"], "expiresAt": {"$gt": datetime.now(timezone.utc)}})
        if not session or session["revision"] != document.get("revision"):
            raise HTTPException(409, "Сессия подписания истекла или лист изменился.")
        role = session["role"]
        check_action(document, user, role)
        prior = document.get("signatures", []) if role == "teacher" else []
        pdf = bytes(session["pdf"])
        previous_cms = verified_artifacts(database, document)[1] if prior else None
        raw, signature = verify_signature(payload.cmsBase64, pdf, decrypt_iin(bytes(user["iinEncrypted"])), prior, previous_cms)
        if not database.users.find_one({"_id": user["_id"], "isActive": True, "profileComplete": True,
                                        "iinEncrypted": user["iinEncrypted"]}, {"_id": 1}):
            raise HTTPException(403, "Учётная запись изменилась во время проверки ЭЦП.")
        now = datetime.now(timezone.utc)
        status = "pending" if role == "observer" else "confirmed"
        signature.update({"role": role, "userId": user["_id"], "fullName": user["fullName"], "verifiedAt": now})
        previous_pdf = document.get("signedFiles", {}).get("pdf") if prior else None
        files = {"pdf": previous_pdf or store_object(database, document, "signed", "pdf", pdf, immutable=True),
                 "cms": store_object(database, document, "signed", "cms", raw, immutable=True)}
        fields = {"status": status, "updatedAt": now, "signedFiles": files,
                  "signedSha256": hashlib.sha256(pdf).hexdigest(), "signedCmsSha256": hashlib.sha256(raw).hexdigest(),
                  "signatures": [*prior, signature],
                  "verificationToken": document.get("verificationToken") or secrets.token_urlsafe(24),
                  "approvalMode": "corporate"}
        unset = {"signedPdf": "", "signedCms": ""}
        if role == "observer":
            from settings_data import system_settings
            fields.update({"submittedAt": now, "deadline": business_days_after(now, system_settings(database, LOCAL)["approvalDays"])})
            unset.update({"returnReason": "", "confirmedAt": "", "observedTeacherComment": ""})
        else:
            fields["confirmedAt"] = now
        event = {"eventId": ObjectId(), "action": "sign", "fromStatus": document["status"], "toStatus": status,
                 "actorId": user["_id"], "at": now, "mode": "corporate", "sha256": fields["signedSha256"]}
        if prior:
            event["previousSignedVersion"] = archive_signed_version(database, document)
        audit_details = {"number": document["number"], "role": role, "sha256": fields["signedSha256"],
                         "fromStatus": document["status"], "toStatus": status}
        audits = [audit_event(request, user, "sign_observation", "observation", document["_id"], audit_details, at=now),
                  audit_event(request, user, "submit" if role == "observer" else "confirm",
                              "observation", document["_id"], audit_details, at=now)]
        update = {"$set": fields, "$inc": {"revision": 1}, "$push": {"statusHistory": event, "auditOutbox": {"$each": audits}}}
        if unset:
            update["$unset"] = unset
        result = database.observations.find_one_and_update(
            {"_id": document["_id"], "isDemo": False, "status": document["status"], "revision": document.get("revision")},
            update, return_document=ReturnDocument.AFTER)
        if result is None:
            raise HTTPException(409, "Лист изменился во время проверки ЭЦП.")
        database.approval_sessions.delete_one({"_id": session["_id"]})
        flush_audit(database, "observations", document["_id"], *audits)
        notify_after_change(database, result, event)
        return response(result)

    @router.post("/api/observations/{observation_id}/approval/{action}")
    def cancel(request: Request, observation_id: ObjectIdString, action: Literal["return", "recall"], payload: ReturnInput):
        user = corporate_actor(request)
        database = request.app.state.database
        document = load_document(database, observation_id)
        permitted = document["observerId"] if action == "recall" else document["observedTeacherId"]
        if permitted != user["_id"] or document["status"] != "pending":
            raise HTTPException(403, "Действие недоступно.")
        comment = payload.comment.strip()
        if action == "return" and not comment:
            raise HTTPException(422, "Укажите причину возврата.")
        status = "returned" if action == "return" else "recalled"
        now = datetime.now(timezone.utc)
        event = {"eventId": ObjectId(), "action": action, "fromStatus": "pending", "toStatus": status, "actorId": user["_id"],
                 "at": now, "mode": "corporate", "revokedVerificationToken": document.get("verificationToken"),
                 "sha256": document.get("signedSha256")}
        if comment:
            event["comment"] = comment
        event["previousSignedVersion"] = archive_signed_version(database, document)
        fields = {"status": status, "updatedAt": now, "deadline": None}
        if action == "return":
            fields["returnReason"] = comment
        audit = audit_event(request, user, action, "observation", document["_id"],
                            {"number": document["number"], "fromStatus": "pending", "toStatus": status,
                             "previousSignedVersion": event["previousSignedVersion"]}, at=now)
        result = database.observations.find_one_and_update(
            {"_id": document["_id"], "status": "pending", "revision": document.get("revision")},
            {"$set": fields, "$unset": {"signedPdf": "", "signedCms": "", "signedFiles": "", "signatures": "", "signedSha256": "", "signedCmsSha256": "",
                                       "verificationToken": "", "submittedAt": "", "confirmedAt": ""},
             "$inc": {"revision": 1}, "$push": {"statusHistory": event, "auditOutbox": audit}},
            return_document=ReturnDocument.AFTER)
        if not result:
            raise HTTPException(409, "Лист уже изменился.")
        flush_audit(database, "observations", document["_id"], audit)
        notify_after_change(database, result, event)
        return response(result)

    @router.get("/api/observations/{observation_id}/signed-files/{kind}")
    def download(request: Request, observation_id: ObjectIdString, kind: Literal["pdf", "cms", "visual"]):
        user = workspace_user(request)
        if LOCAL:
            raise HTTPException(403, "Рабочие подписи недоступны в учебном режиме.")
        document = load_document(request.app.state.database, observation_id)
        participant = "teacher" in user["roles"] and user["_id"] in (document["observerId"], document["observedTeacherId"])
        if participant:
            read_observation(request, document)
        else:
            can_admin_view(request, document)
            if document["status"] != "confirmed":
                raise HTTPException(403, "Выгрузка доступна для подтверждённых листов.")
        if not (document.get("signedCms") or document.get("signedFiles")):
            raise HTTPException(404, "Подписанный документ отсутствует.")
        pdf, cms, _, _ = verified_artifacts(request.app.state.database, document)
        data = (pdf if kind == "pdf" else cms) if kind != "visual" else stored_pdf_variant(
            request.app.state.database, document, document["language"], "visual",
            lambda: add_signature_stamps(document, pdf, document["language"]))
        suffix = "cms" if kind == "cms" else "pdf"
        filename = document["number"] + ("-visual" if kind == "visual" else "") + "." + suffix
        record_audit(request, user, "export_observation", "observation", document["_id"],
                     {"number": document["number"], "language": document["language"], "format": kind})
        return Response(data, media_type="application/pkcs7-mime" if kind == "cms" else "application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"',
                                 "Cache-Control": "no-store"})

    @router.get("/verify/{token}", response_class=HTMLResponse)
    def verify(request: Request, token: str):
        database = request.app.state.database
        language = request_language(request)
        document = database.observations.find_one({"verificationToken": token, "isDemo": False},
                                                 {"number": 1, "status": 1, "signedSha256": 1, "signatures": 1})
        if not document:
            prior = database.observations.find_one({"statusHistory.revokedVerificationToken": token, "isDemo": False}, {"_id": 1})
            return HTMLResponse("<h1>" + escape(translate("Подпись аннулирована" if prior else "Документ не найден", language)) + "</h1>", status_code=410 if prior else 404)
        rows = "".join(f"<li>{escape(signature['fullName'])} · {escape(signature['iinMasked'])} · "
                       f"{escape(signature['timestamp'].isoformat())}</li>" for signature in document["signatures"])
        return HTMLResponse(f"""<!doctype html><html lang="{language.lower()}"><meta charset="utf-8"><title>{escape(translate("Проверка ЭЦП",language))}</title>
        <body style="font:16px system-ui;max-width:680px;margin:50px auto;overflow-wrap:anywhere">
        <h1>{escape(translate("Проверка листа",language))}</h1><p>{escape(document['number'])}</p><p>{escape(translate("Статус",language))}: {escape(translate({"confirmed":"Подтверждён","pending":"На согласовании"}.get(document['status'],document['status']),language))}</p>
        <p>{escape(translate("Подписи, проверенные сервером при сохранении:",language))}</p><ul>{rows}</ul>
        <p>{escape(translate("SHA-256 оригинала",language))}: {escape(document['signedSha256'])}</p>
        <p>{escape(translate("Для независимой криптографической проверки используйте исходный CMS.",language))}</p></body></html>""",
                            headers={"Cache-Control": "no-store"})

    app.include_router(router)
