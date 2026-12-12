"""Translate OpenAlex, CORE, and arXiv responses to one page format."""

from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
import json
import re
from time import monotonic
from xml.etree import ElementTree
import httpx

from .contracts import DiscoveryRequest, Page, Query, Record


BLOCKING_ERRORS = frozenset({"authentication_rejected", "missing_api_key", "anonymous_access_denied"})


class SearchError(Exception):
    def __init__(self, reason: str, retryable: bool = False, delay: float = 0):
        super().__init__(reason)
        self.retryable = retryable
        self.delay = delay


def retry_delay(value: str | None) -> float:
    if not value:
        return 0
    try:
        return max(0, int(value))
    except ValueError:
        try:
            date = parsedate_to_datetime(value)
            return max(0, (date - datetime.now(UTC)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            return 0


def request_bytes(client, url, params, headers, timeout) -> bytes:
    deadline = monotonic() + timeout
    try:
        with client.stream(
            "GET", url, params=params, headers=headers, timeout=timeout, follow_redirects=False
        ) as response:
            code = response.status_code
            if code == 429:
                raise SearchError("rate_limited", True, retry_delay(response.headers.get("retry-after")))
            if code >= 500 or code == 408:
                raise SearchError("temporary_provider_error", True, retry_delay(response.headers.get("retry-after")))
            if code in (401, 403):
                raise SearchError("authentication_rejected")
            if code != 200:
                raise SearchError(f"request_rejected_{code}")
            body = bytearray()
            for chunk in response.iter_bytes():
                if monotonic() >= deadline:
                    raise SearchError("timeout", True)
                body.extend(chunk)
                if len(body) > 4_000_000:
                    raise SearchError("response_too_large")
            return bytes(body)
    except httpx.TimeoutException:
        raise SearchError("timeout", True) from None
    except httpx.RequestError:
        raise SearchError("connection_error", True) from None


def mapping(value) -> dict:
    return value if isinstance(value, dict) else {}


def items(value) -> list:
    return value if isinstance(value, list) else []


def clean(value) -> str | None:
    return " ".join(value.split()) or None if isinstance(value, str) else None


def links(*values) -> tuple[str, ...]:
    return tuple(dict.fromkeys(
        value for value in values if isinstance(value, str) and value.startswith(("https://", "http://"))
    ))


def date_filters(request: DiscoveryRequest) -> tuple[str, str]:
    return tuple(value.isoformat() if value else "" for value in
                 (request.session.date_from, request.session.date_to))


class JsonProvider:
    min_interval = 0.0
    headers: dict[str, str]

    def __init__(self, client: httpx.Client, key: str | None = None):
        self.client = client
        self.key = key.strip() if key else None
        self.headers = {}

    def fetch(self, request, query, cursor, timeout) -> Page:
        try:
            raw = json.loads(request_bytes(
                self.client, self.url, self.parameters(request, query, cursor), self.headers, timeout
            ))
            rows, next_cursor = self.unpack(raw, cursor)
            if not isinstance(rows, list):
                raise ValueError("missing provider records")
        except (ValueError, TypeError, KeyError, AttributeError):
            raise SearchError("malformed_response") from None
        records = [record for row in rows if (record := self.record(mapping(row))) is not None]
        return Page(records=tuple(records), next_cursor=next_cursor, skipped=len(rows) - len(records))

# OpenAlex API Documentation: https://docs.openalex.org/api-reference
class OpenAlex(JsonProvider):
    source = "openalex"
    url = "https://api.openalex.org/works"

    def fetch(self, request, query, cursor, timeout):
        try:
            return super().fetch(request, query, cursor, timeout)
        except SearchError as error:
            if not self.key and str(error) == "authentication_rejected":
                raise SearchError("anonymous_access_denied") from None
            raise

    def filters(self, request):
        start, end = date_filters(request)
        return {k: v for k, v in (
            ("from_publication_date", start), ("to_publication_date", end),
            ("language", request.language)
        ) if v}

    def parameters(self, request, query, cursor):
        params = {"search": query.terms, "cursor": cursor or "*", "per_page": request.limits.page_size}
        if filters := self.filters(request):
            params["filter"] = ",".join(f"{key}:{value}" for key, value in filters.items())
        if self.key:
            params["api_key"] = self.key
        return params

    def unpack(self, raw, cursor):
        return raw["results"], clean(mapping(raw["meta"]).get("next_cursor"))

    def record(self, row):
        if not (identity := clean(row.get("id"))):
            return None
        positions = [
            (position, word)
            for word, offsets in mapping(row.get("abstract_inverted_index")).items()
            for position in items(offsets)
            if type(position) is int and position >= 0
        ]
        location = mapping(row.get("primary_location"))
        open_location = mapping(row.get("best_oa_location"))
        authors = tuple(filter(None, (
            clean(mapping(mapping(item).get("author")).get("display_name"))
            for item in items(row.get("authorships"))
        )))
        identifiers = mapping(row.get("ids"))
        arxiv_id = clean(identifiers.get("arxiv"))
        if not arxiv_id:
            for item in [location, open_location, *map(mapping, items(row.get("locations")))]:
                url = clean(item.get("landing_page_url")) or ""
                if match := re.fullmatch(r"https?://arxiv\.org/abs/([^?#]+)", url):
                    arxiv_id = match[1]
                    break
        return Record(
            source=self.source, work_id=identity.rsplit("/", 1)[-1],
            doi=clean(row.get("doi")), arxiv_id=arxiv_id,
            title=clean(row.get("title")), abstract=" ".join(word for _, word in sorted(positions)) or None,
            authors=authors, language=clean(row.get("language")), kind=clean(row.get("type")),
            published=clean(row.get("publication_date")) or clean(str(row.get("publication_year") or "")),
            venue=clean(mapping(location.get("source")).get("display_name")),
            locations=links(
                identity, location.get("landing_page_url"), location.get("pdf_url"),
                open_location.get("landing_page_url"), open_location.get("pdf_url"),
            ),
            open_pdf_locations=links(*(
                candidate.get("pdf_url") for candidate in (location, open_location)
                if candidate.get("is_oa") is True and candidate.get("version") == "publishedVersion"
            )),
        )


class Core(JsonProvider):
    source = "core"
    url = "https://api.core.ac.uk/v3/search/works/"
    min_interval = 6.0

    def __init__(self, client, key=None):
        super().__init__(client, key)
        if key:
            self.headers["Authorization"] = f"Bearer {key}"

    def filters(self, request):
        # The shared ranker checks date precision and language against normalized metadata.
        return {}

    def fetch(self, request, query, cursor, timeout):
        if not self.key:
            raise SearchError("missing_api_key")
        return super().fetch(request, query, cursor, timeout)

    def parameters(self, request, query, cursor):
        # CORE can include a full-text field. Keep pages small under the response size cap.
        return {"q": query.terms, "offset": cursor or "0", "limit": min(request.limits.page_size, 10)}

    def unpack(self, raw, cursor):
        rows = raw["results"]
        total = raw.get("totalHits", raw.get("total_hits"))
        offset = int(cursor or "0")
        reported_offset = raw.get("offset", offset)
        if (not isinstance(rows, list) or type(total) is not int or total < 0
                or type(reported_offset) is not int or reported_offset != offset):
            raise ValueError("invalid CORE page")
        next_offset = offset + len(rows)
        return rows, str(next_offset) if rows and next_offset < total else None

    def record(self, row):
        identity = str(row.get("id", ""))
        if not re.fullmatch(r"[1-9][0-9]*", identity):
            return None
        published = clean(row.get("publishedDate"))
        if published:
            try:
                published = date.fromisoformat(published[:10]).isoformat()
            except ValueError:
                published = None
        year = str(row.get("yearPublished", row.get("year_published", "")))
        if not published and re.fullmatch(r"[1-9][0-9]{3}", year):
            published = year
        language = row.get("language")
        language = clean(mapping(language).get("code")) or clean(language)
        if language and language.casefold() in {"english", "eng"}:
            language = "en"
        journals = (clean(mapping(item).get("title")) for item in items(row.get("journals")))
        return Record(
            source=self.source, work_id=identity, title=clean(row.get("title")),
            abstract=clean(row.get("abstract")), doi=clean(row.get("doi")),
            arxiv_id=clean(row.get("arxivId")) or clean(row.get("arxiv_id")),
            venue=next(filter(None, journals), None) or clean(row.get("publisher")),
            authors=tuple(filter(None, (clean(mapping(author).get("name")) or clean(author)
                                        for author in items(row.get("authors"))))),
            published=published, language=language, kind=clean(row.get("documentType")),
            locations=links(
                f"https://core.ac.uk/works/{identity}",
                row.get("downloadUrl"), row.get("download_url"),
                *items(row.get("sourceFulltextUrls")),
                *(mapping(item).get("url") for item in items(row.get("links"))),
            ),
            open_pdf_locations=links(row.get("downloadUrl"), row.get("download_url")),
        )

# this is for arxiv api
ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom",
        "os": "http://a9.com/-/spec/opensearch/1.1/"}

# Arxiv API Documentation: https://arxiv.org/help/api/user-manual

class Arxiv:
    source = "arxiv"
    min_interval = 3.0
    url = "https://export.arxiv.org/api/query"

    def __init__(self, client: httpx.Client):
        self.client = client

    def filters(self, request):
        # Enforce publication constraints locally across the same normalized record fields.
        return {}

    def fetch(self, request, query, cursor, timeout):
        terms = re.findall(r"[^\W_]+", query.terms)
        if not terms:
            raise SearchError("unsearchable_query")
        offset = int(cursor or "0")
        params = {
            "search_query": " AND ".join(f"all:{term}" for term in terms),
            "start": offset,
            "max_results": request.limits.page_size,
        }
        entries, total = self._feed(request_bytes(self.client, self.url, params, {}, timeout), strict=True)
        records = [record for entry in entries if (record := self.record(entry)) is not None]
        next_offset = offset + len(entries)
        return Page(records=tuple(records), skipped=len(entries) - len(records),
                    next_cursor=str(next_offset) if entries and next_offset < total else None)

    def lookup(self, identifiers: tuple[str, ...], timeout: float) -> Page:
        """Fetch arXiv's own records for known arXiv IDs in one `id_list` request (RD-12). An ID
        arXiv does not know comes back as an error entry and is skipped, not fatal."""
        if not identifiers or any(not re.fullmatch(r"(?:\d{4}\.\d{4,5}|[a-z.-]+/\d{7})", item) for item in identifiers):
            raise SearchError("unsearchable_query")
        params = {"id_list": ",".join(identifiers), "max_results": len(identifiers)}
        entries, _ = self._feed(request_bytes(self.client, self.url, params, {}, timeout), strict=False)
        records = [record for entry in entries if (record := self.record(entry)) is not None]
        return Page(records=tuple(records), skipped=len(entries) - len(records))

    @staticmethod
    def _feed(body: bytes, *, strict: bool):
        try:
            xml = body.decode("utf-8-sig")
            if re.search(r"<!\s*(?:doctype|entity)\b", xml, re.IGNORECASE):
                raise ValueError("unsupported XML declarations")
            feed = ElementTree.fromstring(xml)
            if feed.tag != f"{{{ATOM['a']}}}feed":
                raise ValueError("missing feed")
            entries = feed.findall("a:entry", ATOM)
            errors = ["/api/errors" in (entry.findtext("a:id", namespaces=ATOM) or "") for entry in entries]
            if strict and any(errors):
                raise SearchError("arxiv_feed_error")
            entries = [entry for entry, error in zip(entries, errors) if not error]
            reported = feed.findtext("os:totalResults", namespaces=ATOM)
            total = int(reported) if strict or reported is not None else len(entries)
        except (ElementTree.ParseError, ValueError, TypeError):
            raise SearchError("malformed_response") from None
        return entries, total

    def record(self, entry):
        def field(path):
            return clean(entry.findtext(path, namespaces=ATOM))

        url = field("a:id") or ""
        match = re.fullmatch(r"https?://arxiv\.org/abs/([^?#]+)", url)
        if not match:
            return None
        identity = match[1]
        published = field("a:published")
        return Record(
            source=self.source, work_id=identity, arxiv_id=identity, kind="preprint",
            doi=field("arxiv:doi"), title=field("a:title"), abstract=field("a:summary"),
            published=published[:10] if published else None,
            authors=tuple(filter(None, map(clean, (
                author.text for author in entry.findall("a:author/a:name", ATOM)
            )))),
            locations=links(url, *(item.get("href") for item in entry.findall("a:link", ATOM)
                                    if item.get("type") == "application/pdf")),
        )
