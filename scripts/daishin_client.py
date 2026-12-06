"""
Daishin Securities IPO Subscription Schedule API Client
=======================================================
Scrapes the public IPO subscription schedule and competition ratio data
from https://www.daishin.com/g.ds?m=194&p=1031&v=681

Endpoints discovered via HTML analysis (no authentication required):
- List:   POST https://www.daishin.com/g.ds?m=194&p=1031&v=681
- Detail: POST https://www.daishin.com/g.ds?p=1033&v=683&m=194
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime
from html.parser import HTMLParser
from typing import Any
from urllib import request, parse


BASE_URL = "https://www.daishin.com"
LIST_URL = f"{BASE_URL}/g.ds?m=194&p=1031&v=681"
DETAIL_URL = f"{BASE_URL}/g.ds?p=1033&v=683&m=194"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Content-Type": "application/x-www-form-urlencoded",
    "Referer": LIST_URL,
}


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------

def _post(url: str, data: dict[str, str]) -> str:
    """POST form data and return response HTML as a string."""
    encoded = parse.urlencode(data).encode("utf-8")
    req = request.Request(url, data=encoded, headers=HEADERS, method="POST")
    with request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", errors="replace")


# ---------------------------------------------------------------------------
# HTML parsing helpers
# ---------------------------------------------------------------------------

def _strip_tags(html: str) -> str:
    """Remove HTML tags and unescape entities."""

    class Stripper(HTMLParser):
        def __init__(self):
            super().__init__()
            self.text: list[str] = []

        def handle_data(self, data: str) -> None:
            self.text.append(data)

    s = Stripper()
    s.feed(html)
    return " ".join(s.text).strip()


def _parse_number(text: str) -> str:
    """Clean a numeric string: remove commas, '원', '주', etc."""
    return text.replace(",", "").replace("원", "").replace("주", "").strip()


def _parse_ratio(text: str) -> float | None:
    """Parse a competition ratio string like '834.73 : 1' -> 834.73."""
    text = text.strip()
    m = re.match(r"([\d,.]+)\s*:\s*1", text)
    if m:
        try:
            return float(m.group(1).replace(",", ""))
        except ValueError:
            return None
    return None


def _parse_timestamp(html: str) -> str | None:
    """Extract the query timestamp from the resultBox div."""
    m = re.search(
        r'<span class="info">([^<]*조회완료[^<]*)</span>', html
    )
    if not m:
        m = re.search(
            r'<span class="info">([^<]*(?:자료가 계속됩니다|조회완료)[^<]*)</span>',
            html,
        )
    if m:
        return _strip_tags(m.group(1)).strip()
    return None


# ---------------------------------------------------------------------------
# List-page parser
# ---------------------------------------------------------------------------

def _parse_list_html(html: str) -> tuple[list[dict[str, Any]], dict[str, str] | None]:
    """
    Parse the IPO list table from the HTML response.

    Returns:
        (entries, cont_params)
        where cont_params is the contForm hidden fields (or None if no next page).
    """
    entries: list[dict[str, Any]] = []

    # --- data table rows ---
    # Find the main summary table
    table_m = re.search(
        r'<table[^>]*summary="일정/경쟁률 조회[^"]*"[^>]*>(.*?)</table>',
        html, re.DOTALL,
    )
    if not table_m:
        return entries, None

    table_html = table_m.group(1)

    # Extract each <tr> in <tbody>
    tbody_m = re.search(r'<tbody>(.*?)</tbody>', table_html, re.DOTALL)
    if not tbody_m:
        return entries, None

    tbody_html = tbody_m.group(1)
    rows = re.findall(r'<tr>(.*?)</tr>', tbody_html, re.DOTALL)

    for row in rows:
        cells = re.findall(r'<td[^>]*>(.*?)</td>', row, re.DOTALL)
        if len(cells) < 7:
            continue

        type_text = _strip_tags(cells[0])
        code_cell = cells[1]
        date_text = _strip_tags(cells[2])
        price_text = _strip_tags(cells[3])
        total_ratio_text = _strip_tags(cells[4])
        prop_ratio_text = _strip_tags(cells[5])
        sub_count_text = _strip_tags(cells[6])

        # Extract the internal sno from onclick="goPbof(SNO)"
        sno_m = re.search(r'goPbof\((\w+)\)', code_cell)
        sno = sno_m.group(1) if sno_m else None

        # Extract code and name from "CODE&nbsp;NAME"
        name_raw = _strip_tags(code_cell)
        # name_raw looks like "3616  (주)에이엘로봇" or "8050 대신[Balance] ELB 194회"
        name_parts = re.split(r'\s+', name_raw, maxsplit=1)
        code = name_parts[0] if name_parts else ""
        name = name_parts[1] if len(name_parts) > 1 else ""

        # Parse date range
        sub_dates_raw = date_text.strip()
        date_parts = re.split(r'[~\-]', sub_dates_raw)
        sub_start = date_parts[0].strip() if date_parts else ""
        sub_end = date_parts[1].strip() if len(date_parts) > 1 else sub_start

        # Parse price (remove 원 and commas)
        price_str = _parse_number(price_text)
        try:
            offer_price = int(price_str)
        except ValueError:
            offer_price = None

        # Parse competition ratios
        total_ratio = _parse_ratio(total_ratio_text)
        prop_ratio = _parse_ratio(prop_ratio_text)

        # Parse subscription count
        try:
            sub_count = int(_parse_number(sub_count_text))
        except ValueError:
            sub_count = None

        entries.append({
            "type": type_text,
            "code": code,
            "name": name,
            "internal_sno": sno,
            "subscription_start": sub_start,
            "subscription_end": sub_end,
            "offer_price_krw": offer_price,
            "total_competition_ratio": total_ratio,
            "proportional_competition_ratio": prop_ratio,
            "subscription_count": sub_count,
        })

    # --- contForm for next page ---
    # contForm is always present in the HTML but only valid when nk_pbof_sno is non-empty.
    # The resultBox says "자료가 계속됩니다" when there are more pages.
    cont_params: dict[str, str] | None = None
    if "자료가 계속됩니다" in html:
        cont_m = re.search(
            r'<form id="contForm"[^>]*>(.*?)</form>', html, re.DOTALL
        )
        if cont_m:
            cont_html = cont_m.group(1)
            inputs = re.findall(r'<input[^>]+name="([^"]+)"[^>]+value="([^"]*)"', cont_html)
            params = {name: val for name, val in inputs}
            # Only paginate if we have a valid cursor (nk_pbof_sno must be non-empty)
            if params.get("nk_pbof_sno"):
                cont_params = params

    return entries, cont_params


# ---------------------------------------------------------------------------
# Detail-page parser
# ---------------------------------------------------------------------------

def _parse_detail_html(html: str) -> dict[str, Any]:
    """Parse IPO detail page and return a dict of relevant fields."""
    result: dict[str, Any] = {}

    # Find all label/value pairs in the detail tables
    # Pattern: <td class="title"><span>LABEL</span></td><td><div class="tdArea">VALUE</div></td>
    pairs = re.findall(
        r'<td[^>]*class="title"[^>]*><span[^>]*>(.*?)</span></td>\s*'
        r'<td[^>]*>\s*<div class="tdArea">(.*?)</div>\s*</td>',
        html, re.DOTALL,
    )

    label_map = {
        "발행가": "offer_price_krw",
        "청약일자": "subscription_dates",
        "환불일자": "refund_date",
        "납입일자": "payment_date",
        "당사배정물량": "broker_allocated_shares",
        "일반(균등)물량": "equal_allocation_shares",
        "일반(비례)물량": "proportional_allocation_shares",
        "공모주식수": "ipo_total_shares",
        "청약증거금": "subscription_margin_pct",
        "주간사": "lead_underwriter",
        "상장일": "listing_date",
        "기관 경쟁률": "institutional_competition_ratio",
        "결산월": "fiscal_year_end_month",
        "주제품": "main_product",
        "상장종목코드": "listing_code",
        "청약한도": "subscription_limit",
        "청약시간": "subscription_hours",
    }

    for label_html, value_html in pairs:
        label = _strip_tags(label_html).strip()
        value = _strip_tags(value_html).strip()

        if label in label_map:
            field = label_map[label]

            # Type coercions
            if field in ("offer_price_krw", "broker_allocated_shares",
                         "equal_allocation_shares", "proportional_allocation_shares",
                         "ipo_total_shares"):
                num_str = _parse_number(value)
                try:
                    result[field] = int(num_str)
                except ValueError:
                    result[field] = value or None
            elif field == "institutional_competition_ratio":
                result[field] = _parse_ratio(value)
            else:
                result[field] = value or None

    return result


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def fetch_ipo_list(
    year: int,
    month: int,
    include_details: bool = True,
) -> list[dict[str, Any]]:
    """
    Fetch all IPOs for a given year/month from Daishin Securities.

    Args:
        year: 4-digit year (e.g. 2026)
        month: 1-12
        include_details: If True, also fetch the detail page for each IPO
                         that has a valid internal_sno (공모주 type with link).

    Returns:
        List of dicts, each representing one IPO/subscription offering.
    """
    mm = f"{month:02d}"
    stand_date = f"{year}{mm}"

    # Initial request
    data = {
        "pbof_sno": "",
        "stand_date": stand_date,
        "stand_date_y": str(year),
        "stand_date_m": mm,
    }
    html = _post(LIST_URL, data)
    timestamp = _parse_timestamp(html)
    all_entries, cont_params = _parse_list_html(html)

    # Pagination
    while cont_params:
        html = _post(LIST_URL, cont_params)
        timestamp = _parse_timestamp(html)
        more_entries, cont_params = _parse_list_html(html)
        if not more_entries:
            break
        all_entries.extend(more_entries)

    # Attach timestamp to all entries
    for entry in all_entries:
        entry["query_timestamp"] = timestamp

    # Optionally fetch detail pages
    if include_details:
        for entry in all_entries:
            sno = entry.get("internal_sno")
            if sno:
                try:
                    detail_data = {
                        "pbof_sno": sno,
                        "stand_date": stand_date,
                        "stand_date_y": str(year),
                        "stand_date_m": mm,
                    }
                    detail_html = _post(DETAIL_URL, detail_data)
                    detail = _parse_detail_html(detail_html)
                    # Merge detail fields (detail wins on overlap)
                    entry.update(detail)
                except Exception as exc:
                    entry["detail_error"] = str(exc)

    # Compute subscribed shares if we have ratio + allocated shares
    for entry in all_entries:
        ratio = entry.get("total_competition_ratio")
        allocated = entry.get("broker_allocated_shares")
        if ratio is not None and allocated is not None and ratio > 0:
            entry["subscribed_shares_estimated"] = int(ratio * allocated)

    return all_entries


def get_current_month_ipos(include_details: bool = True) -> list[dict[str, Any]]:
    """Convenience wrapper: fetch IPOs for the current month."""
    now = datetime.now()
    return fetch_ipo_list(now.year, now.month, include_details=include_details)


def get_months_ipos(
    months: list[tuple[int, int]],
    include_details: bool = True,
) -> list[dict[str, Any]]:
    """
    Fetch IPOs across multiple (year, month) pairs.

    Args:
        months: list of (year, month) tuples
        include_details: whether to fetch detail pages

    Returns:
        Combined list of dicts.
    """
    results: list[dict[str, Any]] = []
    for year, month in months:
        entries = fetch_ipo_list(year, month, include_details=include_details)
        for e in entries:
            e["query_year"] = year
            e["query_month"] = month
        results.extend(entries)
    return results


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    """
    Fetch IPOs for the current month (and optionally past months) and print JSON.

    Usage:
        python api_client.py                    # current month only
        python api_client.py 2026 11            # specific month
        python api_client.py 2026 11 2026 10    # multiple months
    """
    args = sys.argv[1:]

    if len(args) == 0:
        # Default: current month
        entries = get_current_month_ipos(include_details=True)
    elif len(args) == 2:
        year, month = int(args[0]), int(args[1])
        entries = fetch_ipo_list(year, month, include_details=True)
    elif len(args) >= 4 and len(args) % 2 == 0:
        # Pairs of year month year month ...
        months = [(int(args[i]), int(args[i + 1])) for i in range(0, len(args), 2)]
        entries = get_months_ipos(months, include_details=True)
    else:
        print(
            "Usage:\n"
            "  python api_client.py                   # current month\n"
            "  python api_client.py YYYY MM            # specific month\n"
            "  python api_client.py YYYY MM YYYY MM    # multiple months",
            file=sys.stderr,
        )
        sys.exit(1)

    print(json.dumps(entries, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
