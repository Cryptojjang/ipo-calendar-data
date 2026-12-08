# -*- coding: utf-8 -*-
"""KB증권 공개 화면(청약 > 일정 및 경쟁률조회)에서 지금 청약 중인 KB증권 취급 공모주의 실시간 경쟁률을 읽는다.
수집 코드(scripts/kb_client.py)는 reverse-api-engineer로 만든 것 (2026-12-08). update-competition.py 가 get_live_ratios()를 부른다.
- overall: KB증권 일반청약자 청약경쟁률(당사 고객 기준, 실시간)
- proportional: 비례배정 경쟁률(화면에 있을 때만)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import kb_client as kc  # noqa: E402


def _ts(text: str | None) -> str | None:
    m = re.search(r"(\d{4})/(\d{2})/(\d{2})\s+(\d{2}):(\d{2})", text or "")
    return f"{m[1]}-{m[2]}-{m[3]} {m[4]}:{m[5]}" if m else None


def get_live_ratios() -> list[dict]:
    out = []
    for e in kc.get_live_ratios():
        r = e.get("ratio") or {}
        tot = r.get("overall")
        if not tot:
            continue
        out.append(
            {
                "company": r.get("company") or (e.get("item") or {}).get("name"),
                "overall": tot,
                "proportional": r.get("proportional") or None,
                "at": _ts(r.get("timestamp")),
                "broker": "KB증권",
            }
        )
    return out


if __name__ == "__main__":
    import json

    print(json.dumps(get_live_ratios(), ensure_ascii=False, indent=1))
