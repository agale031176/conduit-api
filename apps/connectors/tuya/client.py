import hashlib
import hmac
import json
import time
import uuid
from urllib.parse import urlencode

import requests
from django.conf import settings

from apps.connectors.tuya.errors import (
    TuyaAuthError,
    TuyaClientError,
    TuyaError,
    TuyaNetworkError,
    TuyaServerError,
    TuyaTimeoutError,
)

TUYA_AUTH_FAILURE_CODES = {1010}


def _sha256_hex(data: str) -> str:
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def sign_request(
    *,
    client_id,
    client_secret,
    method,
    path,
    query,
    body,
    t,
    nonce,
    access_token=None,
):
    """Build the Tuya HMAC-SHA256 signature.

    Token-management calls sign client_id + t + nonce; business calls also
    include the access token after client_id.
    """
    if query:
        url = f"{path}?{urlencode(sorted(query.items()))}"
    else:
        url = path
    body_text = body or ""
    string_to_sign = f"{method}\n{_sha256_hex(body_text)}\n\n{url}"
    prefix = client_id + (access_token or "")
    message = f"{prefix}{t}{nonce}{string_to_sign}"
    return (
        hmac.new(client_secret.encode("utf-8"), message.encode("utf-8"), hashlib.sha256)
        .hexdigest()
        .upper()
    )


class TuyaClient:
    def __init__(self, *, base_url=None, client_id=None, client_secret=None):
        self.base_url = (base_url or settings.TUYA_API_BASE_URL).rstrip("/")
        self.client_id = client_id or settings.TUYA_CLIENT_ID
        self.client_secret = client_secret or settings.TUYA_CLIENT_SECRET
        self.timeout = settings.TUYA_REQUEST_TIMEOUT_SECONDS
        self.max_attempts = settings.TUYA_MAX_ATTEMPTS

    # Token endpoints
    def exchange_code(self, code):
        return self._request(
            "GET", "/v1.0/token", query={"grant_type": 1, "code": code}
        )

    def refresh_token(self, refresh_token):
        return self._request("GET", f"/v1.0/token/{refresh_token}")

    # Business endpoints
    def list_user_devices(self, access_token, uid):
        return self._request(
            "GET", f"/v1.0/users/{uid}/devices", access_token=access_token
        )

    def get_device_status(self, access_token, device_id):
        return self._request(
            "GET", f"/v1.0/devices/{device_id}/status", access_token=access_token
        )

    def send_commands(self, access_token, device_id, commands):
        return self._request(
            "POST",
            f"/v1.0/devices/{device_id}/commands",
            access_token=access_token,
            body={"commands": commands},
        )

    def _request(self, method, path, *, query=None, body=None, access_token=None):
        body_text = json.dumps(body, separators=(",", ":")) if body is not None else ""
        attempt = 0
        while True:
            attempt += 1
            try:
                return self._send(
                    method,
                    path,
                    query=query,
                    body_text=body_text,
                    access_token=access_token,
                )
            except TuyaError as exc:
                if not exc.transient or attempt >= self.max_attempts:
                    raise
                time.sleep(0.5 * (2 ** (attempt - 1)))

    def _send(self, method, path, *, query, body_text, access_token):
        t = str(int(time.time() * 1000))
        nonce = uuid.uuid4().hex
        sign = sign_request(
            client_id=self.client_id,
            client_secret=self.client_secret,
            method=method,
            path=path,
            query=query or {},
            body=body_text,
            t=t,
            nonce=nonce,
            access_token=access_token,
        )
        headers = {
            "client_id": self.client_id,
            "sign": sign,
            "sign_method": "HMAC-SHA256",
            "t": t,
            "nonce": nonce,
        }
        if access_token:
            headers["access_token"] = access_token
        if body_text:
            headers["Content-Type"] = "application/json"

        url = f"{self.base_url}{path}"
        try:
            response = requests.request(
                method,
                url,
                params=query or None,
                data=body_text or None,
                headers=headers,
                timeout=self.timeout,
            )
        except requests.Timeout as exc:
            raise TuyaTimeoutError("Tuya request timed out") from exc
        except requests.RequestException as exc:
            raise TuyaNetworkError("Tuya network error") from exc

        return self._parse(response)

    def _parse(self, response):
        status = response.status_code
        if status in (401, 403):
            raise TuyaAuthError("Tuya rejected the credentials", status_code=status)
        if status >= 500:
            raise TuyaServerError("Tuya server error", status_code=status)
        if status >= 400:
            raise TuyaClientError("Tuya rejected the request", status_code=status)

        try:
            payload = response.json()
        except ValueError as exc:
            raise TuyaServerError(
                "Tuya returned a non-JSON response", status_code=status
            ) from exc

        if not payload.get("success", False):
            code = payload.get("code")
            message = payload.get("msg") or "Tuya request failed"
            if code in TUYA_AUTH_FAILURE_CODES:
                raise TuyaAuthError(message, code=code, status_code=status)
            raise TuyaClientError(message, code=code, status_code=status)
        return payload.get("result")
