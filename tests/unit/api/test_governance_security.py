"""Provider secrets stay inside their organisation, a frontier probe reaches only the public
internet, an on-prem one only the inside, and no value the api hands LiteLLM names one of its own
secrets (security review of the model-provider routes, D117)."""

from __future__ import annotations

import ipaddress
import os
import string
import uuid
from collections.abc import Callable
from unittest import mock

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from services.api.kernel.problems import Problem
from services.api.modules.governance import vendors

pytestmark = pytest.mark.unit

ORG = uuid.UUID("01920000-0000-7000-8000-000000000001")
OTHER = uuid.UUID("01920000-0000-7000-8000-000000000002")


def test_a_secret_ref_names_a_key_of_the_callers_organisation() -> None:
    mine = f"secret/tenants/{ORG}/providers/frontier-a"
    assert vendors.tenant_secret_ref(mine, ORG) == mine
    for ref in (
        f"secret/tenants/{OTHER}/providers/frontier-a",
        f"secret/tenants/{ORG}/../{OTHER}/providers/frontier-a",
        f"secret/tenants/{ORG}/",
        "kv/data-agent/providers/frontier-a",
        f"secret/tenants/{ORG}/a b",
    ):
        with pytest.raises(Problem):
            vendors.tenant_secret_ref(ref, ORG)


@pytest.mark.parametrize(
    "url",
    [
        "http://api.example.com/v1",
        "https://127.0.0.1/v1",
        "https://10.0.0.5/v1",
        "https://169.254.169.254/latest",
        "https://[::1]/v1",
        "https://user:pw@example.com/v1",
        "https://localhost/v1",
    ],
)
def test_a_frontier_endpoint_is_a_public_https_host(url: str) -> None:
    assert vendors.endpoint_problem(url, "frontier") is not None


def test_the_probe_connects_to_the_address_it_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    # DNS rebinding: the name answers a public address at the check, then a private one. The
    # connection goes to the checked address, never to a second answer.
    answers = iter(["93.184.216.34", "10.0.0.5"])

    def resolve(host: str, port: int, **_: object) -> list[tuple[object, ...]]:
        return [(None, None, None, "", (next(answers), port))]

    reached: list[tuple[str, int]] = []

    def connect(address: tuple[str, int], timeout: float) -> None:
        reached.append(address)
        raise OSError("stop before TLS")

    monkeypatch.setattr(vendors.socket, "getaddrinfo", resolve)
    monkeypatch.setattr(vendors.socket, "create_connection", connect)
    address = vendors.endpoint_address("https://api.example.com/v1", "frontier")
    assert address == "93.184.216.34"
    with pytest.raises(OSError):
        vendors.request_pinned("POST", "https://api.example.com/v1/messages", address, b"{}", {})
    assert reached == [("93.184.216.34", 443)]


def test_a_name_with_any_private_address_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    def resolve(host: str, port: int, **_: object) -> list[tuple[object, ...]]:
        return [
            (None, None, None, "", ("93.184.216.34", port)),
            (None, None, None, "", ("10.0.0.5", port)),
        ]

    monkeypatch.setattr(vendors.socket, "getaddrinfo", resolve)
    assert vendors.endpoint_problem("https://api.example.com/v1", "frontier") is not None


def _answers(address: str) -> Callable[..., list[tuple[object, ...]]]:
    def resolve(host: str, port: int, **_: object) -> list[tuple[object, ...]]:
        return [(None, None, None, "", (address, port))]

    return resolve


_NEVER = st.one_of(
    st.ip_addresses(network="127.0.0.0/8"),
    st.ip_addresses(network="169.254.0.0/16"),
    st.ip_addresses(network="::1/128"),
    st.ip_addresses(network="fe80::/10"),
    st.just(ipaddress.ip_address("fd00:ec2::254")),
    st.just(ipaddress.ip_address("::ffff:127.0.0.1")),
    st.just(ipaddress.ip_address("0.0.0.0")),
)
_PRIVATE = st.one_of(
    st.ip_addresses(network="10.0.0.0/8"),
    st.ip_addresses(network="172.16.0.0/12"),
    st.ip_addresses(network="192.168.0.0/16"),
    st.ip_addresses(network="fd00::/8").filter(
        lambda a: a != ipaddress.ip_address("fd00:ec2::254")
    ),
)
_PUBLIC = st.ip_addresses(v=4).filter(lambda a: a.is_global and not a.is_multicast)


@settings(max_examples=60, deadline=None)
@given(address=_NEVER, kind=st.sampled_from(["frontier", "on_prem"]))
def test_loopback_link_local_and_metadata_are_never_an_endpoint(
    address: ipaddress.IPv4Address | ipaddress.IPv6Address, kind: str
) -> None:
    with mock.patch.object(vendors.socket, "getaddrinfo", _answers(str(address))):
        for allowed in ("", "llm.example.com"):
            with mock.patch.dict(os.environ, {"LLM_ONPREM_HOSTS": allowed}):
                assert vendors.endpoint_problem("https://llm.example.com/v1", kind) is not None


@settings(max_examples=60, deadline=None)
@given(address=_PRIVATE)
def test_an_on_prem_endpoint_is_inside_the_network_and_a_frontier_one_is_not(
    address: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> None:
    with mock.patch.object(vendors.socket, "getaddrinfo", _answers(str(address))):
        assert vendors.endpoint_problem("http://vllm.svc:8000/v1", "on_prem") is None
        assert vendors.endpoint_problem("https://vllm.svc/v1", "frontier") is not None


@settings(max_examples=60, deadline=None)
@given(address=_PUBLIC)
def test_a_public_api_declared_on_prem_is_refused_unless_the_operator_vouches(
    address: ipaddress.IPv4Address,
) -> None:
    # An admin calling api.openai.com "on_prem" would send local-only tasks to the internet.
    with mock.patch.object(vendors.socket, "getaddrinfo", _answers(str(address))):
        with mock.patch.dict(os.environ, {"LLM_ONPREM_HOSTS": ""}):
            problem = vendors.endpoint_problem("https://api.openai.com/v1", "on_prem")
            assert problem is not None and "frontier" in problem
        with mock.patch.dict(os.environ, {"LLM_ONPREM_HOSTS": "gpu.example.com, api.openai.com"}):
            assert vendors.endpoint_problem("https://api.openai.com/v1", "on_prem") is None
        assert vendors.endpoint_problem("https://api.openai.com/v1", "frontier") is None


@settings(max_examples=40, deadline=None)
@given(address=_PRIVATE)
def test_a_public_name_answering_a_private_address_is_not_on_prem(
    address: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> None:
    # LiteLLM resolves the name again when it serves: whoever holds a public zone can answer a
    # private address to the check and a public one afterwards (DNS rebinding).
    with mock.patch.object(vendors.socket, "getaddrinfo", _answers(str(address))):
        with mock.patch.dict(os.environ, {"LLM_ONPREM_HOSTS": ""}):
            assert vendors.endpoint_problem("http://llm.attacker.example/v1", "on_prem")
            for url in (
                f"http://{'[' + str(address) + ']' if address.version == 6 else address}:8000/v1",
                "http://may-gpu:8001/v1",
                "http://vllm.dataagent-service.svc.cluster.local:8000/v1",
                "http://gpu.lab.internal/v1",
            ):
                assert vendors.endpoint_problem(url, "on_prem") is None, url
        with mock.patch.dict(os.environ, {"LLM_ONPREM_HOSTS": "llm.attacker.example"}):
            assert vendors.endpoint_problem("http://llm.attacker.example/v1", "on_prem") is None
        with mock.patch.dict(os.environ, {"LLM_ONPREM_SUFFIXES": "corp.example"}):
            assert vendors.endpoint_problem("http://gpu.corp.example/v1", "on_prem") is None
            assert vendors.endpoint_problem("http://gpu.lab.internal/v1", "on_prem")


@pytest.mark.parametrize("dot", ["\u3002", "\uff0e", "\uff61"])
def test_a_host_spelled_with_another_dot_is_refused(dot: str) -> None:
    # One label to the name checks, attacker.example to the resolver that maps the dot.
    url = f"http://attacker{dot}example:8000/v1"
    with mock.patch.object(vendors.socket, "getaddrinfo", _answers("10.0.0.5")):
        assert vendors.endpoint_problem(url, "on_prem") is not None
        assert vendors.endpoint_url_problem(url, "on_prem") is not None


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://llm.example.com/v1",
        "https://user@llm.example.com/v1",
        "https://llm.example.com/v1?key=1",
        "https://llm.example.com/v1#x",
        "https://metadata.google.internal/computeMetadata/v1",
        "http://os.environ/LITELLM_MASTER_KEY",
        "https://llm.example.com:99999/v1",
    ],
)
def test_an_endpoint_is_a_plain_http_url(url: str) -> None:
    with mock.patch.object(vendors.socket, "getaddrinfo", _answers("10.0.0.5")):
        assert vendors.endpoint_problem(url, "on_prem") is not None


@settings(max_examples=80, deadline=None)
@given(
    before=st.text(alphabet="abcXYZ019-_", max_size=12),
    reference=st.sampled_from(vendors.SECRET_REFERENCES),
    after=st.text(alphabet="ABCabc_", min_size=1, max_size=20),
)
def test_a_value_litellm_would_read_as_its_own_secret_is_refused(
    before: str, reference: str, after: str
) -> None:
    value = before + reference.upper() + after if before else reference + after
    assert vendors.api_key_problem(value) is not None
    assert vendors.model_name_problem(value) is not None
    assert vendors.endpoint_url_problem(f"https://h.example/{value}", "on_prem") is not None


@settings(max_examples=80, deadline=None)
@given(key=st.text(alphabet=string.ascii_letters + string.digits + "._-", min_size=1, max_size=200))
def test_an_ordinary_key_and_model_name_pass(key: str) -> None:
    assert vendors.api_key_problem("sk-" + key) is None
    assert vendors.model_name_problem("models/" + key) is None


@pytest.mark.parametrize("key", ["sk abc", "sk-abc\n", "sk-\x00", "é", "x" * 513])
def test_a_key_with_spaces_controls_or_too_long_is_refused(key: str) -> None:
    assert vendors.api_key_problem(key) is not None


def test_every_call_checks_the_endpoint_again(monkeypatch: pytest.MonkeyPatch) -> None:
    # The row was checked when written; the name now answers a metadata address: no call.
    from libs.dataagent_db.models import governance

    provider = governance.ModelProvider(
        kind="on_prem", api_style="openai_compatible", endpoint="http://vllm.svc:8000/v1"
    )
    monkeypatch.setattr(vendors.socket, "getaddrinfo", _answers("169.254.169.254"))
    reached: list[object] = []
    monkeypatch.setattr(vendors, "request_pinned", lambda *a, **k: reached.append(a))
    with pytest.raises(vendors.EndpointRefused):
        vendors._call(provider, "GET", "http://vllm.svc:8000/v1/models", {})
    assert reached == []
