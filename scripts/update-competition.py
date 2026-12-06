# -*- coding: utf-8 -*-
"""공모주 경쟁률을 data/ipos.json 에 합친다 (ipo-calendar-data 저장소, GitHub Actions에서 실행).

- 기관 경쟁률·의무보유 확약: 38커뮤니케이션 수요예측 결과
- 청약 경쟁률(통합·비례): 38커뮤니케이션 IPO 뉴스 "청약경쟁률" 기사 (첫날=집계 중, 마감날=최종)
- 증권사 실시간 화면(scripts/brokers/*.py)이 있으면 청약 중인 종목은 그 값을 우선 쓴다.

수집 코드는 reverse-api-engineer로 만든 scripts/ipo38.py 를 쓴다. 실행 1회에 38 페이지 6~10개만 조회한다.
사용: python scripts/update-competition.py [data/ipos.json ...]
"""
from __future__ import annotations

import contextlib
import importlib
import io
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import ipo38  # noqa: E402

KST = timezone(timedelta(hours=9))
FIELDS = ("instRatio", "lockupPct", "subRatio", "propRatio", "ratioAt", "ratioKind", "ratioSource")


def norm(name: str | None) -> str:
    s = name or ""
    s = re.sub(r"\(.*?\)|（.*?）|㈜|주식회사", "", s)
    s = re.sub(r"[\s·.\-_]", "", s)
    return s.lower()


def ratio(v) -> float | None:
    if v is None:
        return None
    m = re.search(r"(\d[\d,]*\.?\d*)", str(v))
    if not m:
        return None
    x = float(m.group(1).replace(",", ""))
    return x if x > 0 else None


def pct(v) -> float | None:
    if v is None or "%" not in str(v):
        return None
    m = re.search(r"(\d+\.?\d*)", str(v))
    return float(m.group(1)) if m else None


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


def collect() -> dict[str, dict]:
    s = ipo38.make_session()
    out: dict[str, dict] = {}

    # 1) 수요예측 결과 (최근 2페이지 = 약 40종목)
    for page in (1, 2):
        try:
            res = quiet(ipo38.get_demand_forecast_results, s, page=page)
        except TypeError:
            res = quiet(ipo38.get_demand_forecast_results, s, page)
        for r in (res.get("results") if isinstance(res, dict) else res) or []:
            k = norm(r.get("company"))
            if not k:
                continue
            d = out.setdefault(k, {})
            d.setdefault("instRatio", ratio(r.get("institutional_competition_ratio")))
            d.setdefault("lockupPct", pct(r.get("lockup_commitment_pct")))

    # 2) 청약경쟁률 뉴스 (최근 3페이지). 같은 종목은 마감날 기사가 첫날 기사보다 우선
    try:
        news = quiet(ipo38.get_ipo_news_competition_ratio, s, max_pages=3)
    except TypeError:
        news = quiet(ipo38.get_ipo_news_competition_ratio, s)
    for n in news or []:
        title = n.get("title") or ""
        name = re.split(r"\s*공모청약|\s*청약", title)[0].strip()
        k = norm(name)
        if not k:
            continue
        final = "마감" in title
        d = out.setdefault(k, {})
        if d.get("ratioKind") == "final" and not final:
            continue
        sub = ratio(n.get("overall_competition_ratio"))
        if not sub:
            continue
        d.update(
            subRatio=sub,
            propRatio=ratio(n.get("proportional_competition_ratio")),
            ratioKind="final" if final else "live",
            ratioAt=None if final else datetime.now(KST).strftime("%Y-%m-%d %H:%M"),
            ratioSource="38커뮤니케이션",
        )

    # 3) 증권사 실시간 화면 (있을 때만)
    bdir = HERE / "brokers"
    if bdir.is_dir():
        sys.path.insert(0, str(bdir))
        for f in sorted(bdir.glob("*.py")):
            try:
                mod = importlib.import_module(f.stem)
                rows = quiet(mod.get_live_ratios)  # [{company, overall, proportional, at, broker}]
            except Exception as e:  # 한 증권사가 실패해도 나머지 진행
                print(f"[broker {f.stem}] 실패: {e}", file=sys.stderr)
                continue
            for r in rows or []:
                k = norm(r.get("company"))
                sub = ratio(r.get("overall"))
                if not k or not sub:
                    continue
                d = out.setdefault(k, {})
                if d.get("ratioKind") == "final":
                    continue
                d.update(
                    subRatio=sub,
                    propRatio=ratio(r.get("proportional")),
                    ratioKind="live",
                    ratioAt=r.get("at") or datetime.now(KST).strftime("%Y-%m-%d %H:%M"),
                    ratioSource=r.get("broker"),
                )
    return out


def merge(path: Path, comp: dict[str, dict]) -> int:
    data = json.loads(path.read_text(encoding="utf-8"))
    changed = 0
    for item in data.get("items", []):
        c = comp.get(norm(item.get("name")))
        if not c:
            continue
        for f in FIELDS:
            v = c.get(f)
            if v is None:
                continue
            if item.get(f) != v:
                item[f] = v
                changed += 1
    if changed:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return changed


def main() -> None:
    targets = [Path(p) for p in sys.argv[1:]] or [HERE.parent / "data" / "ipos.json"]
    comp = collect()
    print(f"경쟁률 수집: {len(comp)}종목", file=sys.stderr)
    for t in targets:
        if t.exists():
            n = merge(t, comp)
            print(f"{t}: {n}개 값 갱신", file=sys.stderr)


if __name__ == "__main__":
    main()
