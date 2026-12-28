"""Calls from the api to a model provider: a test chat, its model list, its key in OpenBao.

The request shape follows the provider's `api_style` (openai_compatible, anthropic_messages,
google_genai), never its vendor name. Every call checks its URL again (`endpoint_address`): a
frontier endpoint is a public https host, an on-prem one is inside the network or on the
operator's LLM_ONPREM_HOSTS list, neither is the host itself or a cloud metadata service. The call
goes to the address checked, pinned for the connection, and follows no redirect, since one would
carry the key to a host nobody approved. Errors are worded for the admin and never carry the key or
the provider's reply body.
"""

from __future__ import annotations

import contextlib
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import uuid
from typing import Any

from libs.dataagent_db.models import governance
from services.api.kernel import openbao
from services.api.kernel.problems import FieldError, Problem

TEST_PROMPT = "Reply with exactly the word OK."
TIMEOUT_S = 15
_SECRET_SEGMENT = re.compile(r"[A-Za-z0-9._-]+")
# LiteLLM reads a parameter starting with os.environ/ or oidc/ as a secret of its own process
# (litellm/secret_managers/main.py, 1.105.1); the rest are its secret managers' names. A value the
# api hands LiteLLM never holds one, or a provider row could read LiteLLM's own keys.
SECRET_REFERENCES = (
    "os.environ/",
    "oidc/",
    "azure_kv/",
    "aws_kms/",
    "aws_secret_manager/",
    "gcp_secret_manager/",
    "hashicorp_vault/",
)
_API_KEY = re.compile(r"^[A-Za-z0-9._~+/=:-]{1,512}$")
_MODEL_NAME = re.compile(r"^[A-Za-z0-9._:/@+-]{1,200}$")
_BLOCKED_HOSTS = frozenset({"localhost", "metadata", "metadata.google.internal", "metadata.goog"})
_METADATA_NETWORKS = (
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("fd00:ec2::254/128"),
    ipaddress.ip_network("100.100.100.200/32"),
)
NOT_LOCAL = (
    "Endpoint tại chỗ phải ở trong mạng nội bộ (địa chỉ riêng, tên dịch vụ của cụm) hoặc nằm trong "
    "LLM_ONPREM_HOSTS của cài đặt; một API trên internet là provider bên ngoài: khai báo với "
    "kind frontier."
)


class ProviderUnavailable(Exception):
    """Why the provider could not be used, in words for the admin."""


class EndpointRefused(ProviderUnavailable):
    """The endpoint may not be called for this kind of provider."""


def providers_prefix(org_id: uuid.UUID) -> str:
    return f"secret/tenants/{org_id}/providers/"


def tenant_secret_ref(ref: str, org_id: uuid.UUID) -> str:
    """An OpenBao path under the organisation's own providers/ prefix.

    The api reads OpenBao with one AppRole for every organisation, so a path outside the caller's
    prefix would send another tenant's key to an endpoint the caller chose."""
    prefix = providers_prefix(org_id)
    rest = ref[len(prefix) :] if ref.startswith(prefix) else ""
    if not rest or any(
        s in (".", "..") or not _SECRET_SEGMENT.fullmatch(s) for s in rest.split("/")
    ):
        raise Problem(
            422,
            "validation_failed",
            f"secret_ref is an OpenBao path under {prefix} of your organisation.",
            errors=[FieldError(field="secret_ref", code="invalid", message=f"under {prefix}")],
        )
    return ref


def secret_reference(value: str) -> bool:
    lowered = value.lower()
    return any(ref in lowered for ref in SECRET_REFERENCES)


def api_key_problem(key: str) -> str | None:
    if not _API_KEY.fullmatch(key) or secret_reference(key):
        return "Khoá API gồm chữ, số và . _ ~ + / = : - (tối đa 512 ký tự), không khoảng trắng."
    return None


def model_name_problem(name: str) -> str | None:
    if not _MODEL_NAME.fullmatch(name) or secret_reference(name):
        return "Tên model gồm chữ, số và . _ : / @ + - (tối đa 200 ký tự)."
    return None


def onprem_hosts() -> frozenset[str]:
    """Internal model hosts the operator vouches for (LLM_ONPREM_HOSTS, comma-separated)."""
    raw = os.environ.get("LLM_ONPREM_HOSTS", "")
    return frozenset(h.strip().lower().rstrip(".") for h in raw.split(",") if h.strip())


_ONPREM_SUFFIXES = (".svc", ".svc.cluster.local", ".cluster.local", ".internal", ".local")


def onprem_suffixes() -> tuple[str, ...]:
    """Name suffixes only the operator's own DNS answers (LLM_ONPREM_SUFFIXES overrides)."""
    raw = os.environ.get("LLM_ONPREM_SUFFIXES")
    if raw is None:
        return _ONPREM_SUFFIXES
    return tuple("." + s.strip().lower().strip(".") for s in raw.split(",") if s.strip())


def internal_name(host: str) -> bool:
    """A host whose DNS answer nobody outside can change: an IP literal, a one-label name (the
    cluster's search domains) or an internal suffix. LiteLLM resolves the name again when it
    serves, so a public name that answered with a private address once proves nothing."""
    with contextlib.suppress(ValueError):
        ipaddress.ip_address(host)
        return True
    return "." not in host or host.endswith(onprem_suffixes())


def endpoint_origin(url: str) -> tuple[str, str, int | None]:
    """Where a key goes: scheme, host and port, the default port spelled out."""
    parts = urllib.parse.urlsplit(url)
    port = parts.port or {"https": 443, "http": 80}.get(parts.scheme)
    return parts.scheme, (parts.hostname or "").lower().rstrip("."), port


def _unmapped(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> Any:
    # ::ffff:127.0.0.1 is loopback, though ipaddress does not say so of the IPv6 form.
    mapped = getattr(address, "ipv4_mapped", None)
    return mapped or address


def _blocked(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    plain = _unmapped(address)
    return (
        plain.is_loopback
        or plain.is_link_local
        or plain.is_unspecified
        or plain.is_multicast
        or any(plain in net for net in _METADATA_NETWORKS if net.version == plain.version)
    )


_HOST_LABELS = re.compile(
    r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*\.?"
)


def _plain_host(host: str) -> bool:
    with contextlib.suppress(ValueError):
        ipaddress.ip_address(host)
        return True
    return _HOST_LABELS.fullmatch(host) is not None


def endpoint_url_problem(url: str, kind: str) -> str | None:
    """What is wrong with `url` as written, before any lookup; None when nothing is."""
    if secret_reference(url):
        return "Endpoint không được chứa tham chiếu bí mật (os.environ/…)."
    try:
        parts = urllib.parse.urlsplit(url)
        parts.port  # noqa: B018 - raises on a port that is not a number
    except ValueError:
        return "Endpoint không phải một URL hợp lệ."
    schemes = ("https",) if kind == "frontier" else ("http", "https")
    if parts.scheme not in schemes or not parts.hostname:
        return (
            "Endpoint frontier phải là https://…"
            if kind == "frontier"
            else "Endpoint phải là http(s)://máy[:cổng]/đường."
        )
    if not _plain_host(parts.hostname):
        # IDNA maps U+3002, U+FF0E and U+FF61 to "." only when resolving, so "a。com" would pass
        # the on-prem name checks as one label and still reach a.com.
        return "Tên máy của endpoint chỉ gồm chữ, số, dấu chấm và gạch ngang (ASCII), hoặc là địa chỉ IP."
    if "@" in parts.netloc or parts.query or parts.fragment or "?" in url or "#" in url:
        return (
            "Endpoint không được chứa tên đăng nhập, tham số truy vấn hay phần # (khoá đi riêng)."
        )
    return None


def endpoint_address(url: str, kind: str) -> str:
    """The address `url` is reached at, checked for a `kind` provider; the call is pinned to it.
    Raises EndpointRefused with the reason in words for the admin."""
    problem = endpoint_url_problem(url, kind)
    if problem:
        raise EndpointRefused(problem)
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower().rstrip(".")
    if host in _BLOCKED_HOSTS:
        raise EndpointRefused(
            "Endpoint không được là chính máy chủ hay dịch vụ metadata của cloud."
        )
    if kind != "frontier" and host not in onprem_hosts() and not internal_name(host):
        raise EndpointRefused(NOT_LOCAL)
    try:
        infos = socket.getaddrinfo(
            host, parts.port or (443 if parts.scheme == "https" else 80), proto=socket.IPPROTO_TCP
        )
        addresses = [ipaddress.ip_address(str(info[4][0]).split("%")[0]) for info in infos]
    except (OSError, ValueError) as exc:
        raise EndpointRefused("Không phân giải được tên máy của endpoint.") from exc
    if not addresses:
        raise EndpointRefused("Không phân giải được tên máy của endpoint.")
    if any(_blocked(a) for a in addresses):
        raise EndpointRefused(
            "Endpoint không được là chính máy chủ hay dịch vụ metadata của cloud."
        )
    public = [_unmapped(a).is_global for a in addresses]
    if kind == "frontier" and not all(public):
        raise EndpointRefused("Endpoint frontier phải là máy https trên internet công cộng.")
    if kind != "frontier" and any(public) and host not in onprem_hosts():
        raise EndpointRefused(NOT_LOCAL)
    return str(addresses[0])


def endpoint_problem(url: str, kind: str) -> str | None:
    """Why `url` may not be a `kind` provider's endpoint now; None when it may (resolves DNS)."""
    try:
        endpoint_address(url, kind)
    except EndpointRefused as exc:
        return str(exc)
    return None


# ---------------------------------------------------------------- the key


def _kv_path(ref: str) -> tuple[str, str]:
    parts = ref.strip("/").split("/", 2)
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


_API_KEY_PATH = re.compile(r"/providers/[0-9a-f-]{36}/key-[0-9a-f-]{36}\Z")


def _origin_text(url: str) -> str:
    scheme, host, port = endpoint_origin(url)
    return f"{scheme}://{host}:{port}"


def secret_value(secret_ref: str | None, *, endpoint: str) -> str | None:
    """The key, for a call to `endpoint`. A key the api stored keeps the origin it was pasted for
    beside it, and is never handed to another, however the provider's row came to point there."""
    if not secret_ref:
        return None
    mount, path = _kv_path(secret_ref)
    try:
        data = _vault().read_kv(path, mount=mount)
    except openbao.OpenBaoError as exc:
        raise ProviderUnavailable("Không đọc được khoá của provider từ OpenBao.") from exc
    bound = data.get("origin")
    # A key the api stored always has its origin: one without it predates the binding and is
    # pasted again. A key an operator wrote into OpenBao by hand is theirs to scope.
    stored_by_api = _API_KEY_PATH.search(secret_ref) is not None
    if (bound is None and stored_by_api) or (bound is not None and bound != _origin_text(endpoint)):
        raise ProviderUnavailable("Khoá được dán cho máy khác: dán lại khoá cho endpoint này.")
    value = data.get("api_key") or data.get("token") or data.get("value")
    if not isinstance(value, str) or not value:
        raise ProviderUnavailable("Khoá của provider trong OpenBao không có trường api_key.")
    return value


def store_key(
    org_id: uuid.UUID, provider_id: uuid.UUID, version: uuid.UUID, api_key: str, endpoint: str
) -> str:
    """Write the key at a fresh path of the provider's own folder and return that path. A fresh
    path per write: the row adopts it only once the change is allowed, and the path differing is
    what makes the re-approval trigger switch a frontier provider off."""
    ref = f"{providers_prefix(org_id)}{provider_id}/key-{version}"
    mount, path = _kv_path(ref)
    try:
        _vault().write_kv(path, {"api_key": api_key, "origin": _origin_text(endpoint)}, mount=mount)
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


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """HTTP to an address checked beforehand, with the Host header still the host name.

    Resolving again at connect time would let a DNS answer that changed since the check (DNS
    rebinding) send the provider key elsewhere."""

    def __init__(self, host: str, address: str, port: int | None, timeout: float) -> None:
        super().__init__(host, port, timeout=timeout)
        self._address = address

    def connect(self) -> None:
        self.sock = socket.create_connection((self._address, self.port), self.timeout)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPS to an address checked beforehand, with TLS and SNI still for the host name."""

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
    """One request over http.client to the pinned address: no opener, so no file:// or ftp://
    handler and no redirect handling at all."""
    parts = urllib.parse.urlsplit(url)
    assert parts.hostname is not None
    conn: http.client.HTTPConnection = (
        _PinnedHTTPSConnection(parts.hostname, address, parts.port, timeout=TIMEOUT_S)
        if parts.scheme == "https"
        else _PinnedHTTPConnection(parts.hostname, address, parts.port, timeout=TIMEOUT_S)
    )
    try:
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        if response.status >= 300:
            raise _Status(response.status)
        return json.loads(response.read())
    finally:
        conn.close()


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
    # Checked on every call, not only when the row was written: DNS may answer otherwise now.
    address = endpoint_address(provider.endpoint, provider.kind)
    target, base = urllib.parse.urlsplit(url), urllib.parse.urlsplit(provider.endpoint)
    if (target.scheme, target.hostname, target.port) != (base.scheme, base.hostname, base.port):
        raise EndpointRefused("Lời gọi phải tới đúng máy của endpoint đã khai báo.")
    try:
        return request_pinned(method, url, address, body, headers)
    except (OSError, ValueError, _Status, urllib.error.URLError, http.client.HTTPException) as exc:
        raise ProviderUnavailable(_reason(exc)) from exc


def _secret_of(provider: governance.ModelProvider) -> str | None:
    if provider.secret_ref is not None:
        try:
            tenant_secret_ref(provider.secret_ref, provider.org_id)
        except Problem as exc:
            raise ProviderUnavailable("Đường khoá của provider nằm ngoài tổ chức.") from exc
    return secret_value(provider.secret_ref, endpoint=provider.endpoint)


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
