"""Mint short-lived tagged Tailscale auth keys from an OAuth client."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Mapping, Protocol


class TailscaleError(RuntimeError):
    """A sanitized Tailscale API failure."""


class HttpTransport(Protocol):
    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        body: bytes | None,
        timeout: float,
    ) -> tuple[int, Mapping[str, str], bytes]: ...


class UrllibTransport:
    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        body: bytes | None,
        timeout: float,
    ) -> tuple[int, Mapping[str, str], bytes]:
        request = urllib.request.Request(
            url, data=body, headers=dict(headers), method=method.upper()
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.status, dict(response.headers.items()), response.read()
        except urllib.error.HTTPError as response:
            return response.code, dict(response.headers.items()), response.read()
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise TailscaleError("Tailscale API request failed") from exc


@dataclass
class TailscaleKeyMinter:
    client_id: str
    client_secret: str
    tag: str = "tag:gpu-lease"
    tailnet: str = "-"
    base_url: str = "https://api.tailscale.com"
    transport: HttpTransport | None = None
    timeout: float = 30.0

    def __post_init__(self) -> None:
        if not self.client_id.strip() or not self.client_secret.strip():
            raise ValueError("Tailscale OAuth client ID and secret are required")
        if not self.tag.startswith("tag:"):
            raise ValueError("Tailscale tag must look like tag:gpu-lease")
        self.transport = self.transport or UrllibTransport()
        self.base_url = self.base_url.rstrip("/")

    def mint(self, *, description: str) -> str:
        token = self._access_token()
        payload = {
            "capabilities": {
                "devices": {
                    "create": {
                        "reusable": False,
                        "ephemeral": True,
                        "preauthorized": True,
                        "tags": [self.tag],
                    }
                }
            },
            "expirySeconds": 3600,
            "description": description[:200],
        }
        status, _headers, body = self.transport.request(
            "POST",
            f"{self.base_url}/api/v2/tailnet/{urllib.parse.quote(self.tailnet, safe='')}/keys",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            body=json.dumps(payload).encode("utf-8"),
            timeout=self.timeout,
        )
        data = _json(body)
        if status not in {200, 201}:
            raise TailscaleError(
                f"Tailscale key creation failed ({status}): {_message(data)}"
            )
        key = data.get("key") if isinstance(data, dict) else None
        if not isinstance(key, str) or not key.startswith("tskey-"):
            raise TailscaleError("Tailscale returned no auth key")
        return key

    def _access_token(self) -> str:
        form = urllib.parse.urlencode(
            {
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "tags": self.tag,
            }
        ).encode("ascii")
        status, _headers, body = self.transport.request(
            "POST",
            f"{self.base_url}/api/v2/oauth/token",
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
            },
            body=form,
            timeout=self.timeout,
        )
        data = _json(body)
        if status != 200:
            raise TailscaleError(
                f"Tailscale OAuth token failed ({status}): {_message(data)}"
            )
        token = data.get("access_token") if isinstance(data, dict) else None
        if not isinstance(token, str) or not token:
            raise TailscaleError("Tailscale OAuth returned no access token")
        return token


def _json(body: bytes) -> Any:
    try:
        return json.loads(body.decode("utf-8")) if body else {}
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TailscaleError("Tailscale returned invalid JSON") from exc


def _message(data: Any) -> str:
    if isinstance(data, dict):
        value = data.get("message") or data.get("error") or data.get("error_description")
        if isinstance(value, str) and value:
            return value[:300]
    return "request failed"
