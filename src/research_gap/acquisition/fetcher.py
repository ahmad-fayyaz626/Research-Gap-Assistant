"""Bounded PDF transfers without proxy settings, cookies, or automatic redirects."""

import ipaddress
import os
import re
import socket
from threading import Lock
from contextlib import closing
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from time import monotonic, sleep

import httpx

from .contracts import AcquisitionConfig


class FetchError(Exception):
    def __init__(self, reason: str, *, retryable: bool = False, delay: float = 0):
        super().__init__(reason)
        self.retryable = retryable
        self.delay = delay


def resolve_host(host: str, port: int) -> tuple[str, ...]:
    return tuple(address[4][0] for address in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))


def public_ip(url: httpx.URL, resolver) -> str:
    if (url.scheme not in {"http", "https"} or not url.host or url.userinfo
            or url.port not in {None, 80, 443} or len(str(url)) > 4096):
        raise FetchError("blocked_url")
    try:
        addresses = [ipaddress.ip_address(value) for value in
                     resolver(url.raw_host.decode("ascii"), url.port or (443 if url.scheme == "https" else 80))]
    except (OSError, ValueError) as error:
        raise FetchError("dns_error", retryable=True) from error
    if not addresses or any(not address.is_global or address.is_multicast or address.is_reserved
                            for address in addresses):
        raise FetchError("blocked_address")
    return str(addresses[0])


def _retry_delay(value: str) -> float:
    try:
        return max(0, int(value))
    except ValueError:
        try:
            timestamp = parsedate_to_datetime(value)
            return max(0, (timestamp - datetime.now(timezone.utc)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            return 0


CORE_API_HOST = "api.core.ac.uk"
_CORE_DOWNLOAD = re.compile(r"/download/(?:pdf/)?(\d{1,12})\.pdf")


def core_download_key() -> str | None:
    """The CORE API key from the environment (loaded from `.env` by the caller), or None."""
    return os.environ.get("CORE_API_KEY", "").strip() or None


def core_api_location(url: httpx.URL) -> httpx.URL | None:
    """CORE's public `core.ac.uk/download/<id>.pdf` links refuse automated clients (HTTP 403 in the
    2026-12-11 live runs). With an API key the same output is read from CORE's API."""
    if url.host not in {"core.ac.uk", "www.core.ac.uk"}:
        return None
    match = _CORE_DOWNLOAD.fullmatch(url.path)
    return httpx.URL(f"https://{CORE_API_HOST}/v3/outputs/{match.group(1)}/download") if match else None


_ARXIV_ABSTRACT = re.compile(r"/abs/((?:[a-z.-]+/)?\d{4,7}(?:\.\d{4,5})?(?:v\d+)?)")


def core_arxiv_pdf(origin: httpx.URL, target: httpx.URL) -> httpx.URL | None:
    """CORE's API answers an arXiv-sourced output with a redirect to the arXiv abstract page, over
    plain HTTP (2026-12-11 live check). Follow arXiv's canonical HTTPS PDF route instead."""
    if origin.host != CORE_API_HOST or target.host not in {"arxiv.org", "www.arxiv.org", "export.arxiv.org"}:
        return None
    match = _ARXIV_ABSTRACT.fullmatch(target.path)
    return httpx.URL(f"https://arxiv.org/pdf/{match.group(1)}") if match else None


class PdfFetcher:
    def __init__(self, config: AcquisitionConfig, *, transport=None, resolver=resolve_host,
                 clock=monotonic, wait=sleep, core_key: str | None = None):
        self.config = config
        # Sent only to CORE's API host, never to a redirect target on another host, never logged.
        self._core_key = core_key
        self.transport = transport
        self.resolver = resolver
        self.clock = clock
        self.wait = wait
        self._host_locks = {}
        self._hosts_guard = Lock()
        self.last_request: dict[str, float] = {}

    def fetch(self, location: str, deadline: float) -> tuple[bytes, str]:
        try:
            url = httpx.URL(location)
        except httpx.InvalidURL as error:
            raise FetchError("blocked_url") from error
        deadline = min(deadline, self.clock() + self.config.timeout_seconds)
        if self._core_key and (api := core_api_location(url)) is not None:
            url = api
        try:
            # Each hop opens a fresh connection. An IP shared by different virtual hosts
            # cannot reuse a TLS connection authenticated for another host.
            for hop in range(self.config.max_redirects + 1):
                ip = public_ip(url, self.resolver)
                with self._hosts_guard:
                    gate = self._host_locks.setdefault(url.host, Lock())
                with gate:
                    now = self.clock()
                    previous = self.last_request.get(url.host, float("-inf"))
                    pause = max(0, previous + self.config.per_host_interval - now)
                    if now + pause >= deadline:
                        raise FetchError("transfer_deadline", retryable=self.config.retry_deadlines)
                    if pause:
                        self.wait(pause)
                    self.last_request[url.host] = self.clock()
                with httpx.Client(transport=self.transport, trust_env=False) as client:
                    # Connect to the checked address, while TLS and HTTP still identify
                    # the original host. This avoids a second DNS lookup at connect time.
                    headers = {"Host": url.netloc.decode("ascii"), "Accept": "application/pdf",
                               "Accept-Encoding": "identity", "User-Agent": "ResearchGapAssistant/0.1"}
                    if self._core_key and url.scheme == "https" and url.host == CORE_API_HOST:
                        headers["Authorization"] = f"Bearer {self._core_key}"
                    request = client.build_request(
                        "GET", url.copy_with(host=ip), headers=headers,
                        timeout=max(0.001, deadline - self.clock()),
                        extensions={"sni_hostname": url.raw_host.decode("ascii")},
                    )
                    response = client.send(request, stream=True, follow_redirects=False)
                    with closing(response):
                        if response.status_code in {301, 302, 303, 307, 308}:
                            target = response.headers.get("Location")
                            if not target or hop == self.config.max_redirects:
                                raise FetchError("redirect_limit")
                            redirected = url.join(target)
                            redirected = core_arxiv_pdf(url, redirected) or redirected
                            if url.scheme == "https" and redirected.scheme != "https":
                                raise FetchError("blocked_redirect")
                            url = redirected
                            continue
                        return self._read(response, deadline), str(url.copy_with(query=None, fragment=None))
        except httpx.InvalidURL as error:
            raise FetchError("blocked_redirect") from error
        except httpx.TimeoutException as error:
            if self.config.retry_deadlines:
                raise FetchError("transfer_error", retryable=True) from error
            raise FetchError("transfer_deadline") from error
        except httpx.TransportError as error:
            raise FetchError("transfer_error", retryable=True) from error
        raise FetchError("redirect_limit")

    def _read(self, response: httpx.Response, deadline: float) -> bytes:
        status = response.status_code
        if status != 200:
            raise FetchError(f"http_{status}", retryable=status in {408, 429} or 500 <= status < 600,
                             delay=_retry_delay(response.headers.get("Retry-After", "")))
        media_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if media_type not in {"application/pdf", "application/octet-stream", "text/plain"}:
            raise FetchError("non_pdf_content_type")
        length = response.headers.get("Content-Length", "")
        if length.isdecimal() and int(length) > self.config.max_bytes:
            raise FetchError("pdf_too_large")
        data = bytearray()
        # Raw bytes let the byte cap apply before any decompression.
        chunks = (response.content,) if response.is_stream_consumed else response.iter_raw()
        for chunk in chunks:
            if self.clock() >= deadline:
                raise FetchError("transfer_deadline", retryable=self.config.retry_deadlines)
            if len(data) + len(chunk) > self.config.max_bytes:
                raise FetchError("pdf_too_large")
            data.extend(chunk)
            if len(data) >= 5 and data[:5] != b"%PDF-":
                raise FetchError("non_pdf_payload")
        if data[:5] != b"%PDF-":
            raise FetchError("non_pdf_payload")
        if length.isdecimal() and int(length) != len(data):
            raise FetchError("incomplete_transfer", retryable=True)
        return bytes(data)
