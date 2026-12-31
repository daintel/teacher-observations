import os
from dataclasses import dataclass
from urllib.parse import quote, urlparse

import httpx

from auth_api import BASE_URL, CLIENT_ID, CLIENT_SECRET, ISSUER, LOCAL


@dataclass(frozen=True)
class MailResult:
    status: str
    retry_after: int = 0


class OutlookMailer:
    def __init__(self, client=None):
        self.sender = os.getenv("GRAPH_MAILBOX", "").strip()
        self.tenant = os.getenv("GRAPH_TENANT_ID", urlparse(ISSUER).path.strip("/").split("/")[0])
        self.client_id = os.getenv("GRAPH_CLIENT_ID", CLIENT_ID)
        self.secret = os.getenv("GRAPH_CLIENT_SECRET", CLIENT_SECRET)
        self.link = os.getenv("NOTIFICATION_APP_URL", BASE_URL).rstrip("/") + "/app/"
        self.client = client

    @property
    def enabled(self):
        return not LOCAL and bool(self.sender and self.tenant and self.client_id and self.secret)

    def send(self, recipient, subject, message):
        if not self.enabled:
            return MailResult("not_configured")
        client = self.client or httpx.Client(timeout=15)
        try:
            try:
                token = client.post(
                    f"https://login.microsoftonline.com/{quote(self.tenant, safe='')}/oauth2/v2.0/token",
                    data={"grant_type": "client_credentials", "client_id": self.client_id,
                          "client_secret": self.secret, "scope": "https://graph.microsoft.com/.default"},
                )
                if token.status_code != 200:
                    return MailResult("retry", 300) if token.status_code in (429, 500, 502, 503, 504) else MailResult("authorization_required")
                access_token = token.json().get("access_token")
                if not access_token:
                    return MailResult("authorization_required")
            except (httpx.RequestError, ValueError):
                # The message has not been submitted to Graph and can be retried.
                return MailResult("retry", 300)
            try:
                result = client.post(
                    "https://graph.microsoft.com/v1.0/users/" + quote(self.sender, safe="") + "/sendMail",
                    headers={"Authorization": "Bearer " + access_token},
                    json={"message": {"subject": subject,
                                      "body": {"contentType": "Text", "content": message + "\n\n" + self.link},
                                      "toRecipients": [{"emailAddress": {"address": recipient}}]},
                          "saveToSentItems": True},
                )
            except httpx.RequestError:
                # The request may have reached Exchange. Flag it for manual review
                # rather than risk sending the same message repeatedly.
                return MailResult("delivery_unknown")
            if result.status_code == 202:
                return MailResult("accepted")
            if result.status_code in (401, 403):
                return MailResult("authorization_required")
            if result.status_code == 429:
                delay = result.headers.get("Retry-After", "60")
                return MailResult("retry", min(3600, max(30, int(delay))) if delay.isdigit() else 60)
            if result.status_code >= 500:
                return MailResult("delivery_unknown")
            return MailResult("rejected")
        finally:
            if self.client is None:
                client.close()
