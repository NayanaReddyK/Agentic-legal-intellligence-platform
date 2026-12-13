"""Thin DocuSign eSignature REST client using the JWT grant.

Defaults to the DocuSign developer (demo) environment. All credentials come from
environment variables; nothing is hardcoded.
"""

from __future__ import annotations

import base64
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import jwt
import requests
from dotenv import load_dotenv

load_dotenv()

DEFAULT_BASE_PATH = "https://demo.docusign.net/restapi"
DEFAULT_OAUTH_HOST = "account-d.docusign.com"
REQUIRED_ENV = (
    "DOCUSIGN_INTEGRATION_KEY",
    "DOCUSIGN_USER_ID",
    "DOCUSIGN_ACCOUNT_ID",
    "DOCUSIGN_PRIVATE_KEY_PATH",
)
_TIMEOUT = 30

# Anchors are the white /sn{i}/ and /ds{i}/ runs in the signing DOCX. The sign-here anchor sits at
# the start of the signature line; the signed stamp grows upward from it into the blank space
# reserved above that line, so it is nudged up to sit on the line rather than across it.
SIGN_HERE_ANCHOR_X_OFFSET = 0
SIGN_HERE_ANCHOR_Y_OFFSET = -20
DATE_SIGNED_ANCHOR_X_OFFSET = 0
DATE_SIGNED_ANCHOR_Y_OFFSET = 0


def _anchor_tab(anchor: str, x_offset: int, y_offset: int) -> dict[str, str]:
    return {
        "anchorString": anchor,
        "anchorUnits": "pixels",
        "anchorXOffset": str(x_offset),
        "anchorYOffset": str(y_offset),
        "anchorIgnoreIfNotPresent": "false",
    }


class DocuSignNotConfigured(RuntimeError):
    """Required DocuSign environment variables are missing."""


class DocuSignError(RuntimeError):
    """DocuSign rejected a request or could not be reached."""


@dataclass(frozen=True)
class DocuSignConfig:
    integration_key: str
    user_id: str
    account_id: str
    private_key_path: str
    base_path: str
    oauth_host: str


def load_config() -> DocuSignConfig | None:
    values = {name: os.getenv(name, "").strip() for name in REQUIRED_ENV}
    if not all(values.values()) or not Path(values["DOCUSIGN_PRIVATE_KEY_PATH"]).is_file():
        return None
    return DocuSignConfig(
        integration_key=values["DOCUSIGN_INTEGRATION_KEY"],
        user_id=values["DOCUSIGN_USER_ID"],
        account_id=values["DOCUSIGN_ACCOUNT_ID"],
        private_key_path=values["DOCUSIGN_PRIVATE_KEY_PATH"],
        base_path=(os.getenv("DOCUSIGN_BASE_PATH") or DEFAULT_BASE_PATH).strip().rstrip("/"),
        oauth_host=(os.getenv("DOCUSIGN_OAUTH_HOST") or DEFAULT_OAUTH_HOST).strip().removeprefix("https://").rstrip("/"),
    )


def is_configured() -> bool:
    return load_config() is not None


class DocuSignClient:
    def __init__(self, config: DocuSignConfig) -> None:
        self.config = config
        self._token = ""
        self._token_expires_at = 0.0

    def _access_token(self) -> str:
        if self._token and time.time() < self._token_expires_at - 60:
            return self._token
        cfg = self.config
        now = int(time.time())
        private_key = Path(cfg.private_key_path).read_text(encoding="utf-8")
        assertion = jwt.encode(
            {
                "iss": cfg.integration_key,
                "sub": cfg.user_id,
                "aud": cfg.oauth_host,
                "iat": now,
                "exp": now + 3600,
                "scope": "signature impersonation",
            },
            private_key,
            algorithm="RS256",
        )
        try:
            res = requests.post(
                f"https://{cfg.oauth_host}/oauth/token",
                data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion},
                timeout=_TIMEOUT,
            )
        except requests.RequestException as exc:
            raise DocuSignError(f"DocuSign authentication request failed: {exc}") from exc
        body = _json(res)
        if res.status_code != 200:
            if body.get("error") == "consent_required":
                raise DocuSignError(
                    "DocuSign consent is required for this integration key; open the OAuth consent URL "
                    "once as the impersonated user, then retry."
                )
            raise DocuSignError(f"DocuSign authentication failed ({res.status_code}): {body.get('error', res.text[:200])}")
        self._token = str(body["access_token"])
        self._token_expires_at = time.time() + int(body.get("expires_in", 3600))
        return self._token

    def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        url = f"{self.config.base_path}/v2.1/accounts/{self.config.account_id}{path}"
        headers = {"Authorization": f"Bearer {self._access_token()}", "Accept": "application/json"}
        try:
            res = requests.request(method, url, headers=headers, timeout=_TIMEOUT, **kwargs)
        except requests.RequestException as exc:
            raise DocuSignError(f"DocuSign request failed: {exc}") from exc
        body = _json(res)
        if res.status_code >= 400:
            msg = body.get("message") or body.get("errorCode") or res.text[:200]
            raise DocuSignError(f"DocuSign error ({res.status_code}): {msg}")
        return body

    def create_envelope(
        self,
        *,
        document_bytes: bytes,
        document_name: str,
        email_subject: str,
        signers: list[dict[str, str]],
    ) -> dict[str, Any]:
        """Send a DOCX as an envelope. Signer i signs at the ``/sn{i}/`` anchor in the document."""
        envelope = {
            "emailSubject": email_subject[:100],
            "status": "sent",
            "documents": [
                {
                    "documentBase64": base64.b64encode(document_bytes).decode("ascii"),
                    "name": document_name[:100],
                    "fileExtension": "docx",
                    "documentId": "1",
                }
            ],
            "recipients": {
                "signers": [
                    {
                        "email": s["email"],
                        "name": s["name"],
                        "recipientId": str(i),
                        "routingOrder": "1",
                        "tabs": {
                            "signHereTabs": [
                                _anchor_tab(f"/sn{i}/", SIGN_HERE_ANCHOR_X_OFFSET, SIGN_HERE_ANCHOR_Y_OFFSET)
                            ],
                            "dateSignedTabs": [
                                _anchor_tab(f"/ds{i}/", DATE_SIGNED_ANCHOR_X_OFFSET, DATE_SIGNED_ANCHOR_Y_OFFSET)
                            ],
                        },
                    }
                    for i, s in enumerate(signers, start=1)
                ]
            },
        }
        body = self._request("POST", "/envelopes", json=envelope)
        return {
            "envelope_id": str(body["envelopeId"]),
            "status": str(body.get("status") or "sent"),
            "status_changed_at": body.get("statusDateTime"),
        }

    def get_envelope(self, envelope_id: str) -> dict[str, Any]:
        body = self._request("GET", f"/envelopes/{envelope_id}")
        return {
            "envelope_id": envelope_id,
            "status": str(body.get("status") or ""),
            "status_changed_at": body.get("statusChangedDateTime"),
            "completed_at": body.get("completedDateTime"),
        }


_client: DocuSignClient | None = None


def get_client() -> DocuSignClient:
    """Return a client for the current env config, reusing the cached access token when unchanged."""
    global _client
    config = load_config()
    if config is None:
        raise DocuSignNotConfigured(
            "E-signature is not configured. Set " + ", ".join(REQUIRED_ENV) + " and point the key path at an existing file."
        )
    if _client is None or _client.config != config:
        _client = DocuSignClient(config)
    return _client


def _json(res: requests.Response) -> dict[str, Any]:
    try:
        body = res.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}
