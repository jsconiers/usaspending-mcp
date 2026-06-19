#!/usr/bin/env python3
"""USAspending.gov MCP server (Python / FastMCP).

Free, key-less access to USAspending.gov — the U.S. government's public record of federal
spending: contract and assistance awards, recipients, agencies, and geographic breakdowns.
No API key or account required.

API docs: https://api.usaspending.gov/  (data covers FY2008-present)
"""
from __future__ import annotations

import datetime as _dt
import logging
import os
import sys
from typing import Annotated, Any, Optional

import httpx
from fastmcp import FastMCP
from pydantic import Field

BASE = "https://api.usaspending.gov/api/v2"
REQUEST_TIMEOUT = 60.0
CACHE_TTL = 600.0

logging.basicConfig(
    stream=sys.stderr,
    level=logging.DEBUG if os.environ.get("DEBUG") == "true" else logging.INFO,
    format="%(asctime)s [usaspending] %(levelname)s %(message)s",
)
log = logging.getLogger("usaspending")

# Award-type code groups (USAspending "award_type_codes")
AWARD_CATEGORIES = {
    "contracts": ["A", "B", "C", "D"],
    "idvs": ["IDV_A", "IDV_B", "IDV_C", "IDV_D", "IDV_E"],
    "grants": ["02", "03", "04", "05"],
    "direct_payments": ["06", "10"],
    "loans": ["07", "08"],
    "other": ["09", "11", "-1"],
}
ASSISTANCE_CATEGORIES = {"grants", "direct_payments", "loans", "other"}


def _all_award_codes() -> list:
    out = []
    for v in AWARD_CATEGORIES.values():
        out.extend(v)
    return out


_client: Optional[httpx.AsyncClient] = None


def _get_client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(
            base_url=BASE, timeout=REQUEST_TIMEOUT, follow_redirects=True,
            headers={"User-Agent": "usaspending-mcp/0.1 (+https://github.com/jsconiers/usaspending-mcp)",
                     "Content-Type": "application/json"},
        )
    return _client


class USAError(Exception):
    pass


_cache: dict = {}


def _ckey(method: str, path: str, payload) -> tuple:
    import json as _json
    return (method, path, _json.dumps(payload, sort_keys=True) if payload is not None else None)


async def _request(method: str, path: str, payload: Optional[dict] = None) -> Any:
    import time
    key = _ckey(method, path, payload)
    hit = _cache.get(key)
    if hit and (time.monotonic() - hit[1]) < CACHE_TTL:
        return hit[0]
    try:
        if method == "GET":
            r = await _get_client().get(path)
        else:
            r = await _get_client().post(path, json=payload)
    except Exception as exc:  # noqa: BLE001
        raise USAError(f"Request to USAspending failed: {exc}") from exc
    if r.status_code == 404:
        raise USAError(f"Not found (404): {path}")
    if r.status_code == 422:
        detail = ""
        try:
            detail = r.json().get("detail") or r.text[:200]
        except Exception:  # noqa: BLE001
            detail = r.text[:200]
        raise USAError(f"Invalid request (422): {detail}")
    try:
        r.raise_for_status()
    except Exception as exc:  # noqa: BLE001
        raise USAError(f"HTTP {r.status_code} from USAspending: {r.text[:200]}") from exc
    try:
        data = r.json()
    except Exception as exc:  # noqa: BLE001
        raise USAError(f"Invalid JSON from {path}") from exc
    _cache[key] = (data, time.monotonic())
    return data


def _today() -> str:
    return _dt.date.today().isoformat()


def _resolve_codes(award_category: Optional[str], award_type_codes: Optional[list]) -> list:
    if award_type_codes:
        return award_type_codes
    if not award_category or award_category == "all":
        return _all_award_codes()
    cat = award_category.lower().strip()
    if cat not in AWARD_CATEGORIES:
        raise USAError(f"Unknown award_category '{award_category}'. "
                       f"Choose from: {', '.join(AWARD_CATEGORIES)}, all.")
    return AWARD_CATEGORIES[cat]


def _build_filters(
    recipient: Optional[str] = None,
    agency: Optional[str] = None,
    agency_role: str = "awarding",
    agency_tier: str = "toptier",
    keyword: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    codes: Optional[list] = None,
    include_time: bool = True,
) -> dict:
    filters: dict = {}
    if codes:
        filters["award_type_codes"] = codes
    if include_time:
        filters["time_period"] = [{
            "start_date": start_date or "2008-01-01",
            "end_date": end_date or _today(),
        }]
    if recipient:
        filters["recipient_search_text"] = [recipient]
    if agency:
        filters["agencies"] = [{"type": agency_role, "tier": agency_tier, "name": agency}]
    if keyword:
        filters["keywords"] = [keyword]
    return filters


mcp = FastMCP("mcp-usaspending-server")


@mcp.tool()
async def usaspending_status() -> dict:
    """Check that the USAspending.gov API is reachable and show basic server info."""
    reachable = None
    note = ""
    try:
        await _request("GET", "/references/toptier_agencies/")
        reachable = True
    except USAError as exc:
        reachable = False
        note = str(exc)
    return {
        "api": BASE,
        "reachable": reachable,
        "dataCoverage": "FY2008-present",
        "awardCategories": list(AWARD_CATEGORIES.keys()) + ["all"],
        "note": note or "No API key required. Public federal spending data.",
    }


@mcp.tool()
async def list_agencies(
    search: Optional[str] = None,
    limit: Annotated[int, Field(ge=1, le=200)] = 50,
) -> dict:
    """List federal toptier agencies (optionally filtered by a name substring), with their toptier codes.

    Use the returned agency_name with the `agency` argument on other tools (e.g. search_awards,
    top_recipients). Results are sorted by budget authority, largest first.
    """
    try:
        data = await _request("GET", "/references/toptier_agencies/")
    except USAError as exc:
        return {"error": str(exc)}
    rows = data.get("results", [])
    if search:
        s = search.lower()
        rows = [a for a in rows if s in (a.get("agency_name", "") or "").lower()
                or s in (a.get("abbreviation", "") or "").lower()]
    rows = sorted(rows, key=lambda a: a.get("budget_authority_amount") or 0, reverse=True)[:limit]
    out = [{
        "agency_name": a.get("agency_name"),
        "abbreviation": a.get("abbreviation"),
        "toptier_code": a.get("toptier_code"),
        "budget_authority_amount": a.get("budget_authority_amount"),
    } for a in rows]
    return {"search": search, "count": len(out), "agencies": out}


_AWARD_FIELDS = [
    "Award ID", "Recipient Name", "Awarding Agency", "Awarding Sub Agency",
    "Award Amount", "Start Date", "End Date", "Description",
]


@mcp.tool()
async def search_awards(
    recipient: Optional[str] = None,
    agency: Optional[str] = None,
    award_category: str = "contracts",
    award_type_codes: Optional[list] = None,
    agency_role: str = "awarding",
    keyword: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    limit: Annotated[int, Field(ge=1, le=100)] = 20,
    page: Annotated[int, Field(ge=1)] = 1,
    order: str = "desc",
) -> dict:
    """Search federal awards (contracts, grants, loans, etc.), newest data, ranked by award amount.

    Filter by `recipient` (company/org name), `agency` (toptier agency name from list_agencies), and
    `award_category` (contracts, idvs, grants, direct_payments, loans, other, or all). `agency_role` is
    'awarding' or 'funding'. Dates are YYYY-MM-DD (default FY2008->today). Each row includes a
    `award_internal_id` you can pass to award_details.
    """
    try:
        codes = _resolve_codes(award_category, award_type_codes)
        filters = _build_filters(recipient=recipient, agency=agency, agency_role=agency_role,
                                 keyword=keyword, start_date=start_date, end_date=end_date, codes=codes)
        payload = {"filters": filters, "fields": _AWARD_FIELDS, "page": page, "limit": limit,
                   "sort": "Award Amount", "order": order}
        data = await _request("POST", "/search/spending_by_award/", payload)
    except USAError as exc:
        return {"error": str(exc)}
    rows = []
    for x in data.get("results", []):
        rows.append({
            "awardId": x.get("Award ID"),
            "recipient": x.get("Recipient Name"),
            "awardingAgency": x.get("Awarding Agency"),
            "awardingSubAgency": x.get("Awarding Sub Agency"),
            "amount": x.get("Award Amount"),
            "startDate": x.get("Start Date"),
            "endDate": x.get("End Date"),
            "description": x.get("Description"),
            "award_internal_id": x.get("generated_internal_id"),
        })
    pm = data.get("page_metadata", {})
    return {
        "awardCategory": award_category, "recipient": recipient, "agency": agency,
        "count": len(rows), "hasNext": pm.get("hasNext"), "page": pm.get("page", page),
        "awards": rows,
    }


@mcp.tool()
async def award_count(
    recipient: Optional[str] = None,
    agency: Optional[str] = None,
    agency_role: str = "awarding",
    keyword: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> dict:
    """Count matching federal awards broken down by type (contracts, grants, loans, idvs, direct payments).

    Same filters as search_awards but returns only counts — a fast way to size a recipient's or agency's
    activity before pulling detail.
    """
    try:
        filters = _build_filters(recipient=recipient, agency=agency, agency_role=agency_role,
                                 keyword=keyword, start_date=start_date, end_date=end_date, codes=None)
        data = await _request("POST", "/search/spending_by_award_count/", {"filters": filters})
    except USAError as exc:
        return {"error": str(exc)}
    return {"recipient": recipient, "agency": agency, "counts": data.get("results", {})}


@mcp.tool()
async def award_details(award_internal_id: str) -> dict:
    """Full detail for one federal award. Pass the `award_internal_id` returned by search_awards
    (e.g. 'CONT_AWD_...'). Returns identifiers, amounts, period of performance, recipient, and agencies."""
    try:
        d = await _request("GET", f"/awards/{award_internal_id}/")
    except USAError as exc:
        return {"error": str(exc)}
    rec = d.get("recipient") or {}
    pop = d.get("period_of_performance") or {}
    aa = d.get("awarding_agency") or {}
    fa = d.get("funding_agency") or {}

    def _ag(a):
        t = (a or {}).get("toptier_agency") or {}
        s = (a or {}).get("subtier_agency") or {}
        return {"toptier": t.get("name"), "subtier": s.get("name")}

    return {
        "award_internal_id": award_internal_id,
        "piid_or_fain": d.get("piid") or d.get("fain") or d.get("uri"),
        "category": d.get("category"),
        "type": d.get("type_description"),
        "description": d.get("description"),
        "totalObligation": d.get("total_obligation"),
        "baseAndAllOptions": d.get("base_and_all_options"),
        "totalOutlay": d.get("total_account_outlay"),
        "dateSigned": d.get("date_signed"),
        "periodOfPerformance": {"start": pop.get("start_date"), "end": pop.get("end_date"),
                                 "potentialEnd": pop.get("potential_end_date")},
        "subawardCount": d.get("subaward_count"),
        "totalSubawardAmount": d.get("total_subaward_amount"),
        "recipient": {"name": rec.get("recipient_name"), "uei": rec.get("recipient_uei"),
                       "duns": rec.get("recipient_unique_id")},
        "awardingAgency": _ag(aa),
        "fundingAgency": _ag(fa),
    }


_CATEGORIES = {
    "recipient", "awarding_agency", "awarding_subagency", "funding_agency",
    "funding_subagency", "cfda", "psc", "naics", "county", "district",
    "state_territory", "country", "federal_account",
}


async def _category(category: str, agency, agency_role, award_category, award_type_codes,
                    start_date, end_date, recipient, keyword, limit) -> dict:
    if category not in _CATEGORIES:
        return {"error": f"Unknown category '{category}'. Choose from: {', '.join(sorted(_CATEGORIES))}."}
    codes = _resolve_codes(award_category, award_type_codes)
    filters = _build_filters(recipient=recipient, agency=agency, agency_role=agency_role,
                             keyword=keyword, start_date=start_date, end_date=end_date, codes=codes)
    data = await _request("POST", f"/search/spending_by_category/{category}/", {"filters": filters, "limit": limit})
    rows = [{"name": r.get("name"), "amount": r.get("amount"), "code": r.get("code"),
             "recipient_id": r.get("recipient_id"), "id": r.get("id")}
            for r in data.get("results", [])]
    return {"category": category, "count": len(rows), "results": rows}


@mcp.tool()
async def top_recipients(
    agency: Optional[str] = None,
    award_category: str = "contracts",
    agency_role: str = "awarding",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    limit: Annotated[int, Field(ge=1, le=100)] = 10,
) -> dict:
    """Top recipients by dollars for a given agency and award category over a period.

    `agency` is a toptier agency name (see list_agencies); omit to rank across all agencies. Returns each
    recipient with total obligated dollars and a recipient_id usable with recipient_details.
    """
    try:
        return await _category("recipient", agency, agency_role, award_category, None,
                               start_date, end_date, None, None, limit)
    except USAError as exc:
        return {"error": str(exc)}


@mcp.tool()
async def spending_by_category(
    category: str,
    agency: Optional[str] = None,
    recipient: Optional[str] = None,
    award_category: str = "contracts",
    agency_role: str = "awarding",
    keyword: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    limit: Annotated[int, Field(ge=1, le=100)] = 10,
) -> dict:
    """Aggregate federal spending grouped by a category and ranked by dollars.

    `category` is one of: recipient, awarding_agency, awarding_subagency, funding_agency, funding_subagency,
    cfda, psc, naics, county, district, state_territory, country, federal_account. Combine with `agency`,
    `recipient`, `keyword`, date range, and `award_category` to scope the aggregation.
    """
    try:
        return await _category(category, agency, agency_role, award_category, None,
                               start_date, end_date, recipient, keyword, limit)
    except USAError as exc:
        return {"error": str(exc)}


_RECIPIENT_AWARD_TYPES = {"all", "contracts", "grants", "direct_payments", "loans", "other"}


@mcp.tool()
async def recipient_search(
    name: str,
    award_category: str = "all",
    limit: Annotated[int, Field(ge=1, le=100)] = 10,
) -> dict:
    """Search federal award recipients by name. Returns matching recipients with UEI, DUNS, total dollars,
    and a recipient_id for recipient_details. `award_category` filters totals (all, contracts, grants,
    direct_payments, loans, other)."""
    at = award_category.lower().strip()
    if at not in _RECIPIENT_AWARD_TYPES:
        at = "all"
    try:
        data = await _request("POST", "/recipient/", {
            "keyword": name, "award_type": at, "order": "desc", "sort": "amount", "limit": limit, "page": 1,
        })
    except USAError as exc:
        return {"error": str(exc)}
    rows = [{"name": r.get("name"), "uei": r.get("uei"), "duns": r.get("duns"),
             "recipient_id": r.get("id"), "level": r.get("recipient_level"), "amount": r.get("amount")}
            for r in data.get("results", [])]
    return {"query": name, "awardType": at, "count": len(rows), "recipients": rows}


@mcp.tool()
async def recipient_details(recipient_id: str) -> dict:
    """Profile for one recipient by recipient_id (from recipient_search or top_recipients): legal name,
    UEI/DUNS, parent entity, business types, location, and lifetime federal totals."""
    try:
        d = await _request("GET", f"/recipient/{recipient_id}/")
    except USAError as exc:
        return {"error": str(exc)}
    loc = d.get("location") or {}
    return {
        "name": d.get("name"), "uei": d.get("uei"), "duns": d.get("duns"),
        "recipient_id": d.get("recipient_id"), "level": d.get("recipient_level"),
        "parentName": d.get("parent_name"), "parentUei": d.get("parent_uei"),
        "businessTypes": d.get("business_types"),
        "location": {"city": loc.get("city_name"), "state": loc.get("state_code"),
                      "zip": loc.get("zip5"), "country": loc.get("country_name")},
        "totalTransactionAmount": d.get("total_transaction_amount"),
        "totalTransactions": d.get("total_transactions"),
        "totalFaceValueLoan": d.get("total_face_value_loan_amount"),
    }


@mcp.tool()
async def spending_by_geography(
    geo_layer: str = "state",
    agency: Optional[str] = None,
    recipient: Optional[str] = None,
    award_category: str = "contracts",
    agency_role: str = "awarding",
    scope: str = "recipient_location",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> dict:
    """Federal spending aggregated geographically. `geo_layer` is 'state', 'county', or 'district';
    `scope` is 'recipient_location' or 'place_of_performance'. Returns per-area totals and per-capita
    figures. Combine with `agency`, `recipient`, date range, and `award_category`."""
    try:
        codes = _resolve_codes(award_category, None)
        filters = _build_filters(recipient=recipient, agency=agency, agency_role=agency_role,
                                 start_date=start_date, end_date=end_date, codes=codes)
        data = await _request("POST", "/search/spending_by_geography/",
                              {"scope": scope, "geo_layer": geo_layer, "filters": filters})
    except USAError as exc:
        return {"error": str(exc)}
    rows = [{"area": r.get("display_name"), "code": r.get("shape_code"),
             "amount": r.get("aggregated_amount"), "population": r.get("population"),
             "perCapita": r.get("per_capita")} for r in data.get("results", [])]
    rows = sorted(rows, key=lambda r: r.get("amount") or 0, reverse=True)
    return {"geoLayer": geo_layer, "scope": scope, "count": len(rows), "areas": rows}


def main() -> None:
    log.info("MCP USAspending Server starting on stdio")
    mcp.run()


if __name__ == "__main__":
    main()
