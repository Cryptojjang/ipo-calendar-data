# 공모주 일정 데이터

공모주 캘린더 앱이 읽는 공모주 일정 파일(`data/ipos.json`)을 매일 자동으로 갱신하는 저장소예요.

- 일정 수집: `scripts/update-ipos.mjs` (KIND 한국거래소 공모기업현황 + DART 증권신고서(선택)), 매일 오전 7시(한국시간)
- 경쟁률 수집: `scripts/update-competition.py` + `scripts/ipo38.py` (38커뮤니케이션 수요예측 결과·청약경쟁률 기사). 매일 7시와 평일 9~16시 매시, 17:40·18:40(한국시간)
  - 넣는 값: `instRatio`(기관 경쟁률), `lockupPct`(의무보유 확약 %), `subRatio`(청약 통합 경쟁률), `propRatio`(비례 경쟁률), `ratioKind`(live=집계 중, final=마감), `ratioAt`, `ratioSource`
- 실행: GitHub Actions `공모주 일정 자동 갱신`
- 데이터 주소: `https://raw.githubusercontent.com/Cryptojjang/ipo-calendar-data/main/data/ipos.json`
- 수동 보정: 자동으로 안 나오는 값(최소 청약 주수 등)은 `data/overrides.json`에 적으면 다음 수집 때 반영돼요.
- DART 키(선택): Settings → Secrets and variables → Actions → `DART_API_KEY`

공시 정보를 정리한 데이터이며, 특정 종목의 청약·매수를 권유하지 않아요.