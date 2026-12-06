# -*- coding: utf-8 -*-
"""대신증권 공개 화면(공모주 청약 일정·경쟁률)에서 지금 청약 중인 대신증권 주관 공모주의 실시간 경쟁률을 읽는다.
수집 코드(scripts/daishin_client.py)는 reverse-api-engineer로 만든 것. update-competition.py 가 get_live_ratios()를 부른다.
"""
from __future__ import annotations

import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import daishin_client as dc  # noqa: E402

KST = timezone(timedelta(hours=9))


def _ts(text: str | None) -> str | None:
    m = re.search(r"(\d{4})/(\d{2})/(\d{2}).*?(\d{2}):(\d{2})", text or "")
    return f"{m[1]}-{m[2]}-{m[3]} {m[4]}:{m[5]}" if m else None


def get_live_ratios() -> list[dict]:
    today = datetime.now(KST).strftime("%Y/%m/%d")
    out = []
    for r in dc.get_current_month_ipos(include_details=False):
        if "공모주" not in (r.get("type") or ""):
            continue
        s, e = r.get("subscription_start") or "", r.get("subscription_end") or ""
        if not (s <= today <= e):
            continue
        tot = r.get("total_competition_ratio")
        if not tot:
            continue
        out.append(
            {
                "company": r.get("name"),
                "overall": tot,
                "proportional": r.get("proportional_competition_ratio") or None,
                "at": _ts(r.get("query_timestamp")),
                "broker": "대신증권",
            }
        )
    return out


if __name__ == "__main__":
    import json

    print(json.dumps(get_live_ratios(), ensure_ascii=False, indent=1))