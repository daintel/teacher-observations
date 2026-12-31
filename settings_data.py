import os


def system_settings(database, is_demo):
    default_domain = os.getenv("OIDC_EMAIL_DOMAIN", "example.test" if is_demo else "").lower()
    stored = database.system_settings.find_one({"isDemo": is_demo}) or {}
    return {"approvalDays": stored.get("approvalDays", 5),
            "emailDomains": stored.get("emailDomains", [default_domain]),
            "revision": stored.get("revision", 0)}


def email_allowed(database, is_demo, email):
    local, separator, domain = email.lower().rpartition("@")
    return bool(local and separator and domain in system_settings(database, is_demo)["emailDomains"])


def template_scope(is_demo):
    return {"$or": [{"isDemo": is_demo}, {"isDemo": {"$exists": False}}]}


def current_template(database, is_demo):
    return database.templates.find_one({**template_scope(is_demo), "status": "published"}, sort=[("version", -1)])
