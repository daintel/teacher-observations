import asyncio
import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Request
from pymongo import ReturnDocument
from pymongo.errors import PyMongoError

from auth_api import LOCAL, current_user, check_origin
from outlook_mail import OutlookMailer
from ui_localization import language_code, request_language
from settings_data import email_allowed

logger = logging.getLogger("uvicorn.error")
router = APIRouter(prefix="/api/notifications", tags=["Notifications"])

EVENTS = {
    "pending": ("incoming", "observedTeacherId"),
    "confirmed": ("confirmed", "observerId"),
    "returned": ("returned", "observerId"),
    "recalled": ("recalled", "observedTeacherId"),
}

MESSAGES = {
    "RU": {
        "incoming": ("Новый лист на согласование", "Лист {number} ожидает вашей подписи."),
        "confirmed": ("Лист подтверждён", "Посещённый преподаватель подтвердил лист {number}."),
        "returned": ("Лист возвращён", "Лист {number} возвращён на исправление."),
        "recalled": ("Лист отозван", "Наблюдатель отозвал лист {number}."),
        "reminder": ("Срок согласования скоро истекает", "До срока ответа по листу {number} остался один день."),
    },
    "KZ": {
        "incoming": ("Келісуге жаңа парақ", "{number} парағы сіздің қол қоюыңызды күтуде."),
        "confirmed": ("Парақ расталды", "Оқытушы {number} парағын растады."),
        "returned": ("Парақ қайтарылды", "{number} парағы түзетуге қайтарылды."),
        "recalled": ("Парақ кері қайтарылды", "Бақылаушы {number} парағын кері қайтарып алды."),
        "reminder": ("Келісу мерзімі аяқталуға жақын", "{number} парағына жауап беруге бір күн қалды."),
    },
    "EN": {
        "incoming": ("New observation for approval", "Observation {number} is awaiting your signature."),
        "confirmed": ("Observation confirmed", "The observed instructor confirmed observation {number}."),
        "returned": ("Observation returned", "Observation {number} was returned for correction."),
        "recalled": ("Observation recalled", "The observer recalled observation {number}."),
        "reminder": ("Approval deadline approaching", "One day remains to respond to observation {number}."),
    },
}


def indexes(database):
    database.notifications.create_index([("recipientId", 1), ("isDemo", 1), ("createdAt", -1)])
    database.notifications.create_index([("emailStatus", 1), ("nextAttemptAt", 1), ("isDemo", 1)])
    if OutlookMailer().enabled:
        # A restart after granting the configured mailbox permission retries rejected authorization.
        database.notifications.update_many(
            {"isDemo": False, "emailStatus": "authorization_required"},
            {"$set": {"emailStatus": "queued", "attempts": 0, "nextAttemptAt": now_utc()}},
        )


def now_utc():
    return datetime.now(timezone.utc)


def enqueue(database, document, kind, recipient_id, key, moment):
    recipient = database.users.find_one({"_id": recipient_id, "isDemo": document["isDemo"]}, {"uiLanguage": 1})
    language = language_code(recipient.get("uiLanguage") if recipient and recipient.get("uiLanguage") else document.get("language"))
    title, text = MESSAGES[language][kind]
    # The in-app event is persisted even if an email address or permission is unavailable.
    database.notifications.update_one(
        {"_id": key},
        {"$setOnInsert": {"recipientId": recipient_id, "observationId": document["_id"],
                          "number": document["number"], "kind": kind, "language": language, "title": title,
                          "message": text.format(number=document["number"]), "createdAt": moment,
                          "readAt": None, "isDemo": document["isDemo"],
                          "emailStatus": "demo_only" if document["isDemo"] else "queued",
                          "attempts": 0, "nextAttemptAt": moment}},
        upsert=True,
    )


def process_event(database, document, event):
    mapping = EVENTS.get(event.get("toStatus"))
    event_id = event.get("eventId")
    if not mapping or not event_id:
        return
    kind, recipient_field = mapping
    enqueue(database, document, kind, document[recipient_field], str(event_id), event["at"])
    # Only metadata is updated here. The signed content and revision remain unchanged.
    database.observations.update_one({"_id": document["_id"]}, {"$addToSet": {"notificationEventIds": event_id}})


def notify_after_change(database, document, event):
    try:
        process_event(database, document, event)
    except PyMongoError:
        logger.warning("Notification queue write failed; background recovery will retry.")


def recover_events(database):
    pending = {
        "isDemo": LOCAL,
        "$expr": {"$gt": [{"$size": {"$setDifference": [
            {"$ifNull": ["$statusHistory.eventId", []]},
            {"$ifNull": ["$notificationEventIds", []]},
        ]}}, 0]},
    }
    for document in database.observations.find(pending, {
        "number": 1, "isDemo": 1, "language": 1, "observerId": 1, "observedTeacherId": 1,
        "statusHistory": 1, "notificationEventIds": 1,
    }):
        processed = set(document.get("notificationEventIds", []))
        for event in document.get("statusHistory", []):
            if event.get("eventId") and event["eventId"] not in processed:
                process_event(database, document, event)


def enqueue_reminders(database, moment):
    query = {"isDemo": LOCAL, "status": "pending",
             "deadline": {"$gt": moment, "$lte": moment + timedelta(days=1)}}
    for document in database.observations.find(query, {"isDemo": 1, "number": 1, "language": 1,
                                                     "observedTeacherId": 1, "deadline": 1}):
        key = "reminder:" + str(document["_id"]) + ":" + document["deadline"].isoformat()
        enqueue(database, document, "reminder", document["observedTeacherId"], key, moment)


def deliver_emails(database, mailer, moment):
    if not mailer.enabled:
        return
    # A stranded sending state is ambiguous. Preserve it for review.
    database.notifications.update_many(
        {"isDemo": False, "emailStatus": "sending", "startedAt": {"$lt": moment - timedelta(minutes=10)}},
        {"$set": {"emailStatus": "delivery_unknown"}},
    )
    for _ in range(20):
        entry = database.notifications.find_one_and_update(
            {"isDemo": False, "emailStatus": {"$in": ["queued", "retry"]},
             "nextAttemptAt": {"$lte": moment}, "attempts": {"$lt": 5}},
            {"$set": {"emailStatus": "sending", "startedAt": moment}, "$inc": {"attempts": 1}},
            sort=[("createdAt", 1)], return_document=ReturnDocument.AFTER,
        )
        if not entry:
            return
        recipient = database.users.find_one({"_id": entry["recipientId"], "isDemo": False, "isActive": True}, {"email": 1})
        if entry["kind"] == "reminder":
            still_pending = database.observations.find_one({"_id": entry["observationId"], "status": "pending",
                                                           "deadline": {"$gt": now_utc()}}, {"_id": 1})
            if not still_pending:
                database.notifications.update_one({"_id": entry["_id"]}, {"$set": {"emailStatus": "cancelled"}})
                continue
        if not recipient or not email_allowed(database, False, recipient.get("email", "")):
            fields = {"emailStatus": "recipient_unavailable"}
        else:
            result = mailer.send(recipient["email"], entry["title"], entry["message"])
            status = "rejected" if result.status == "retry" and entry["attempts"] >= 5 else result.status
            fields = {"emailStatus": status, "emailUpdatedAt": now_utc()}
            if status == "accepted":
                fields["emailAcceptedAt"] = now_utc()
            if status == "retry":
                fields["nextAttemptAt"] = now_utc() + timedelta(seconds=result.retry_after)
        database.notifications.update_one({"_id": entry["_id"], "emailStatus": "sending"}, {"$set": fields})


def process_notifications(database):
    moment = now_utc()
    recover_events(database)
    enqueue_reminders(database, moment)
    deliver_emails(database, OutlookMailer(), moment)


async def notification_worker(database, stop):
    while not stop.is_set():
        try:
            await asyncio.to_thread(process_notifications, database)
        except Exception:
            logger.exception("Notification background processing failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=20)
        except TimeoutError:
            pass


def serialize(item, language):
    kind = item["kind"]
    if kind in MESSAGES[language]:
        title, message = MESSAGES[language][kind]
        message = message.format(number=item["number"])
    elif kind == "report_ready":
        title, message = {
            "RU": ("Отчёт готов", "Общий отчёт по взаимопосещениям сформирован."),
            "KZ": ("Есеп дайын", "Өзара сабаққа қатысу бойынша жалпы есеп қалыптастырылды."),
            "EN": ("Report ready", "The classroom observation report is ready."),
        }[language]
    else:
        title, message = item["title"], item["message"]
    return {"id": item["_id"], "observationId": str(item["observationId"]) if item.get("observationId") else None,
            "reportId": str(item["reportId"]) if item.get("reportId") else None, "number": item["number"],
            "kind": kind, "title": title, "message": message,
            "createdAt": item["createdAt"].isoformat(),
            "readAt": item["readAt"].isoformat() if item.get("readAt") else None,
            "emailStatus": item["emailStatus"]}


@router.get("")
def list_notifications(request: Request):
    user = current_user(request)
    database = request.app.state.database
    query = {"recipientId": user["_id"], "isDemo": LOCAL}
    items = database.notifications.find(query).sort("createdAt", -1).limit(100)
    return {"items": [serialize(item, request_language(request)) for item in items],
            "unread": database.notifications.count_documents({**query, "readAt": None}),
            "outlookConfigured": OutlookMailer().enabled}


@router.post("/read-all")
def read_all(request: Request):
    user = current_user(request)
    check_origin(request)
    request.app.state.database.notifications.update_many(
        {"recipientId": user["_id"], "isDemo": LOCAL, "readAt": None},
        {"$set": {"readAt": now_utc()}},
    )
    return {"ok": True}


@router.post("/{notification_id}/read")
def read_one(request: Request, notification_id: str):
    user = current_user(request)
    check_origin(request)
    result = request.app.state.database.notifications.update_one(
        {"_id": notification_id, "recipientId": user["_id"], "isDemo": LOCAL},
        [{"$set": {"readAt": {"$ifNull": ["$readAt", now_utc()]}}}],
    )
    if not result.matched_count:
        raise HTTPException(404, "Уведомление не найдено.")
    return {"ok": True}
