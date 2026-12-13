"""The crawler's scope (BR-149) against a local site: robots.txt, redirects out of the declared
domains, a listing followed to its depth, and one request per second per domain."""

from __future__ import annotations

import asyncio
import threading
import time
import uuid
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from itertools import pairwise
from typing import Any

import httpcore
import httpx
import pytest

from services.crawler import fetch

pytestmark = [pytest.mark.unit]

SITE: dict[str, tuple[int, dict[str, str], bytes]] = {
    "/robots.txt": (200, {"content-type": "text/plain"}, b"User-agent: *\nDisallow: /private\n"),
    "/list": (
        200,
        {"content-type": "text/html"},
        b'<a href="/a">a</a><a href="/b#x">b</a><a href="/private/p">p</a>'
        b'<a href="http://elsewhere.test/x">out</a>',
    ),
    "/a": (200, {"content-type": "text/html"}, b'<a href="/deep">deep</a>'),
    "/b": (200, {"content-type": "text/html"}, b"<p>b</p>"),
    "/deep": (200, {"content-type": "text/html"}, b"<p>deep</p>"),
    "/away": (302, {"location": "http://elsewhere.test/landing"}, b""),
    "/busy": (429, {"content-type": "text/plain"}, b"slow down"),
}


class Site:
    def __init__(self) -> None:
        self.hits: list[tuple[float, str]] = []
        site = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                site.hits.append((time.monotonic(), self.path))
                status, headers, body = SITE.get(self.path, (404, {}, b""))
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: Any) -> None:
                pass

        self.http = HTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://localhost:{self.http.server_port}"


@pytest.fixture
def site(monkeypatch: pytest.MonkeyPatch) -> Iterator[Site]:
    # The test site is on 127.0.0.1, which the crawler otherwise refuses.
    monkeypatch.setattr(fetch, "ALLOW_PRIVATE", True)
    s = Site()
    threading.Thread(target=s.http.serve_forever, daemon=True).start()
    yield s
    s.http.shutdown()


@pytest.fixture
def fast(monkeypatch: pytest.MonkeyPatch) -> None:
    # The pace itself is tested once below; the other tests should not wait a second per page.
    monkeypatch.setattr(fetch, "PACER", fetch.DomainPacer())
    monkeypatch.setattr(fetch.Fetcher, "__init__", _fast_init)


_real_init = fetch.Fetcher.__init__


def _fast_init(self: fetch.Fetcher, client: Any, *, domains: Any, rate_limit_rps: float) -> None:
    _real_init(self, client, domains=domains, rate_limit_rps=rate_limit_rps)
    self._interval = 0.0


async def test_a_listing_is_followed_in_scope_to_its_depth(site: Site, fast: None) -> None:
    async with fetch.client() as http:
        fetcher = fetch.Fetcher(http, domains=["localhost"], rate_limit_rps=1)
        pages, refused = await fetch.crawl(
            fetcher, [f"{site.base}/list"], ["localhost"], follow=True, max_depth=1
        )
    assert [p.url.removeprefix(site.base) for p in pages] == ["/list", "/a", "/b"]
    # robots.txt forbids /private: it is counted, never requested; the other domain is never asked.
    assert refused == 1
    assert all(not path.startswith("/private") for _, path in site.hits)


async def test_a_redirect_out_of_the_domains_is_not_followed(site: Site, fast: None) -> None:
    async with fetch.client() as http:
        page = await fetch.Fetcher(http, domains=["localhost"], rate_limit_rps=1).get(
            f"{site.base}/away"
        )
    assert page is not None and page.content == b""
    assert page.error is not None and "out of scope" in page.error


async def test_a_refusal_is_kept_with_its_status(site: Site, fast: None) -> None:
    async with fetch.client() as http:
        page = await fetch.Fetcher(http, domains=["localhost"], rate_limit_rps=1).get(
            f"{site.base}/busy"
        )
    assert page is not None and page.status == 429 and page.status in fetch.BLOCKED


@pytest.mark.req("AC-14-06-05")
async def test_one_request_per_second_per_domain_whatever_the_source_asks(site: Site) -> None:
    async with fetch.client() as http:
        greedy = fetch.Fetcher(http, domains=["localhost"], rate_limit_rps=10)
        for path in ("/a", "/b"):
            await greedy.get(f"{site.base}{path}")
    times = [t for t, _ in site.hits]  # robots.txt, /a, /b
    assert len(times) == 3
    assert all(later - earlier >= 0.95 for earlier, later in pairwise(times))


async def test_robots_wildcards_are_read_as_rfc_9309_says(
    site: Site, fast: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The standard library's parser has no "*" or "$": it allowed every PDF here.
    robots = b"User-agent: *\nDisallow: /*.pdf$\n"
    monkeypatch.setitem(SITE, "/robots.txt", (200, {"content-type": "text/plain"}, robots))
    async with fetch.client() as http:
        fetcher = fetch.Fetcher(http, domains=["localhost"], rate_limit_rps=1)
        assert await fetcher.get(f"{site.base}/files/report.pdf") is None
        assert await fetcher.get(f"{site.base}/b") is not None
    assert not any(path.endswith(".pdf") for _, path in site.hits)


async def test_a_crawl_delay_is_kept(
    site: Site, fast: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    robots = b"User-agent: *\nCrawl-delay: 1.5\n"
    monkeypatch.setitem(SITE, "/robots.txt", (200, {"content-type": "text/plain"}, robots))
    async with fetch.client() as http:
        fetcher = fetch.Fetcher(http, domains=["localhost"], rate_limit_rps=1)
        for path in ("/a", "/b"):
            await fetcher.get(f"{site.base}{path}")
    pages = [t for t, path in site.hits if path in ("/a", "/b")]
    assert len(pages) == 2 and pages[1] - pages[0] >= 1.45


async def test_one_page_under_several_spellings_is_visited_once(
    site: Site, fast: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    port = site.base.rsplit(":", 1)[1]
    listing = (
        f'<a href="/b?y=2&x=1">1</a><a href="/b?x=1&y=2">2</a>'
        f'<a href="HTTP://LOCALHOST:{port}/b?x=1&y=2#top">3</a>'
    ).encode()
    monkeypatch.setitem(SITE, "/dups", (200, {"content-type": "text/html"}, listing))
    async with fetch.client() as http:
        fetcher = fetch.Fetcher(http, domains=["localhost"], rate_limit_rps=1)
        pages, _ = await fetch.crawl(
            fetcher, [f"{site.base}/dups"], ["localhost"], follow=True, max_depth=1
        )
    assert len([p for p in pages if "/b?" in p.url]) == 1


def test_domains_cover_their_subdomains_only() -> None:
    assert fetch.in_domains("https://www.bank.example.vn/x", ["bank.example.vn"])
    assert not fetch.in_domains("https://evilbank.example.vn/x", ["bank.example.vn"])


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/x",
        "http://127.0.0.1/x",
        "http://10.43.0.1/x",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/x",
        "http://minio.dataagent-database.svc.cluster.local:8360/da-raw-docs",
        "http://openbao.internal/v1",
    ],
)
async def test_internal_hosts_are_never_requested(url: str) -> None:
    assert await fetch.checked_address(url) is None


async def test_a_public_name_resolving_to_a_private_address_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def resolve(self: Any, host: str, port: int, **_: Any) -> list[Any]:
        address = "10.0.0.7" if host == "rebind.example.vn" else "93.184.215.14"
        return [(2, 1, 6, "", (address, port))]

    monkeypatch.setattr(type(asyncio.get_running_loop()), "getaddrinfo", resolve)
    assert await fetch.checked_address("https://rebind.example.vn/lai-suat") is None
    assert await fetch.checked_address("https://bank.example.vn/lai-suat") is not None


async def test_crawl_traffic_takes_the_proxy_whatever_no_proxy_says(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CRAWLER_EGRESS_PROXY", "http://egress-proxy.test:3128")
    monkeypatch.setenv("NO_PROXY", "*")
    async with fetch.client() as http:
        transport = http._transport_for_url(httpx.URL("https://bank.example.vn/"))
        assert isinstance(transport, httpx.AsyncHTTPTransport)
        assert isinstance(transport._pool, httpcore.AsyncHTTPProxy)
        # Only the proxy's own name is connected to without a check.
        with pytest.raises(httpcore.ConnectError):
            await http.backend.connect_tcp("bank.example.vn", 443)


async def test_the_connection_goes_to_the_address_that_was_checked(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A name answered as 127.0.0.1 at the check is connected to there, whatever the resolver says
    later: system DNS cannot resolve rebind.test at all, so the page arrives only through the pin."""
    real = asyncio.get_running_loop().getaddrinfo

    async def resolve(host: str, port: int, **kw: Any) -> list[Any]:
        if host == "rebind.test":
            return [(2, 1, 6, "", ("127.0.0.1", port))]
        return await real(host, port, **kw)

    monkeypatch.setattr(
        type(asyncio.get_running_loop()), "getaddrinfo", lambda self, *a, **k: resolve(*a, **k)
    )
    port = site.http.server_port
    async with fetch.client() as http:
        fetcher = fetch.Fetcher(http, domains=["rebind.test"], rate_limit_rps=1)
        fetcher._interval = 0.0
        page = await fetcher.get(f"http://rebind.test:{port}/b")
        assert http.backend.pins == {"rebind.test": "127.0.0.1"}
    assert page is not None and page.content == b"<p>b</p>"


async def test_a_host_never_checked_is_not_connected_to() -> None:
    async with fetch.client() as http:
        with pytest.raises(httpx.ConnectError):
            await http.get("http://127.0.0.1:9/")


@pytest.mark.parametrize(
    ("url", "keeps"),
    [
        ("https://api.bank.example.vn/v1/rates?page=2", True),
        ("http://api.bank.example.vn/v1/rates", False),
        ("https://cdn.bank.example.vn/v1/rates", False),
        ("https://api.bank.example.vn:8443/v1/rates", False),
    ],
)
def test_a_source_key_follows_only_the_same_https_origin(url: str, keeps: bool) -> None:
    assert fetch.keeps_credentials("https://api.bank.example.vn/v1/rates", url) is keeps


async def test_a_source_key_is_never_sent_over_http(site: Site) -> None:
    async with fetch.client() as http:
        fetcher = fetch.Fetcher(http, domains=["localhost"], rate_limit_rps=1)
        fetcher._interval = 0.0
        page = await fetcher.get(f"{site.base}/a", headers={"Authorization": "Bearer k"})
    assert page is not None and page.error is not None and "https only" in page.error
    assert not any(path == "/a" for _, path in site.hits)


@pytest.mark.parametrize(
    "ref",
    [
        "tenants/{org}/sources/dw",
        "tenants/{other}/crawl-sources/k",
        "tenants/{org}/crawl-sources/../sources/dw",
        "",
    ],
)
async def test_the_reader_reads_only_crawl_source_keys_of_the_organisation(ref: str) -> None:
    from services.crawler.secrets import Reader, SecretUnavailable

    org = uuid.uuid4()
    with pytest.raises(SecretUnavailable):
        await Reader().api_key(org, ref.format(org=org, other=uuid.uuid4()))
