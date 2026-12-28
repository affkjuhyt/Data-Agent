"""Calls from the api to a model provider: a test chat, its model list, its key in OpenBao.

The request shape follows the provider's `api_style` (openai_compatible, anthropic_messages,
google_genai), never its vendor name. A frontier endpoint is reached only at a public address
checked beforehand and pinned for the connection; no redirect is followed, since it would carry the
key to a host nobody approved. Errors are worded for the admin and never carry the key or the
provider's reply body.
"""

from __future__ import annotations

import contextlib
import http.client
import ipaddress
import json
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any

from libs.dataagent_db.models import governance
from services.api.kernel import openbao
from services.api.kernel.problems import FieldError, Problem

TEST_PROMPT = "Reply with exactly the word OK."
TIMEOUT_S = 15
_SECRET_SEGMENT = re.compile(r"^[A-Za-z0-9._-]+$")


class ProviderUnavailable(Exception):
    """Why the provider could not be used, in words for the admin."""


def providers_prefix(org_id: uuid.UUID) -> str:
    return f"secret/tenants/{org_id}/providers/"


def tenant_secret_ref(ref: str, org_id: uuid.UUID) -> str:
    """An OpenBao path under the organisation's own providers/ prefix.

    The api reads OpenBao with one AppRole for every organisation, so a path outside the caller's
    prefix would send another tenant's key to an endpoint the caller chose."""
    prefix = providers_prefix(org_id)
    rest = ref[len(prefix) :] if ref.startswith(prefix) else ""
    if not rest or any(s in (".", "..") or not _SECRET_SEGMENT.match(s) for s in rest.split("/")):
        raise Problem(
            422,
            "validation_failed",
            f"secret_ref is an OpenBao path under {prefix} of your organisation.",
            errors=[FieldError(field="secret_ref", code="invalid", message=f"under {prefix}")],
        )
    return ref


def public_address(url: str) -> str | None:
    """The address a frontier endpoint is reached at, when it is an https host whose every
    address is on the public internet (never loopback, private, link-local or reserved, which
    would turn the probe into a way in); None otherwise."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        return None
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or 443, proto=socket.IPPROTO_TCP)
    except OSError:
        return None
    addresses = [str(info[4][0]) for info in infos]
    if not addresses or not all(ipaddress.ip_address(a).is_global for a in addresses):
        return None
    return addresses[0]


def public_https(url: str) -> bool:
    return public_address(url) is not None


# ---------------------------------------------------------------- the key


def _kv_path(ref: str) -> tuple[str, str]:
    parts = ref.strip().strip("/").split("/", 2)
    if len(parts) == 3 and parts[1] == "data":
        return parts[0], parts[2]
    if len(parts) >= 2:
        return parts[0], "/".join(parts[1:])
    raise ProviderUnavailable("Đường khoá của provider không phải đường KV của OpenBao.")


def _vault() -> openbao.OpenBao:
    vault = openbao.vault()
    if vault is None:
        raise ProviderUnavailable("api chưa được cấu hình OpenBao để đọc, ghi khoá provider.")
    return vault


def secret_value(secret_ref: str | None) -> str | None:
    if not secret_ref:
        return None
    mount, path = _kv_path(secret_ref)
    try:
        data = _vault().read_kv(path, mount=mount)
    except openbao.OpenBaoError as exc:
        raise ProviderUnavailable("Không đọc được khoá của provider từ OpenBao.") from exc
    value = data.get("api_key") or data.get("token") or data.get("value")
    if not isinstance(value, str) or not value:
        raise ProviderUnavailable("Khoá của provider trong OpenBao không có trường api_key.")
    return value


def store_key(org_id: uuid.UUID, provider_id: uuid.UUID, version: uuid.UUID, api_key: str) -> str:
    """Write the key at a fresh path of the provider's own folder and return that path. A fresh
    path per write: the row adopts it only once the change is allowed, and the path differing is
    what makes the re-approval trigger switch a frontier provider off."""
    ref = f"{providers_prefix(org_id)}{provider_id}/key-{version}"
    mount, path = _kv_path(ref)
    try:
        _vault().write_kv(path, {"api_key": api_key}, mount=mount)
    except openbao.OpenBaoError as exc:
        raise ProviderUnavailable(
            "OpenBao không nhận khoá (api cần quyền ghi providers/)."
        ) from exc
    return ref


def forget_key(org_id: uuid.UUID, provider_id: uuid.UUID, ref: str | None) -> None:
    """Purge a replaced key, when it was one this api wrote for the provider."""
    if not ref or not ref.startswith(f"{providers_prefix(org_id)}{provider_id}/"):
        return
    mount, path = _kv_path(ref)
    # An old key left behind is unreachable: no row names it any more.
    with contextlib.suppress(openbao.OpenBaoError, ProviderUnavailable):
        _vault().purge_kv(path, mount=mount)


# ---------------------------------------------------------------- transport


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPS to an address checked beforehand, with TLS and SNI still for the host name.

    Resolving again at connect time would let a DNS answer that changed since the check (DNS
    rebinding) send the provider key to an internal address."""

    def __init__(self, host: str, address: str, port: int | None, timeout: float) -> None:
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self._address = address

    def connect(self) -> None:
        sock = socket.create_connection((self._address, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)  # type: ignore[attr-defined]


class _Status(Exception):
    def __init__(self, status: int) -> None:
        self.status = status


def request_pinned(
    method: str, url: str, address: str, body: bytes | None, headers: dict[str, str]
) -> Any:
    parts = urllib.parse.urlsplit(url)
    assert parts.hostname is not None
    conn = _PinnedHTTPSConnection(parts.hostname, address, parts.port, timeout=TIMEOUT_S)
    try:
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        if response.status >= 300:
            raise _Status(response.status)
        return json.loads(response.read())
    finally:
        conn.close()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _reason(exc: BaseException) -> str:
    status = exc.status if isinstance(exc, _Status) else getattr(exc, "code", None)
    if isinstance(status, int):
        if status in (401, 403):
            return f"Khoá API bị từ chối (HTTP {status}): kiểm tra khoá và quyền của khoá."
        if status == 404:
            return "Không tìm thấy (HTTP 404): kiểm tra địa chỉ endpoint hoặc tên model."
        if status == 429:
            return "Vượt hạn mức gọi hoặc hết tín dụng (HTTP 429)."
        if status < 400:
            return (
                f"Provider chuyển hướng (HTTP {status}); hệ thống không theo để giữ an toàn khoá."
            )
        if status >= 500:
            return f"Provider đang lỗi (HTTP {status}); thử lại sau."
        return f"Provider từ chối yêu cầu (HTTP {status}): kiểm tra tên model và endpoint."
    if isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, BaseException):
        return _reason(exc.reason)
    if isinstance(exc, TimeoutError):
        return f"Provider không trả lời trong {TIMEOUT_S} giây."
    if isinstance(exc, ssl.SSLError):
        return "Lỗi chứng chỉ TLS của endpoint."
    if isinstance(exc, ValueError):
        return "Provider trả lời không phải JSON hợp lệ."
    return "Không kết nối được tới endpoint của provider."


def _call(
    provider: governance.ModelProvider,
    method: str,
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any] | None = None,
) -> Any:
    body = json.dumps(payload).encode() if payload is not None else None
    pinned = None
    if provider.kind == "frontier":
        pinned = public_address(url)
        if pinned is None:
            raise ProviderUnavailable(
                "Endpoint frontier phải là máy https trên internet công cộng."
            )
    try:
        if pinned is not None:
            return request_pinned(method, url, pinned, body, headers)
        # On-prem endpoints are internal by design.
        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        with _OPENER.open(request, timeout=TIMEOUT_S) as response:
            return json.loads(response.read())
    except (OSError, ValueError, _Status, urllib.error.URLError, http.client.HTTPException) as exc:
        raise ProviderUnavailable(_reason(exc)) from exc


def _secret_of(provider: governance.ModelProvider) -> str | None:
    if provider.secret_ref is not None:
        try:
            tenant_secret_ref(provider.secret_ref, provider.org_id)
        except Problem as exc:
            raise ProviderUnavailable("Đường khoá của provider nằm ngoài tổ chức.") from exc
    return secret_value(provider.secret_ref)


def _auth(api_style: str, secret: str | None) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if api_style == "anthropic_messages":
        headers["anthropic-version"] = "2023-06-01"
        if secret:
            headers["x-api-key"] = secret
    elif api_style == "google_genai":
        if secret:
            headers["x-goog-api-key"] = secret
    elif secret:
        headers["Authorization"] = f"Bearer {secret}"
    return headers


def _base(provider: governance.ModelProvider) -> str:
    if provider.api_style not in ("openai_compatible", "anthropic_messages", "google_genai"):
        raise ProviderUnavailable(f"Kiểu API {provider.api_style} chưa gọi thử được.")
    return provider.endpoint.rstrip("/").removesuffix("/chat/completions").removesuffix("/messages")


def probe(
    provider: governance.ModelProvider, model_name: str
) -> tuple[int, int | None, int | None]:
    """One call with the fixed public prompt: latency in ms, input and output tokens."""
    base, secret = _base(provider), _secret_of(provider)
    question = [{"role": "user", "content": TEST_PROMPT}]
    if provider.api_style == "google_genai":
        url = f"{base}/models/{urllib.parse.quote(model_name, safe='')}:generateContent"
        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": TEST_PROMPT}]}],
            "generationConfig": {"temperature": 0, "maxOutputTokens": 8},
        }
    else:
        path = "/messages" if provider.api_style == "anthropic_messages" else "/chat/completions"
        url = base + path
        payload = {"model": model_name, "messages": question, "temperature": 0, "max_tokens": 8}
    started = time.perf_counter()
    body = _call(provider, "POST", url, _auth(provider.api_style, secret), payload)
    latency = max(1, round((time.perf_counter() - started) * 1000))
    usage = (body.get("usage") or body.get("usageMetadata") or {}) if isinstance(body, dict) else {}
    tokens_in = usage.get("prompt_tokens", usage.get("input_tokens", usage.get("promptTokenCount")))
    tokens_out = usage.get(
        "completion_tokens", usage.get("output_tokens", usage.get("candidatesTokenCount"))
    )
    return (
        latency,
        tokens_in if isinstance(tokens_in, int) else None,
        tokens_out if isinstance(tokens_out, int) else None,
    )


def list_models(provider: governance.ModelProvider) -> tuple[int, list[str]]:
    """The model ids the provider offers this key (no prompt is sent): latency in ms and ids."""
    base, secret = _base(provider), _secret_of(provider)
    started = time.perf_counter()
    # google_genai pages its list by 50 unless asked for more; the others ignore the parameter.
    url = f"{base}/models" + ("?pageSize=1000" if provider.api_style == "google_genai" else "")
    body = _call(provider, "GET", url, _auth(provider.api_style, secret))
    latency = max(1, round((time.perf_counter() - started) * 1000))
    rows = (body.get("data") or body.get("models") or []) if isinstance(body, dict) else []
    ids: list[str] = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        methods = row.get("supportedGenerationMethods")
        if isinstance(methods, list) and "generateContent" not in methods:
            continue  # an embedding or tuning model of google_genai
        name = row.get("id") or row.get("name")
        if isinstance(name, str) and name:
            ids.append(name.removeprefix("models/"))
    return latency, sorted(set(ids))
