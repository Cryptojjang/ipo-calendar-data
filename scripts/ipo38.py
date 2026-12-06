#!/usr/bin/env python3
"""
38.co.kr Korean IPO Data Client

Fetches three datasets from 38.co.kr (pages are EUC-KR encoded):

  1. Demand-forecast results (o=r1): company, forecast date, offer price band,
     final offer price, offering amount (millions KRW), institutional competition
     ratio, lock-up commitment %, underwriters — with pagination support.

  2. IPO subscription schedule (o=k): company, subscription period, final offer
     price, offer price band, subscription competition ratio, underwriters.

  3. Recent IPO news (from /html/news/index.htm?m=IPO) whose title contains
     '청약경쟁률': overall ratio, proportional ratio (비례경쟁률), and
     broker/underwriter.

All pages use EUC-KR encoding.  38.co.kr requires a legacy TLS adapter
(the site does not support modern TLS cipher suites).

Usage
-----
    python api_client.py

Returns dicts; main() prints JSON to stdout.
"""

import json
import re
import ssl
import sys
import warnings
from typing import Dict, List, Optional, Tuple
from urllib.parse import urljoin

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.ssl_ import create_urllib3_context

warnings.filterwarnings("ignore", message="Unverified HTTPS")

BASE_URL = "https://www.38.co.kr"

_HEADERS: Dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    # Avoid 'br' — it needs brotli; gzip/deflate are universally available
    "Accept-Encoding": "gzip, deflate",
    "Referer": "https://www.38.co.kr/",
    "Connection": "keep-alive",
}


# ---------------------------------------------------------------------------
# Legacy TLS adapter
# 38.co.kr uses an older TLS stack; modern Python rejects the handshake by
# default.  We lower the security level and minimum TLS version to match.
# ---------------------------------------------------------------------------

class _LegacyTLSAdapter(HTTPAdapter):
    """Allow legacy TLS cipher suites required by older Korean financial sites."""

    def _build_ssl_ctx(self) -> ssl.SSLContext:
        ctx = create_urllib3_context()
        try:
            ctx.set_ciphers("DEFAULT@SECLEVEL=1")
        except ssl.SSLError:
            pass
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            ctx.minimum_version = ssl.TLSVersion.TLSv1
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx

    def init_poolmanager(self, *args, **kwargs):
        kwargs["ssl_context"] = self._build_ssl_ctx()
        super().init_poolmanager(*args, **kwargs)

    def proxy_manager_for(self, proxy, **proxy_kwargs):
        proxy_kwargs["ssl_context"] = self._build_ssl_ctx()
        return super().proxy_manager_for(proxy, **proxy_kwargs)


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------

def make_session() -> requests.Session:
    """Return a requests.Session configured for 38.co.kr."""
    s = requests.Session()
    s.headers.update(_HEADERS)
    adapter = _LegacyTLSAdapter()
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    return s


def _fetch(session: requests.Session, url: str) -> str:
    """GET *url* and return the page HTML decoded as EUC-KR."""
    resp = session.get(url, timeout=20, verify=False)
    resp.raise_for_status()
    resp.encoding = "euc-kr"
    return resp.text


# ---------------------------------------------------------------------------
# HTML helpers
# ---------------------------------------------------------------------------

def _decode_href(href: str) -> str:
    """Decode HTML entities commonly found in href attributes."""
    return (
        href.replace("&amp;", "&")
            .replace("&lt;", "<")
            .replace("&gt;", ">")
            .replace("&quot;", '"')
    )


def _strip_tags(html: str) -> str:
    """Remove HTML tags and decode common entities."""
    text = re.sub(r"<[^>]+>", " ", html)
    text = text.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    return re.sub(r"\s+", " ", text).strip()


def _cell_text(td_inner: str) -> str:
    """Return plain text from a <td>...</td> inner HTML fragment."""
    return _strip_tags(td_inner).strip()


def _first_href(td_inner: str) -> Optional[str]:
    """Return the first href found inside a <td> fragment (entities decoded)."""
    m = re.search(r'href=["\']([^"\']+)["\']', td_inner, re.I)
    return _decode_href(m.group(1)) if m else None


def _no_from_href(href: Optional[str]) -> Optional[str]:
    """Extract the 'no=' parameter value from a URL (handles &amp; too)."""
    if not href:
        return None
    decoded = _decode_href(href)
    m = re.search(r"[?&]no=(\d+)", decoded)
    return m.group(1) if m else None


def _parse_data_rows(html: str, expected_cols: int) -> List[List[str]]:
    """
    Extract all <tr> blocks whose <td> count exactly matches *expected_cols*.
    Returns a list of rows, each row being a list of stripped cell texts.
    Skips rows whose first cell contains no Korean text (header/nav rows).
    """
    rows: List[List[str]] = []
    for tr_inner in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S | re.I):
        tds = re.findall(r"<td[^>]*>(.*?)</td>", tr_inner, re.S | re.I)
        if len(tds) != expected_cols:
            continue
        texts = [_cell_text(td) for td in tds]
        # First cell must contain Korean characters (company name)
        if not re.search(r"[가-힣]", texts[0]):
            continue
        rows.append(texts)
    return rows


def _parse_data_rows_with_hrefs(html: str, expected_cols: int) -> List[Tuple[List[str], Optional[str]]]:
    """
    Like _parse_data_rows but also returns the href from the first <td>'s first
    <a> tag so we can extract the company ID.
    """
    rows: List[Tuple[List[str], Optional[str]]] = []
    for tr_inner in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S | re.I):
        tds = re.findall(r"<td[^>]*>(.*?)</td>", tr_inner, re.S | re.I)
        if len(tds) != expected_cols:
            continue
        texts = [_cell_text(td) for td in tds]
        if not re.search(r"[가-힣]", texts[0]):
            continue
        href = _first_href(tds[0])
        rows.append((texts, href))
    return rows


def _max_page(html: str) -> Optional[int]:
    """Find the highest page= value in the HTML (for pagination).

    38.co.kr encodes pagination links as HTML entities (&amp;page=N), so
    we match both the decoded and encoded forms.
    """
    nums = [int(m) for m in re.findall(r"(?:[?&]|&amp;)page=(\d+)", html)]
    return max(nums) if nums else None


# ---------------------------------------------------------------------------
# 1. Demand-forecast results  /html/fund/index.htm?o=r1
# ---------------------------------------------------------------------------

def get_demand_forecast_results(
    session: requests.Session,
    page: int = 1,
) -> Dict:
    """
    Fetch one page of demand-forecast (수요예측) results.

    Parameters
    ----------
    session : requests.Session
        Session created by make_session().
    page : int
        Page number (1-based).

    Returns
    -------
    dict with keys:
      page         – requested page number
      max_page     – highest page number found in pagination links
      results      – list of dicts (one per company):
        company                      – company name (Korean)
        company_id                   – numeric ID from the detail link
        forecast_date                – date of demand forecast (YYYY.MM.DD)
        offer_price_band             – indicative price range (e.g. "13,000~16,500")
        final_offer_price            – confirmed public offering price
        offering_amount_mil_krw      – offering size in millions of KRW
        institutional_competition_ratio – competition ratio (e.g. "933.57:1")
        lockup_commitment_pct        – lock-up commitment percentage
        underwriters                 – underwriter name(s)
    """
    url = f"{BASE_URL}/html/fund/index.htm?o=r1&page={page}"
    html = _fetch(session, url)

    # Data rows have exactly 8 <td> elements in this view
    raw_rows = _parse_data_rows_with_hrefs(html, expected_cols=8)

    results: List[Dict] = []
    for texts, href in raw_rows:
        # Validate: col 1 should look like a date
        if not re.match(r"\d{4}\.\d{2}\.\d{2}", texts[1]):
            continue
        results.append(
            {
                "company": texts[0],
                "company_id": _no_from_href(href),
                "forecast_date": texts[1],
                "offer_price_band": texts[2],
                "final_offer_price": texts[3],
                "offering_amount_mil_krw": texts[4],
                "institutional_competition_ratio": texts[5],
                "lockup_commitment_pct": texts[6],
                "underwriters": texts[7],
            }
        )

    return {"page": page, "max_page": _max_page(html), "results": results}


def get_demand_forecast_results_all(
    session: requests.Session,
    max_pages: int = 5,
) -> List[Dict]:
    """Fetch up to *max_pages* pages and return all result rows."""
    all_rows: List[Dict] = []
    for p in range(1, max_pages + 1):
        data = get_demand_forecast_results(session, page=p)
        all_rows.extend(data["results"])
        if data["max_page"] is not None and p >= data["max_page"]:
            break
    return all_rows


# ---------------------------------------------------------------------------
# 2. IPO subscription schedule  /html/fund/index.htm?o=k
# ---------------------------------------------------------------------------

def get_subscription_schedule(
    session: requests.Session,
    page: int = 1,
) -> Dict:
    """
    Fetch one page of the IPO subscription schedule (청약 일정).

    Parameters
    ----------
    session : requests.Session
    page    : int  (1-based)

    Returns
    -------
    dict with keys:
      page         – requested page number
      max_page     – highest page number in pagination links
      results      – list of dicts (one per company):
        company                        – company name
        company_id                     – numeric ID from the detail link
        subscription_period            – e.g. "2026.12.01~12.02"
        final_offer_price              – confirmed price ("-" if not yet set)
        offer_price_band               – indicative price range
        subscription_competition_ratio – competition ratio after subscription
        underwriters                   – underwriter name(s)
    """
    url = f"{BASE_URL}/html/fund/index.htm?o=k&page={page}"
    html = _fetch(session, url)

    # Data rows have exactly 7 <td> elements in this view
    raw_rows = _parse_data_rows_with_hrefs(html, expected_cols=7)

    results: List[Dict] = []
    for texts, href in raw_rows:
        # Validate: col 1 should contain a date range like "2026.12.01~12.02"
        if not re.search(r"\d{4}\.\d{2}\.\d{2}", texts[1]):
            continue
        results.append(
            {
                "company": texts[0],
                "company_id": _no_from_href(href),
                "subscription_period": texts[1],
                "final_offer_price": texts[2],
                "offer_price_band": texts[3],
                "subscription_competition_ratio": texts[4],
                "underwriters": texts[5],
            }
        )

    return {"page": page, "max_page": _max_page(html), "results": results}


def get_subscription_schedule_all(
    session: requests.Session,
    max_pages: int = 5,
) -> List[Dict]:
    """Fetch up to *max_pages* pages and return all rows."""
    all_rows: List[Dict] = []
    for p in range(1, max_pages + 1):
        data = get_subscription_schedule(session, page=p)
        all_rows.extend(data["results"])
        if data["max_page"] is not None and p >= data["max_page"]:
            break
    return all_rows


# ---------------------------------------------------------------------------
# 3. IPO news with 청약경쟁률
# ---------------------------------------------------------------------------

def _extract_news_links(html: str) -> List[Tuple[str, str]]:
    """
    Return (title, decoded_href) pairs for all article <a> tags in a news list page.
    """
    links: List[Tuple[str, str]] = []
    for m in re.finditer(r'<a\s[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', html, re.S | re.I):
        raw_href = m.group(1)
        href = _decode_href(raw_href)
        title = _strip_tags(m.group(2))
        if title and ("o=v" in href or "no=" in href):
            links.append((title, href))
    return links


def _parse_article(html: str) -> Dict:
    """
    Parse competition-ratio data from a 청약경쟁률 article.

    38.co.kr articles use Korean "대1" (대 = "to") as the ratio separator:
        청약경쟁률 145.33대1, 비례경쟁률이 290대1
    We normalise to the ":1" convention in the returned dict.

    Also extracts broker from "주간사 : <name>" pattern.
    """
    # Flatten HTML to plain text
    text = re.sub(r"<[^>]+>", " ", html)
    text = text.replace("&nbsp;", " ").replace("&amp;", "&")
    text = re.sub(r"\s+", " ", text)

    def _find_ratio(keyword: str) -> Optional[str]:
        """Find '<keyword> <number>대1' and return '<number>:1'."""
        # Pattern: keyword, then optionally some words, then digits + 대1
        m = re.search(
            rf"{re.escape(keyword)}[^0-9]{{0,30}}?([\d,]+(?:\.\d+)?)\s*대\s*1",
            text,
        )
        if m:
            return m.group(1).replace(",", "") + ":1"
        # Fallback: colon separator used in some articles
        m = re.search(
            rf"{re.escape(keyword)}[^0-9]{{0,30}}?([\d,]+(?:\.\d+)?)\s*:\s*1",
            text,
        )
        if m:
            return m.group(1).replace(",", "") + ":1"
        return None

    overall = _find_ratio("청약경쟁률")
    proportional = _find_ratio("비례경쟁률")
    equal = _find_ratio("균등경쟁률")

    # Broker: "주간사 : <name>" — capture broker name up to boilerplate boundary
    # Articles always end with "가장 빠른 비상장 정보 사이트 38커뮤니케이션"
    broker: Optional[str] = None
    m = re.search(r"주간사\s*[:\-]?\s*([가-힣A-Za-z0-9&()\s·]{2,60}?)(?:\s+가장|\s+뉴스팀|\s{2,}|,|\(|\)|\n|$)", text)
    if m:
        raw_broker = m.group(1).strip()
        # Keep only up to and including the last securities-suffix word
        # (strip trailing noise like "가장 빠른 비상장 정보 사이트 38커뮤니케이션")
        trimmed = re.sub(r"\s+(가장|빠른|비상장|사이트|38커뮤|뉴스팀).*$", "", raw_broker).strip()
        broker = trimmed if trimmed else raw_broker

    return {
        "overall_competition_ratio": overall,
        "proportional_competition_ratio": proportional,
        "equal_competition_ratio": equal,
        "broker": broker,
    }


def get_ipo_news_competition_ratio(
    session: requests.Session,
    max_pages: int = 5,
) -> List[Dict]:
    """
    Scan IPO news pages for articles whose title contains '청약경쟁률'.
    Fetches each matching article and parses ratios and broker.

    Parameters
    ----------
    session   : requests.Session
    max_pages : int  — number of news-list pages to scan (default 5)

    Returns
    -------
    List of dicts:
      title                          – article headline
      url                            – article URL
      article_id                     – numeric article ID
      overall_competition_ratio      – e.g. "145.33:1" or None
      proportional_competition_ratio – 비례경쟁률 value or None
      equal_competition_ratio        – 균등경쟁률 value or None
      broker                         – underwriter name or None
    """
    keyword = "청약경쟁률"
    found: List[Dict] = []
    seen_ids: set = set()

    for page_num in range(1, max_pages + 1):
        url = f"{BASE_URL}/html/news/index.htm?m=IPO&nkey=&page={page_num}"
        try:
            html = _fetch(session, url)
        except requests.HTTPError:
            break

        links = _extract_news_links(html)
        page_had_articles = False

        for title, href in links:
            # Only process articles with the keyword in the title
            if keyword not in title:
                continue

            article_id = _no_from_href(href)
            if article_id in seen_ids:
                continue
            seen_ids.add(article_id)
            page_had_articles = True

            full_url = _decode_href(href if href.startswith("http") else urljoin(BASE_URL, href))

            try:
                article_html = _fetch(session, full_url)
                ratios = _parse_article(article_html)
            except Exception as exc:
                ratios = {
                    "overall_competition_ratio": None,
                    "proportional_competition_ratio": None,
                    "equal_competition_ratio": None,
                    "broker": None,
                    "fetch_error": str(exc),
                }

            found.append(
                {
                    "title": title,
                    "url": full_url,
                    "article_id": article_id,
                    **ratios,
                }
            )

        # Stop early if the page had no navigable articles at all
        if not any("o=v" in href or "no=" in href for _, href in links):
            break

    return found


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    """Fetch all three datasets and print as JSON."""
    session = make_session()
    output: Dict = {}

    print("Fetching demand-forecast results (page 1)…", file=sys.stderr)
    output["demand_forecast_results"] = get_demand_forecast_results(session, page=1)

    print("Fetching IPO subscription schedule (page 1)…", file=sys.stderr)
    output["subscription_schedule"] = get_subscription_schedule(session, page=1)

    print("Scanning IPO news for 청약경쟁률 (up to 5 pages)…", file=sys.stderr)
    output["ipo_news_competition_ratio"] = get_ipo_news_competition_ratio(
        session, max_pages=5
    )

    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
