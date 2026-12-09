"""Download, cache and query the official SAT Article 69-B CFF "Listado completo" CSV.

Verified source (Dec 2026), linked from
https://www.sat.gob.mx/minisitio/DatosAbiertos/contribuyentes_publicados.html :
  Listado_completo_69-B.csv  -> Latin-1, 2 preamble lines, header on line 3, 20 columns.
"""

from __future__ import annotations

import asyncio
import csv
import gzip
import io
import logging
import re
import time
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

import httpx
from rapidfuzz import fuzz, process

from .models import CheckResult, MatchType, Record69B, Status

log = logging.getLogger(__name__)

SOURCE_PAGE_URL = "https://www.sat.gob.mx/minisitio/DatosAbiertos/contribuyentes_publicados.html"
CSV_URL = (
    "https://wu1agsprosta001.blob.core.windows.net/agsc-publicaciones/"
    "Datos_abiertos/Documents_AGAFF/Listado_completo_69-B.csv"
)
CSV_ENCODING = "latin-1"
CSV_SKIP_LINES = 2

CACHE_STORE_NAME = "mx-sat-69b-cache"  # Apify named KV store (lowercase/hyphens only)
CACHE_KEY = "SAT_69B_CACHE"  # gzip-compressed raw CSV bytes
CACHE_META_KEY = "SAT_69B_CACHE_META"  # {"fetched_at": epoch, "etag": ..., "last_modified": ...}
CACHE_TTL_SECONDS = 24 * 3600

MX_TZ = timezone(timedelta(hours=-6), name="CST")  # Mexico City / Guadalajara (no DST since 2022)

# Exact column names verified against the live CSV.
COL_RFC = "RFC"
COL_NAME = "Nombre del Contribuyente"
COL_STATUS = "Situación del contribuyente"
EXPECTED_COLUMNS = [
    "No",
    "RFC",
    "Nombre del Contribuyente",
    "Situación del contribuyente",
    "Número y fecha de oficio global de presunción SAT",
    "Publicación página SAT presuntos",
    "Número y fecha de oficio global de presunción DOF",
    "Publicación DOF presuntos",
    "Número y fecha de oficio global de contribuyentes que desvirtuaron SAT",
    "Publicación página SAT desvirtuados",
    "Número y fecha de oficio global de contribuyentes que desvirtuaron DOF",
    "Publicación DOF desvirtuados",
    "Número y fecha de oficio global de definitivos SAT",
    "Publicación página SAT definitivos",
    "Número y fecha de oficio global de definitivos DOF",
    "Publicación DOF definitivos",
    "Número y fecha de oficio global de sentencia favorable SAT",
    "Publicación página SAT sentencia favorable",
    "Número y fecha de oficio global de sentencia favorable DOF",
    "Publicación DOF sentencia favorable",
]

# Per current status: (SAT office column, SAT publication column, DOF publication column)
STATUS_COLUMNS: dict[Status, tuple[str, str, str]] = {
    Status.PRESUNTO: (
        "Número y fecha de oficio global de presunción SAT",
        "Publicación página SAT presuntos",
        "Publicación DOF presuntos",
    ),
    Status.DESVIRTUADO: (
        "Número y fecha de oficio global de contribuyentes que desvirtuaron SAT",
        "Publicación página SAT desvirtuados",
        "Publicación DOF desvirtuados",
    ),
    Status.DEFINITIVO: (
        "Número y fecha de oficio global de definitivos SAT",
        "Publicación página SAT definitivos",
        "Publicación DOF definitivos",
    ),
    Status.SENTENCIA_FAVORABLE: (
        "Número y fecha de oficio global de sentencia favorable SAT",
        "Publicación página SAT sentencia favorable",
        "Publicación DOF sentencia favorable",
    ),
}

RFC_RE = re.compile(r"^[A-ZÑ&]{3,4}\d{6}[A-Z0-9]{3}$")

_MONTHS = {
    "enero": 1, "ene": 1, "febrero": 2, "feb": 2, "marzo": 3, "mar": 3, "abril": 4, "abr": 4,
    "mayo": 5, "may": 5, "junio": 6, "jun": 6, "julio": 7, "jul": 7, "agosto": 8, "ago": 8,
    "septiembre": 9, "setiembre": 9, "sep": 9, "sept": 9, "set": 9, "octubre": 10, "oct": 10,
    "noviembre": 11, "nov": 11, "diciembre": 12, "dic": 12,
}

_LEGAL_SUFFIXES = re.compile(
    r"\b(S\s*A\s*P\s*I|S\s*A\s*B|S\s*A|S\s*DE\s*R\s*L|S\s*C|S\s*A\s*S|S\s*EN\s*C|A\s*C|"
    r"DE\s*C\s*V|DE\s*R\s*L|DE\s*C\s*V\s*SOFOM|SOFOM|E\s*N\s*R|E\s*R)\b"
)


# --------------------------------------------------------------------------- helpers


def now_mx_iso() -> str:
    return datetime.now(MX_TZ).replace(microsecond=0).isoformat()


def normalize_rfc(value: str) -> str:
    return re.sub(r"[\s\-_.]", "", value or "").upper()


def is_valid_rfc(rfc: str) -> bool:
    return bool(RFC_RE.match(rfc))


def normalize_name(value: str) -> str:
    """Uppercase, strip accents/punctuation and common Mexican legal-entity suffixes."""
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).upper()
    text = re.sub(r"[^A-Z0-9&\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = _LEGAL_SUFFIXES.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def parse_mx_date(value: str | None) -> str | None:
    """Parse SAT/DOF date strings to ISO 8601 at 00:00 Mexico time (UTC-6).

    Accepts dd/mm/yyyy, dd-mm-yyyy, yyyy-mm-dd, 'dd de <mes> de yyyy', 'dd-<mes>-yy(yy)'.
    Returns None when nothing date-like is found.
    """
    if not value:
        return None
    s = value.strip().lower()
    if not s:
        return None
    y = m = d = None
    if mt := re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", s):
        y, m, d = int(mt[1]), int(mt[2]), int(mt[3])
    elif mt := re.search(r"(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})", s):
        d, m, y = int(mt[1]), int(mt[2]), int(mt[3])
    elif mt := re.search(r"(\d{1,2})\s*(?:de\s+|[-/ ])\s*([a-záéíóú]+)\.?\s*(?:de(?:l)?\s+|[-/ ])\s*(\d{2,4})", s):
        month = _MONTHS.get(mt[2].replace("á", "a").replace("é", "e"))
        if month:
            d, m, y = int(mt[1]), month, int(mt[3])
    if y is None:
        return None
    if y < 100:
        y += 2000
    try:
        return datetime(y, m, d, tzinfo=MX_TZ).isoformat()
    except ValueError:
        return None


def extract_office_number(value: str | None) -> str | None:
    """'500-05-2026-12345 de fecha 1 de octubre de 2026' -> '500-05-2026-12345'."""
    if not value:
        return None
    s = re.sub(r"\s+", " ", value).strip()
    if not s:
        return None
    s = re.split(r"\s+de\s+fecha\s+|,\s*de\s+fecha|\s+del?\s+\d{1,2}\s+de\s+", s, maxsplit=1, flags=re.I)[0]
    return s.strip(" ,;") or None


def _parse_status(raw: str) -> Status | None:
    key = normalize_name(raw)
    for st in (Status.PRESUNTO, Status.DESVIRTUADO, Status.DEFINITIVO, Status.SENTENCIA_FAVORABLE):
        if key == normalize_name(st.value):
            return st
    return None


# --------------------------------------------------------------------------- parsing


def parse_csv(raw: bytes) -> list[Record69B]:
    text = raw.decode(CSV_ENCODING)
    lines = text.splitlines()
    body = "\n".join(lines[CSV_SKIP_LINES:])
    reader = csv.DictReader(io.StringIO(body))
    header = [h.strip() for h in (reader.fieldnames or [])]
    reader.fieldnames = header
    missing = [c for c in (COL_RFC, COL_NAME, COL_STATUS) if c not in header]
    if missing:
        raise ValueError(f"SAT 69-B CSV layout changed; missing columns {missing}. Header: {header}")

    records: list[Record69B] = []
    for row in reader:
        rfc = normalize_rfc(row.get(COL_RFC) or "")
        status = _parse_status(row.get(COL_STATUS) or "")
        if not rfc or status is None:
            continue
        office_col, sat_col, dof_col = STATUS_COLUMNS[status]
        records.append(
            Record69B(
                rfc=rfc,
                taxpayer_name=re.sub(r"\s+", " ", (row.get(COL_NAME) or "")).strip(),
                status=status,
                sat_office_number=extract_office_number(row.get(office_col)),
                sat_publication_date=parse_mx_date(row.get(sat_col)),
                dof_publication_date=parse_mx_date(row.get(dof_col)),
            )
        )
    return records


# --------------------------------------------------------------------------- download + cache


class KVStoreLike(Protocol):
    async def get_value(self, key: str, default_value: Any = None) -> Any: ...
    async def set_value(self, key: str, value: Any, content_type: str | None = None) -> None: ...


async def download_csv(
    client: httpx.AsyncClient,
    url: str = CSV_URL,
    *,
    etag: str | None = None,
    retries: int = 4,
    base_delay: float = 1.5,
) -> tuple[bytes | None, dict[str, str]]:
    """GET the CSV with exponential backoff. Returns (None, headers) on 304 Not Modified."""
    headers = {"If-None-Match": etag} if etag else {}
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            resp = await client.get(url, headers=headers)
            if resp.status_code == 304:
                return None, dict(resp.headers)
            if resp.status_code in (429, 500, 502, 503, 504):
                raise httpx.HTTPStatusError(f"HTTP {resp.status_code}", request=resp.request, response=resp)
            resp.raise_for_status()
            return resp.content, dict(resp.headers)
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            last_exc = exc
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code < 500 and exc.response.status_code != 429:
                raise
            delay = base_delay * (2**attempt)
            log.warning("SAT CSV download failed (%s), retry %d/%d in %.1fs", exc, attempt + 1, retries, delay)
            await asyncio.sleep(delay)
    raise RuntimeError(f"Could not download SAT 69-B CSV after {retries} attempts: {last_exc}")


async def load_csv_bytes(
    store: KVStoreLike | None,
    client: httpx.AsyncClient,
    *,
    force_refresh: bool = False,
    ttl_seconds: int = CACHE_TTL_SECONDS,
) -> tuple[bytes, str]:
    """Return raw CSV bytes, using the KV-store cache when fresh. Second value: 'cache'|'download'|'revalidated'."""
    meta: dict[str, Any] = {}
    cached: bytes | None = None
    if store is not None:
        meta = await store.get_value(CACHE_META_KEY) or {}
        blob = await store.get_value(CACHE_KEY)
        if blob:
            try:
                cached = gzip.decompress(blob)
            except OSError:
                cached = None
        age = time.time() - float(meta.get("fetched_at", 0))
        if cached and not force_refresh and age < ttl_seconds:
            log.info("Using cached SAT 69-B CSV (age %.0f min)", age / 60)
            return cached, "cache"

    raw, headers = await download_csv(client, etag=meta.get("etag") if cached else None)
    origin = "download"
    if raw is None:  # 304: cached copy is still current
        raw, origin = cached, "revalidated"  # type: ignore[assignment]
    if store is not None:
        if origin == "download":
            await store.set_value(CACHE_KEY, gzip.compress(raw, 6), content_type="application/gzip")
        await store.set_value(
            CACHE_META_KEY,
            {
                "fetched_at": time.time(),
                "etag": headers.get("etag") or meta.get("etag"),
                "last_modified": headers.get("last-modified") or meta.get("last_modified"),
                "bytes": len(raw),
            },
        )
    return raw, origin  # type: ignore[return-value]


# --------------------------------------------------------------------------- lookup


@dataclass
class Index69B:
    records: list[Record69B]
    by_rfc: dict[str, list[Record69B]] = field(default_factory=dict)
    names: list[str] = field(default_factory=list)

    @classmethod
    def build(cls, records: list[Record69B]) -> "Index69B":
        by_rfc: dict[str, list[Record69B]] = defaultdict(list)
        for r in records:
            by_rfc[r.rfc].append(r)
        return cls(records=records, by_rfc=dict(by_rfc), names=[normalize_name(r.taxpayer_name) for r in records])

    def _result(self, query: str, match: MatchType, rec: Record69B | None, checked_at: str) -> CheckResult:
        if rec is None:
            rfc = normalize_rfc(query)
            return CheckResult(query=query, match_type=match, status=Status.NOT_LISTED,
                               rfc=rfc if is_valid_rfc(rfc) else None,
                               checked_at=checked_at, source_url=CSV_URL)
        return CheckResult(query=query, match_type=match, checked_at=checked_at, source_url=CSV_URL, **rec.model_dump())

    def check_rfc(self, query: str, *, include_not_found: bool = True, checked_at: str | None = None) -> list[CheckResult]:
        checked_at = checked_at or now_mx_iso()
        rfc = normalize_rfc(query)
        hits = self.by_rfc.get(rfc, [])
        if hits:
            return [self._result(query, MatchType.EXACT_RFC, r, checked_at) for r in hits]
        if not include_not_found:
            return []
        match = MatchType.NO_MATCH if is_valid_rfc(rfc) else MatchType.INVALID_RFC
        return [self._result(query, match, None, checked_at)]

    def search_name(
        self,
        query: str,
        *,
        limit: int = 5,
        threshold: int = 88,
        include_not_found: bool = True,
        checked_at: str | None = None,
    ) -> list[CheckResult]:
        checked_at = checked_at or now_mx_iso()
        q = normalize_name(query)
        out: list[CheckResult] = []
        if q:
            partial = [i for i, n in enumerate(self.names) if q in n]
            partial.sort(key=lambda i: (len(self.names[i]) - len(q), i))
            out = [self._result(query, MatchType.PARTIAL_NAME, self.records[i], checked_at) for i in partial[:limit]]
            if len(out) < limit:
                seen = set(partial)
                fuzzy = process.extract(q, self.names, scorer=fuzz.token_set_ratio, score_cutoff=threshold, limit=limit * 3)
                for _name, _score, i in fuzzy:
                    if i in seen:
                        continue
                    seen.add(i)
                    out.append(self._result(query, MatchType.FUZZY_NAME, self.records[i], checked_at))
                    if len(out) >= limit:
                        break
        if not out and include_not_found:
            out = [CheckResult(query=query, match_type=MatchType.NO_MATCH, status=Status.NOT_LISTED,
                               checked_at=checked_at, source_url=CSV_URL)]
        return out


def make_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(60.0, connect=15.0),
        follow_redirects=True,
        headers={"User-Agent": "Mozilla/5.0 (compatible; mx-sat-69b-checker/1.0; +https://apify.com)"},
        http2=False,
    )
