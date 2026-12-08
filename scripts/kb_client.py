#!/usr/bin/env python3
"""
KB Securities (KB증권) IPO subscription schedule & competition ratio API client.
(reverse-api-engineer 2026-12-08 생성, 오늘 날짜는 KST 기준으로 패치)

Endpoints discovered:
  1. POST /go.able?linkcd=CJTRAJAX2        → schedule list (JSON)
  2. POST /go.able?linkcd=s02070200F100    → competition ratio (JSON)

No authentication required.  Plain application/x-www-form-urlencoded POST.
Encoding: UTF-8 for schedule calls, EUC-KR works for ratio calls but UTF-8 also works.
"""

from __future__ import annotations

import datetime
import gzip
import json
import sys
import urllib.parse
import urllib.request
from typing import Optional

_KST = datetime.timezone(datetime.timedelta(hours=9))


def _today() -> datetime.date:
    """한국 시간 기준 오늘 (GitHub Actions는 UTC로 돈다)."""
    return datetime.datetime.now(_KST).date()

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

BASE_URL = "https://www.kbsec.com"

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
    "Accept-Encoding": "gzip",
    "Referer": f"{BASE_URL}/go.able?linkcd=s020701010000",
    "Origin": BASE_URL,
}


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------

def _post(path: str, fields: dict, charset: str = "utf-8") -> str:
    """POST a URL-encoded form and return the response body as str."""
    post_data = urllib.parse.urlencode(fields).encode(charset)
    headers = dict(_HEADERS)
    headers["Content-Type"] = f"application/x-www-form-urlencoded; charset={charset}"
    headers["X-Requested-With"] = "XMLHttpRequest"

    url = BASE_URL + path
    req = urllib.request.Request(url, data=post_data, headers=headers)
    resp = urllib.request.urlopen(req, timeout=30)
    raw = resp.read()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    ct = resp.headers.get("Content-Type", "")
    resp_charset = "utf-8"
    if "charset=" in ct:
        resp_charset = ct.split("charset=")[-1].strip().split(";")[0]
    return raw.decode(resp_charset, "replace")


# ---------------------------------------------------------------------------
# get_schedule
# ---------------------------------------------------------------------------

def get_schedule(
    year: Optional[int] = None,
    month: Optional[int] = None,
) -> list[dict]:
    """
    Return IPO subscription schedule items.

    Parameters
    ----------
    year, month : int | None
        If both are None → today-onward (당일이후).
        If both provided → past schedule for that YYYYMM (과거일정).

    Returns
    -------
    List of dicts, each containing:
        name          str   company name
        code          str   item code (종목코드)
        type_code     str   gongmo type code (e.g. '01'=유가증권IPO, '02'=코스닥IPO,
                            '03'=리츠/실권주, '07'=채권, '08'=일반공모, '11'=ELS/DLS)
        type_name     str   human-readable type
        subs_start    str   subscription start date YYYYMMDD
        subs_end      str   subscription end date   YYYYMMDD
        price         int   issue price (원), 0 if not yet set
        gnr_clsf_cd   str   subscription method code (00=비례구, 01=일괄, 02/03=균등비례)
    """
    today_str = _today().strftime("%Y%m%d")
    today_int = int(today_str)

    if year is None and month is None:
        # Today-onward: TR SUQM3306_9313
        # Input array: index[1]="1" (inqClsf flag), index[4]="1" (조회구분)
        # Sparse JS array joined by comma → ",1,,,1"
        form: dict = {
            "sSimPageName": "/go.able?linkcd=s020701010000",
            "sSimScrName": "[청약일정당일이후조회]",
            "sSimTrInput": ",1,,,1",
            "sSimTrcd": "SUQM3306_9313",
            "sSimNextGubun": "false",
            "sSimOp": "1",
            "isLoadImgManual": "",
        }
        past_mode = False
    else:
        if year is None or month is None:
            raise ValueError("Provide both year and month, or neither.")
        # Past schedule: TR SUQN3306
        # Input array: index[0]=YYYYMM (6 chars), index[1]=nextKey (22 spaces)
        form = {
            "sSimPageName": "/go.able?linkcd=s020701010000",
            "sSimScrName": "[청약일정과거조회]",
            "sSimTrInput": f"{year:04d}{month:02d}," + " " * 22,
            "sSimTrcd": "SUQN3306",
            "sSimNextGubun": "false",
            "sSimOp": "1",
            "isLoadImgManual": "",
        }
        past_mode = True

    all_rows: list = []
    next_key = ""

    while True:
        if next_key:
            form["sSimTrInput"] = (
                f"{year:04d}{month:02d},{next_key}"
                if past_mode
                else f",{next_key},,,1"
            )
            form["sSimNextGubun"] = "true"

        body = _post("/go.able?linkcd=CJTRAJAX2", form)
        # Strip leading whitespace/blanks before the JSON
        body = body.lstrip()
        data = json.loads(body)

        if data["h"][7] != "A":
            raise RuntimeError(f"Server error: {data['d'][2]}")

        grid = data.get("grid", [])
        all_rows.extend(grid)

        # Pagination: d[4] holds next key (22 chars); empty when done
        next_key = (data["d"][4] or "").strip()
        if not next_key:
            break

    # Apply JS-side filters
    items: list[dict] = []
    for row in all_rows:
        type_code = row[15].strip()
        subs_end_raw = row[2].strip()
        subs_start_raw = row[1].strip()
        subs_end_int = int(subs_end_raw) if subs_end_raw.isdigit() else 0
        subs_start_int = int(subs_start_raw) if subs_start_raw.isdigit() else 0

        if past_mode:
            # Include only items where subscription period ended before today
            if subs_end_int == 0 or subs_end_int >= today_int:
                continue
        else:
            # Today-onward: include types 01/02/03/07/08 always;
            # type 06 (공개매수) only after subs_start
            if type_code in ("01", "02", "03", "07", "08"):
                pass
            elif type_code == "06":
                if subs_start_int > today_int:
                    continue
            else:
                continue

        price_raw = row[6].strip().lstrip("0")
        price = int(price_raw) if price_raw else 0

        items.append(
            {
                "name": row[5].strip(),
                "code": row[3].strip(),
                "type_code": type_code,
                "type_name": row[4].strip(),
                "subs_start": subs_start_raw,
                "subs_end": subs_end_raw,
                "price": price,
                "gnr_clsf_cd": row[28].strip(),
            }
        )

    return items


# ---------------------------------------------------------------------------
# get_ratio
# ---------------------------------------------------------------------------

def get_ratio(item: dict) -> dict:
    """
    Fetch competition ratio for an IPO item.

    Parameters
    ----------
    item : dict
        One element from get_schedule() output (needs keys:
        code, type_code, gnr_clsf_cd, name, subs_end).

    Returns
    -------
    dict with:
        company         str   company name
        overall         float 일반청약자 청약경쟁률 (or 계 for bonds)
        integrated      float 통합경쟁률 (0.0 if not published yet)
        proportional    float 비례배정경쟁률 (key present only if > 0)
        subscribed_shares int 일반청약자 청약주식수
        offered_shares  int   일반청약자 공모주식수
        timestamp       str   "YYYY/MM/DD HH:MM:SS" (the query reference time)
        raw             dict  full raw JSON response
    """
    today = _today()
    subs_end = item.get("subs_end", "")
    if subs_end and len(subs_end) == 8 and subs_end.isdigit():
        end_date = datetime.date(int(subs_end[:4]), int(subs_end[4:6]), int(subs_end[6:8]))
        thdy_past = "2" if end_date < today else "1"
    else:
        thdy_past = "2"

    form = {
        "paca_send": "",
        "isTabMove": "0",
        "gnrClsfCd": item.get("gnr_clsf_cd", "00"),
        "txt_ItmCd": item["code"],
        "sel_Code": item["type_code"],
        "thdyPastClsf": thdy_past,
        "sbsIsNm": item["name"],
    }

    body = _post("/go.able?linkcd=s02070200F100", form)
    body = body.lstrip()
    data = json.loads(body)

    if data.get("succ") != "0000":
        raise RuntimeError(f"Ratio query failed: {data.get('msg')}")

    def _num(s: str) -> float:
        s = (s or "").strip()
        return float(s) if s else 0.0

    def _int(s: str) -> int:
        s = (s or "").strip().lstrip("0")
        return int(s) if s else 0

    sel_code = item["type_code"]

    # Determine which group corresponds to 일반청약자
    if sel_code in ("01", "02"):
        # IPO: group 3 = 일반청약자
        overall = _num(data.get("sbsCmptvR3"))
        subscribed = _int(data.get("sbsStkC3", ""))
        offered = _int(data.get("grpPoStckC3", ""))
        integrated = _num(data.get("utySbCmptvR3"))
    elif sel_code in ("03", "06", "08"):
        # 실권주/공개매수/일반공모: group 2 = 일반청약자
        overall = _num(data.get("sbsCmptvR2"))
        subscribed = _int(data.get("sbsStkC2", ""))
        offered = _int(data.get("grpPoStckC2", ""))
        integrated = _num(data.get("utySbCmptvR2"))
    elif sel_code == "07":
        # 채권공모: use totalAcmlRt / utySbCmptvR4
        overall = _num(data.get("totalAcmlRt"))
        subscribed = _int(data.get("totalStck2", ""))
        offered = _int(data.get("poStckC", ""))
        integrated = _num(data.get("utySbCmptvR4"))
    else:
        # ELS/DLS (11) and others
        overall = _num(data.get("sbsCmptvR3"))
        subscribed = _int(data.get("sbsStkC3", ""))
        offered = _int(data.get("grpPoStckC3", ""))
        integrated = _num(data.get("utySbCmptvR4"))

    # Timestamp: "YYYY/MM/DD HH:MM:SS"
    inqdt = (data.get("inqdt") or "").strip()
    now_tm = (data.get("nowTm") or "").strip()
    timestamp = ""
    if len(inqdt) == 8:
        timestamp = f"{inqdt[:4]}/{inqdt[4:6]}/{inqdt[6:8]}"
    if len(now_tm) == 6:
        timestamp += f" {now_tm[:2]}:{now_tm[2:4]}:{now_tm[4:6]}"
    timestamp = timestamp.strip()

    result: dict = {
        "company": (data.get("sbsIsNm") or item["name"]).strip(),
        "overall": overall,
        "integrated": integrated,
        "subscribed_shares": subscribed,
        "offered_shares": offered,
        "timestamp": timestamp,
        "raw": data,
    }

    # Proportional ratio (비례배정경쟁률) — present for type 01/02 gnrClsfCd=01
    prop = _num(data.get("prprtnAlctSbsCmptvRP3"))
    if prop > 0.0:
        result["proportional"] = prop

    return result


# ---------------------------------------------------------------------------
# get_live_ratios
# ---------------------------------------------------------------------------

def get_live_ratios() -> list[dict]:
    """
    Return competition ratios for all actively-subscribing IPO items today.

    Fetches today-onward schedule, filters for type 01/02 (유가증권 & 코스닥 IPO)
    whose subscription window includes today, then fetches each ratio.

    Returns
    -------
    list[dict]  Each dict is {item: {...}, ratio: {...}} for active IPOs.
                Returns an empty list when no subscriptions are open today.
    """
    today = _today()
    today_str = today.strftime("%Y%m%d")

    schedule = get_schedule()
    results: list[dict] = []

    for item in schedule:
        # Only IPO types (유가증권 & 코스닥)
        if item["type_code"] not in ("01", "02"):
            continue
        # Must be within subscription window
        if item["subs_start"] <= today_str <= item["subs_end"]:
            try:
                ratio = get_ratio(item)
                results.append({"item": item, "ratio": ratio})
            except Exception as exc:
                results.append({"item": item, "ratio": None, "error": str(exc)})

    return results


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main() -> None:
    """
    Print a JSON report with:
    1. Today-onward schedule
    2. 2026/11 past schedule (validation — includes 삼성바이오로직스)
    3. 2026/11 ratio examples (삼성바이오로직스 and 삼성FN리츠)
    4. 2026/10 ratio example (엠에스바이오, type 02 IPO)
    """
    report: dict = {}

    # 1. Today-onward schedule
    print("Fetching today-onward schedule...", file=sys.stderr)
    today_sched = get_schedule()
    report["today_onward"] = today_sched

    # 2. 2026/11 past schedule
    print("Fetching 2026/11 schedule...", file=sys.stderr)
    nov2026 = get_schedule(2026, 11)
    report["past_2026_11"] = nov2026

    # 3. Validation ratios for 2026/11 items
    print("Fetching 2026/11 ratios...", file=sys.stderr)
    nov_ratios: list[dict] = []
    for item in nov2026:
        if item["type_code"] in ("06",):
            continue  # 공개매수 not supported
        try:
            r = get_ratio(item)
            # Strip raw from JSON output for brevity
            r_out = {k: v for k, v in r.items() if k != "raw"}
            nov_ratios.append({"item": item, "ratio": r_out})
        except Exception as exc:
            nov_ratios.append({"item": item, "ratio": None, "error": str(exc)})
    report["ratios_2026_11"] = nov_ratios

    # 4. 2026/10 IPO ratio (엠에스바이오, type 02)
    print("Fetching 2026/10 IPO ratio (엠에스바이오)...", file=sys.stderr)
    oct_ipo = {
        "name": "엠에스바이오",
        "code": "0013Y",
        "type_code": "02",
        "gnr_clsf_cd": "01",
        "subs_end": "20261013",
    }
    try:
        oct_ratio = get_ratio(oct_ipo)
        oct_ratio_out = {k: v for k, v in oct_ratio.items() if k != "raw"}
        report["ratio_2026_10_msbio"] = {"item": oct_ipo, "ratio": oct_ratio_out}
    except Exception as exc:
        report["ratio_2026_10_msbio"] = {"error": str(exc)}

    # 5. Live ratios (today)
    print("Fetching live ratios...", file=sys.stderr)
    live = get_live_ratios()
    live_out = []
    for entry in live:
        e = dict(entry)
        if e.get("ratio"):
            e["ratio"] = {k: v for k, v in e["ratio"].items() if k != "raw"}
        live_out.append(e)
    report["live_ratios_today"] = live_out

    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
