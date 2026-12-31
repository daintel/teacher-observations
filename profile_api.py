from datetime import datetime, timezone

from bson import Binary, ObjectId
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from pymongo import ReturnDocument

from auth_api import LOCAL, current_user, check_origin, public_user
from profile_crypto import encrypt_iin, decrypt_iin
from audit import audit_event, flush_audit

router = APIRouter(prefix="/api/profile", tags=["Profile"])

SCHOOLS = [
    ("AITU-IS", "Школа интеллектуальных систем", "Зияткерлік жүйелер мектебі", "School of Intelligent Systems"),
    ("AITU-AIDS", "Школа искусственного интеллекта и науки о данных", "Жасанды интеллект және деректер туралы ғылым мектебі", "School of Artificial Intelligence and Data Science"),
    ("AITU-SE", "Школа программной инженерии", "Бағдарламалық инженерия мектебі", "School of Software Engineering"),
    ("AITU-CS", "Школа кибербезопасности", "Киберқауіпсіздік мектебі", "School of Cybersecurity"),
    ("AITU-CI", "Школа креативных индустрий", "Шығармашылық индустриялар мектебі", "School of Creative Industries"),
    ("AITU-GE", "Школа общеобразовательных дисциплин", "Жалпы білім беретін пәндер мектебі", "School of General Education Subjects"),
    ("AITU-DPA", "Школа цифрового государственного управления", "Цифрлық мемлекеттік басқару мектебі", "School of Digital Public Administration"),
]


def seed_schools(database):
    now = datetime.now(timezone.utc)
    for code, ru, kz, en in SCHOOLS:
        database.departments.update_one({"code": code}, {"$setOnInsert": {
            "code": code, "type": "school", "parentId": None, "isDemo": False,
            "name": {"RU": ru, "KZ": kz, "EN": en}, "createdAt": now, "updatedAt": now,
        }}, upsert=True)


class ProfileInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    departmentId: str = Field(pattern=r"^[0-9a-fA-F]{24}$")
    position: str = Field(min_length=1, max_length=120)
    iin: SecretStr


@router.get("/departments")
def departments(request: Request):
    current_user(request)
    entries = request.app.state.database.departments.find({"isDemo": LOCAL})
    return [{"_id": str(item["_id"]), "name": item["name"], "type": item["type"],
             "parentId": str(item["parentId"]) if item.get("parentId") else None}
            for item in entries.sort("code", 1)]


@router.get("")
def profile(request: Request):
    user = current_user(request)
    data = public_user(user)
    data["iinMasked"] = None
    if user.get("iinEncrypted"):
        iin = decrypt_iin(bytes(user["iinEncrypted"]))
        data["iinMasked"] = iin[:4] + "******" + iin[-2:]
    return data


@router.put("")
def complete_profile(request: Request, payload: ProfileInput):
    user = current_user(request)
    check_origin(request)
    if LOCAL:
        raise HTTPException(403, "Use the corporate account to complete a profile")
    if user.get("profileComplete"):
        raise HTTPException(409, "Profile is already complete")
    iin = payload.iin.get_secret_value().strip()
    position = payload.position.strip()
    if len(iin) != 12 or not iin.isascii() or not iin.isdigit():
        raise HTTPException(422, "IIN must contain exactly 12 digits")
    if not position:
        raise HTTPException(422, "Position is required")
    department_id = ObjectId(payload.departmentId)
    database = request.app.state.database
    unit = database.departments.find_one({"_id": department_id, "isDemo": False})
    if not unit:
        raise HTTPException(422, "Select an available department")
    event = audit_event(request, user, "complete_profile", "user", user["_id"],
                        {"departmentId": department_id, "fields": ["departmentId", "position", "profileComplete"]})
    updated = database.users.find_one_and_update(
        {"_id": user["_id"], "isActive": True, "isDemo": False, "profileComplete": {"$ne": True}},
        {"$set": {"departmentId": department_id, "position": position, "iinEncrypted": Binary(encrypt_iin(iin)),
                  "profileComplete": True, "updatedAt": datetime.now(timezone.utc)}, "$push": {"auditOutbox": event}},
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise HTTPException(409, "Profile has already changed")
    flush_audit(database, "users", user["_id"], event)
    return public_user(updated)
