import os
import re
import secrets
import logging
from html import escape
from datetime import datetime, timezone
from urllib.parse import urlencode, urlparse
from typing import Literal

from authlib.integrations.starlette_client import OAuth, OAuthError
from bson import ObjectId
from pymongo import ReturnDocument
from pydantic import BaseModel, ConfigDict
from pymongo.errors import PyMongoError
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.middleware.sessions import SessionMiddleware
from audit import audit_event, flush_audit
from ui_localization import request_language, translate
from settings_data import email_allowed

ISSUER = os.getenv("OIDC_ISSUER", "http://127.0.0.1:9000").rstrip("/")
LOCAL = ISSUER == "http://127.0.0.1:9000"
CLIENT_ID = os.getenv("OIDC_CLIENT_ID", "teacher-observations-local" if LOCAL else "")
CLIENT_SECRET = os.getenv("OIDC_CLIENT_SECRET", "local-demo-client-secret" if LOCAL else "")
BASE_URL = os.getenv("APP_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
SESSION_SECRET = os.getenv("SESSION_SECRET", secrets.token_hex(32) if LOCAL else "")
EMAIL_DOMAIN = os.getenv("OIDC_EMAIL_DOMAIN", "example.test" if LOCAL else "").lower()
ENTRA = urlparse(ISSUER).hostname == "login.microsoftonline.com"
LOOPBACK_TEST = urlparse(BASE_URL).scheme == "http" and urlparse(BASE_URL).hostname in ("localhost", "127.0.0.1")
if not LOCAL and (not CLIENT_ID or not CLIENT_SECRET or not SESSION_SECRET or not EMAIL_DOMAIN or
                  not (BASE_URL.startswith("https://") or LOOPBACK_TEST) or not ISSUER.startswith("https://")):
    raise RuntimeError("Configure corporate OIDC, email domain, HTTPS and SESSION_SECRET")

oauth = OAuth()
oauth.register(name="corporate", client_id=CLIENT_ID, client_secret=CLIENT_SECRET,
               server_metadata_url=f"{ISSUER}/.well-known/openid-configuration",
               client_kwargs={"scope": "openid profile email", "code_challenge_method": "S256",
                              "token_endpoint_auth_method": "client_secret_post" if ENTRA else "client_secret_basic"})
router = APIRouter()
logger = logging.getLogger('uvicorn.error')


def install(app):
    app.add_middleware(SessionMiddleware, secret_key=SESSION_SECRET, session_cookie="observation_session",
                       max_age=28800, same_site="lax", https_only=not (LOCAL or LOOPBACK_TEST))
    app.include_router(router)


def current_user(request):
    now = datetime.now(timezone.utc).timestamp()
    last_active = request.session.get("last_active", now)
    if now - last_active > 28800:
        request.session.clear()
        raise HTTPException(401, "Authentication required")
    user_id = request.session.get("user_id")
    user = request.app.state.database.users.find_one({"_id": ObjectId(user_id), "isActive": True,
                                                      "isDemo": LOCAL}) if user_id else None
    if not user:
        raise HTTPException(401, "Authentication required")
    request.session["last_active"] = now
    return user


def check_origin(request):
    if request.method in ("POST", "PATCH", "PUT", "DELETE"):
        origin = request.headers.get("origin")
        if origin and origin != BASE_URL:
            raise HTTPException(403, "Invalid request origin")


def workspace_user(request):
    user = current_user(request)
    check_origin(request)
    if not LOCAL and not user.get("profileComplete"):
        raise HTTPException(403, "Complete your profile first")
    return user


def demo_user(request):
    user = workspace_user(request)
    if not LOCAL:
        raise HTTPException(403, "This endpoint is only available to educational accounts")
    return user


def require_teacher(request, actor=None):
    user = workspace_user(request)
    if "teacher" not in user["roles"] or (actor is not None and user["_id"] != actor):
        raise HTTPException(403, "This teacher cannot perform the selected action")
    return user


def admin_scope(request):
    user = workspace_user(request)
    if "admin" in user["roles"]:
        return {}
    dept = user.get("departmentId")
    if dept and "head_of_school" in user["roles"]:
        return {"$or": [{"department._id": dept}, {"department.parentId": dept}]}
    if dept and "head_of_department" in user["roles"]:
        return {"department._id": dept}
    raise HTTPException(403, "Administration access denied")


def require_admin(request):
    user = workspace_user(request)
    if "admin" not in user["roles"]:
        raise HTTPException(403, "Administration access denied")
    return user


def admin_department_filter(request):
    user = workspace_user(request)
    admin_scope(request)
    if "admin" in user["roles"]:
        return {"isDemo": LOCAL}
    unit_id = user["departmentId"]
    if "head_of_school" in user["roles"]:
        return {"isDemo": LOCAL, "$or": [{"_id": unit_id}, {"parentId": unit_id}]}
    return {"isDemo": LOCAL, "_id": unit_id}


def can_admin_view(request, document):
    admin_scope(request)
    database = request.app.state.database
    user = database.users.find_one({"_id": document["observedTeacherId"], "isDemo": LOCAL}, {"departmentId": 1})
    department_id = user.get("departmentId") if user else None
    if not database.departments.find_one({"$and": [admin_department_filter(request), {"_id": department_id}]}, {"_id": 1}):
        # Administrators also see records whose teacher has no assigned unit.
        if "admin" not in workspace_user(request)["roles"]:
            raise HTTPException(403, "Observation access denied")


def observation_filter(request):
    user = require_teacher(request)
    return {"$or": [{"observerId": user["_id"]},
                    {"observedTeacherId": user["_id"], "status": {"$in": ["pending", "confirmed"]}}]}


def read_observation(request, document):
    user = require_teacher(request)
    if document["observerId"] != user["_id"] and not (
        document["observedTeacherId"] == user["_id"] and document["status"] in ("pending", "confirmed")
    ):
        raise HTTPException(403, "Observation access denied")


@router.get("/auth/login")
async def login(request: Request):
    if request.url.netloc != urlparse(BASE_URL).netloc:
        return RedirectResponse(f"{BASE_URL}/auth/login")
    request.session.clear()
    return await oauth.corporate.authorize_redirect(request, f"{BASE_URL}/auth/callback", prompt="login",
                                                      ui_locales={"RU":"ru","KZ":"kk","EN":"en"}[request_language(request)])


@router.get("/auth/callback")
async def callback(request: Request):
    try:
        token = await oauth.corporate.authorize_access_token(request)
        claims = dict(token.get("userinfo", {}))
        if not claims.get("email") and not (ENTRA and claims.get("preferred_username")):
            profile = await oauth.corporate.userinfo(token=token)
            if profile.get("sub") != claims.get("sub"):
                raise HTTPException(403, "UserInfo subject mismatch")
            claims.update(profile)
        subject = claims.get("sub")
        email = (claims.get("email") or (claims.get("preferred_username") if ENTRA else "") or "").lower()
        if not subject or claims.get("iss") != ISSUER or not email_allowed(request.app.state.database, LOCAL, email) or claims.get("email_verified") is False:
            raise HTTPException(403, "Corporate identity or email domain is invalid")
        users = request.app.state.database.users
        query = {"oidcSub": subject, "isDemo": LOCAL}
        if not LOCAL:
            query["oidcIssuer"] = ISSUER
        user = users.find_one(query)
        now = datetime.now(timezone.utc)
        if user is None and not LOCAL:
            user = users.find_one_and_update(query, {"$setOnInsert": {
                "email": email, "fullName": claims.get("name", email), "roles": ["teacher"],
                "isActive": True, "profileComplete": False, "createdAt": now,
            }}, upsert=True, return_document=ReturnDocument.AFTER)
        if not user or not user.get("isActive"):
            raise HTTPException(403, "Account is disabled or unavailable")
        event = audit_event(request, user, "login", "user", user["_id"], {"provider": "OIDC"}, at=now)
        updated = users.update_one({"_id": user["_id"], "isActive": True},
                                   {"$set": {"lastLoginAt": now}, "$push": {"auditOutbox": event}})
        if not updated.matched_count:
            raise HTTPException(403, "Account is disabled or unavailable")
        flush_audit(request.app.state.database, "users", user["_id"], event)
        request.session.clear()
        request.session["user_id"] = str(user["_id"])
        request.session["id_token"] = token["id_token"]
        return RedirectResponse("/app/")
    except OAuthError as error:
        request.session.clear()
        code = getattr(error, "error", None) or type(error).__name__
        description = getattr(error, "description", "") or ""
        aad_code = re.search(r"AADSTS[0-9]+", description)
        safe_code = aad_code.group() if aad_code else code
        logger.warning("OpenID Connect login failed: %s (%s)", code, safe_code)
        messages = {
            "mismatching_state": "Сессия входа истекла или был открыт другой адрес. Начните вход заново через localhost.",
            "invalid_client": "Microsoft отклонил секрет приложения. Проверьте значение Client Secret (Value), а также срок его действия.",
            "access_denied": "Microsoft не разрешил вход. Проверьте учетную запись и разрешения приложения.",
            "invalid_grant": "Код подтверждения Microsoft истёк или уже использован. Начните вход заново.",
            "consent_required": "Для приложения требуется согласие пользователя или администратора университета.",
        }
        message = messages.get(code, "Microsoft не смог завершить авторизацию. Передайте указанный ниже код ошибки.")
        language = request_language(request)
        return HTMLResponse(
            f"""<!doctype html><html lang="{language.lower()}"><meta charset="utf-8">
            <meta name="viewport" content="width=device-width, initial-scale=1"><title>{escape(translate('Ошибка входа', language))}</title>
            <body style="font-family:system-ui;max-width:580px;margin:60px auto;padding:20px;color:#183b3b">
            <h1>{escape(translate('Не удалось войти', language))}</h1><p>{escape(translate(message, language))}</p>
            <p>{escape(translate('Код ошибки', language))}: <code>{escape(safe_code)}</code></p>
            <a href="{escape(BASE_URL)}/auth/login">{escape(translate('Попробовать снова', language))}</a></body></html>""",
            status_code=401,
        )


def public_user(user):
    return {
        "_id": str(user["_id"]), "fullName": user["fullName"], "email": user["email"],
        "position": user.get("position", ""),
        "departmentId": str(user["departmentId"]) if user.get("departmentId") else "",
        "roles": user["roles"], "profileComplete": user.get("profileComplete", False), "uiLanguage": user.get("uiLanguage")
    }


@router.get("/api/auth/me")
def me(request: Request):
    try:
        user = current_user(request)
    except HTTPException:
        return {"user": None, "local": LOCAL}
    return {"local": LOCAL, "user": public_user(user)}


class LanguagePreference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    language: Literal["RU", "KZ", "EN"]


@router.put("/api/auth/language")
def update_language(request: Request, payload: LanguagePreference):
    user = current_user(request)
    check_origin(request)
    if user.get("uiLanguage") != payload.language:
        database = request.app.state.database
        event = audit_event(request, user, "update_language", "user", user["_id"], {"language": payload.language})
        database.users.update_one({"_id": user["_id"], "isActive": True},
                                  {"$set": {"uiLanguage": payload.language}, "$push": {"auditOutbox": event}})
        flush_audit(database, "users", user["_id"], event)
    return {"language": payload.language}


@router.get("/auth/logout")
async def logout(request: Request):
    user_id = request.session.get("user_id")
    if user_id:
        try:
            database = request.app.state.database
            user = database.users.find_one({"_id": ObjectId(user_id), "isDemo": LOCAL})
            if user:
                event = audit_event(request, user, "logout", "user", user["_id"])
                database.users.update_one({"_id": user["_id"]}, {"$push": {"auditOutbox": event}})
                flush_audit(database, "users", user["_id"], event)
        except PyMongoError:
            logger.warning("Logout audit could not be queued.")
    token = request.session.pop("id_token", None)
    request.session.clear()
    metadata = await oauth.corporate.load_server_metadata()
    endpoint = metadata.get("end_session_endpoint")
    if endpoint and token:
        return RedirectResponse(endpoint + "?" + urlencode({"id_token_hint": token, "post_logout_redirect_uri": f"{BASE_URL}/app/"}))
    return RedirectResponse("/app/")
