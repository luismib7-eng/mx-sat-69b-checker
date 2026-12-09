"""Tests for mx-sat-69b-checker.

* Unit tests use a small fixture that reproduces the exact layout of the SAT file
  (Latin-1, 2 preamble lines, 20 verified column names). Fixture RFCs are synthetic.
* `live` tests download the real Listado_completo_69-B.csv and pick real RFCs for every
  status (Definitivo, Presunto, Desvirtuado, Sentencia Favorable) plus a non-existent RFC.
  Run only live tests:  pytest -m live -v
"""

from __future__ import annotations

import gzip
import time

import httpx
import pytest

from src.models import MatchType, Status
from src.scraper import (
    CACHE_KEY,
    CACHE_META_KEY,
    CSV_URL,
    EXPECTED_COLUMNS,
    Index69B,
    download_csv,
    extract_office_number,
    load_csv_bytes,
    make_client,
    normalize_name,
    parse_csv,
    parse_mx_date,
)

NONEXISTENT_RFC = "ZZZZ991231ZZ9"  # valid format, never assigned


def _row(no, rfc, name, status, cols: dict[int, str]) -> list[str]:
    row = [str(no), rfc, name, status] + [""] * 16
    for i, v in cols.items():
        row[i] = v
    return row


def make_fixture_csv() -> bytes:
    import csv
    import io

    buf = io.StringIO()
    buf.write("Información actualizada al 31 de octubre de 2026\n")
    buf.write("Listado completo de contribuyentes (Artículo 69-B del Código Fiscal de la Federación)\n")
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(EXPECTED_COLUMNS)
    w.writerow(_row(1, "AAA010101AA1", "COMERCIALIZADORA ÁGUILA, S.A. DE C.V.", "Definitivo", {
        4: "500-05-2020-1111 de fecha 10 de enero de 2020", 5: "15/01/2020",
        12: "500-05-2020-9999 de fecha 1 de julio de 2020", 13: "03/07/2020", 15: "20/07/2020",
    }))
    w.writerow(_row(2, "BBB020202BB2", "SERVICIOS INTEGRALES PEÑA SC", "Presunto", {
        4: "500-39-00-02-2026-3333 de fecha 2 de octubre de 2026", 5: "05/10/2026", 7: "20/10/2026",
    }))
    w.writerow(_row(3, "CCC030303CC3", "CONSTRUCTORA DEL NORTE SA DE CV", "Desvirtuado", {
        8: "500-05-2024-4444 de fecha 12 de marzo de 2024", 9: "14/03/2024", 11: "2024-03-28",
    }))
    w.writerow(_row(4, "DDD040404DD4", "LOGISTICA PACIFICO S DE RL DE CV", "Sentencia Favorable", {
        16: "500-05-2025-5555", 17: "01/02/2025", 19: "10 de febrero de 2025",
    }))
    return buf.getvalue().encode("latin-1")


@pytest.fixture(scope="module")
def index() -> Index69B:
    return Index69B.build(parse_csv(make_fixture_csv()))


class MemoryStore:
    def __init__(self):
        self.data = {}

    async def get_value(self, key, default_value=None):
        return self.data.get(key, default_value)

    async def set_value(self, key, value, content_type=None):
        self.data[key] = value


# ----------------------------------------------------------------- unit


def test_fixture_is_latin1_not_utf8():
    raw = make_fixture_csv()
    with pytest.raises(UnicodeDecodeError):
        raw.decode("utf-8")
    assert len(parse_csv(raw)) == 4


def test_status_specific_columns(index):
    d = index.check_rfc("aaa010101aa1")[0]
    assert d.status == Status.DEFINITIVO and d.match_type == MatchType.EXACT_RFC
    assert d.sat_office_number == "500-05-2020-9999"
    assert d.sat_publication_date == "2020-07-03T00:00:00-06:00"
    assert d.dof_publication_date == "2020-07-20T00:00:00-06:00"

    p = index.check_rfc("BBB020202BB2")[0]
    assert (p.status, p.sat_office_number, p.dof_publication_date) == (
        Status.PRESUNTO, "500-39-00-02-2026-3333", "2026-10-20T00:00:00-06:00")
    dv = index.check_rfc("CCC030303CC3")[0]
    assert dv.status == Status.DESVIRTUADO and dv.dof_publication_date == "2024-03-28T00:00:00-06:00"
    sf = index.check_rfc("DDD040404DD4")[0]
    assert sf.status == Status.SENTENCIA_FAVORABLE and sf.dof_publication_date == "2025-02-10T00:00:00-06:00"


def test_not_listed_and_invalid(index):
    r = index.check_rfc(NONEXISTENT_RFC)
    assert len(r) == 1 and r[0].status == Status.NOT_LISTED and r[0].match_type == MatchType.NO_MATCH
    assert r[0].rfc == NONEXISTENT_RFC and r[0].checked_at.endswith("-06:00")
    bad = index.check_rfc("hola")[0]
    assert bad.match_type == MatchType.INVALID_RFC and bad.rfc is None
    assert index.check_rfc(NONEXISTENT_RFC, include_not_found=False) == []


def test_name_partial_and_fuzzy(index):
    r = index.search_name("aguila")
    assert r[0].match_type == MatchType.PARTIAL_NAME and r[0].rfc == "AAA010101AA1"
    f = index.search_name("Constructora Norte S.A. de C.V.", threshold=80)
    assert f and f[0].rfc == "CCC030303CC3" and f[0].match_type == MatchType.FUZZY_NAME
    none = index.search_name("Empresa Inexistente XYZ")
    assert none[0].status == Status.NOT_LISTED and none[0].match_type == MatchType.NO_MATCH


def test_output_is_flat_json(index):
    item = index.check_rfc("AAA010101AA1")[0].model_dump(mode="json")
    assert set(item) == {"query", "match_type", "rfc", "taxpayer_name", "status", "sat_office_number",
                         "sat_publication_date", "dof_publication_date", "checked_at", "source_url"}
    assert all(not isinstance(v, (dict, list)) for v in item.values())


@pytest.mark.parametrize("raw,expected", [
    ("15/01/2020", "2020-01-15T00:00:00-06:00"),
    ("2024-03-28", "2024-03-28T00:00:00-06:00"),
    ("10 de febrero de 2025", "2025-02-10T00:00:00-06:00"),
    ("03-oct-26", "2026-10-03T00:00:00-06:00"),
    ("", None), (None, None), ("sin fecha", None),
])
def test_parse_mx_date(raw, expected):
    assert parse_mx_date(raw) == expected


def test_office_number_and_name_normalization():
    assert extract_office_number("500-05-2020-9999 de fecha 1 de julio de 2020") == "500-05-2020-9999"
    assert extract_office_number("  ") is None
    assert normalize_name("Comercializadora Águila, S.A. de C.V.") == "COMERCIALIZADORA AGUILA"


async def test_cache_ttl_and_revalidation():
    raw = make_fixture_csv()
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if request.headers.get("if-none-match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(200, content=raw, headers={"etag": '"v1"'})

    store = MemoryStore()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        b1, o1 = await load_csv_bytes(store, client)
        b2, o2 = await load_csv_bytes(store, client)
        assert (o1, o2, calls["n"]) == ("download", "cache", 1)
        assert gzip.decompress(store.data[CACHE_KEY]) == raw
        store.data[CACHE_META_KEY]["fetched_at"] = time.time() - 25 * 3600  # expire
        b3, o3 = await load_csv_bytes(store, client)
        assert o3 == "revalidated" and b3 == raw and calls["n"] == 2


async def test_download_retries_with_backoff():
    attempts = {"n": 0}

    def handler(request):
        attempts["n"] += 1
        return httpx.Response(503) if attempts["n"] < 3 else httpx.Response(200, content=b"ok")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        body, _ = await download_csv(client, base_delay=0.01)
    assert body == b"ok" and attempts["n"] == 3


# ----------------------------------------------------------------- live (real SAT data)


@pytest.fixture(scope="module")
def live_index() -> Index69B:
    import asyncio

    async def fetch():
        async with make_client() as client:
            raw, _ = await download_csv(client, CSV_URL)
        return raw

    try:
        raw = asyncio.run(fetch())
    except Exception as exc:  # network blocked etc.
        pytest.skip(f"SAT CSV not reachable: {exc}")
    return Index69B.build(parse_csv(raw))


@pytest.mark.live
def test_live_layout_and_size(live_index):
    assert len(live_index.records) > 10_000


@pytest.mark.live
@pytest.mark.parametrize("status", [Status.DEFINITIVO, Status.PRESUNTO, Status.DESVIRTUADO, Status.SENTENCIA_FAVORABLE])
def test_live_real_rfc_per_status(live_index, status):
    rec = next(r for r in live_index.records if r.status == status and len(live_index.by_rfc[r.rfc]) == 1)
    res = live_index.check_rfc(rec.rfc)
    print(f"\n[live] {status.value}: {rec.rfc} | {rec.taxpayer_name} | office={res[0].sat_office_number} "
          f"sat={res[0].sat_publication_date} dof={res[0].dof_publication_date}")
    assert res[0].match_type == MatchType.EXACT_RFC and res[0].status == status
    assert res[0].taxpayer_name
    if status != Status.SENTENCIA_FAVORABLE:
        assert res[0].sat_publication_date or res[0].dof_publication_date


@pytest.mark.live
def test_live_nonexistent_rfc(live_index):
    res = live_index.check_rfc(NONEXISTENT_RFC)
    assert res[0].status == Status.NOT_LISTED and res[0].match_type == MatchType.NO_MATCH
