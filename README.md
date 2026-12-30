# Quant_Lab.3.0

나스닥100 구성 종목의 최근 5년 일봉과 시장·금리 지표를 수집하고 정제해 SQLite에 저장한다. 이 단계의 범위는 데이터 수집과 품질 검증까지다.

## 2026-12-29 기준 수집 결과

| 항목 | 결과 |
|---|---|
| 미국 거래일 | 2021-12-30 ~ 2026-12-29, 1,254일 |
| 구성 종목 | 101개 티커. 알파벳의 두 종류 주식을 각각 포함 |
| 원본 → 정제 일봉 | 119,471행 → 118,879행 |
| 제외 내역 | FER의 나스닥 거래 시작일인 2024-05-09 이전 592행 |
| 전체 기간이 있는 티커 | 90개. 나머지 11개는 유효한 이력만 보존 |
| 중복 키 / 첫 관측 이후 누락 거래일 | 0건 / 0일 |
| 지수 교차 검증 | 나스닥100 2건, VIX 5건이 허용 차이 0.015포인트를 초과 |
| 금리 원자료 | 2년물과 10년물 각각 10일 미관측. 휴일 9일과 마지막 거래일 1일 |
| 검증 | 단위 테스트 6개와 SQLite 검사 9개 통과 |

[실행 요약](reports/2026-12-29/summary.json) · [티커별 기간과 행 수](reports/2026-12-29/coverage.csv)

**해석 시 주의** 2026-12-29의 구성 목록을 과거에 적용했다. 과거 시점별 편입·퇴출을 재현하지 않아 생존자 편향이 있다. 첫 관측일은 상장일과 다를 수 있으며 일부 기업의 이전 거래소 이력도 포함될 수 있다. 최근에 거래가 시작된 종목의 과거 가격을 추정해서 채우지 않았다.

## 실행

Python 3.12에서 확인했다. API 키는 필요 없다. 원본과 DB는 로컬의 `data/`에 보관하며 공개 저장소에는 코드와 집계 결과만 포함한다.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest -v
python collect.py data/raw
```

Windows PowerShell에서는 환경 활성화에 `.venv\Scripts\Activate.ps1`을 사용한다. 수집기가 출력한 구성 기준일과 미국 장 마감을 확인하고, 아래 날짜를 **수집 시점의 가장 최근 종료 거래일**로 설정한다.

```bash
python clean.py data/raw data/clean --as-of 2026-12-29
python verify.py data/clean
```

수집은 실행 시점 기준 최근 5년을 요청한다. `--as-of`는 정제 종료일이며 과거 원본을 복구하지 않는다. 동일 폴더로 재실행하면 받은 파일을 재사용한다. 최신 데이터를 수집할 때는 새 원본·출력 폴더를 지정한다. 여러 날에 걸쳐 서로 다른 시점의 파일이 섞이지 않도록 한다. 공개 API는 응답 형식 변경과 요청 제한이 있을 수 있다.

## 데이터 구성

| 테이블 | 키 | 내용 |
|---|---|---|
| `prices` | ticker, date | USD 시가·고가·저가·종가, 수정 종가, 거래량, 배당금, 분할 비율 |
| `market` | date | ndx, sp500, vix, dxy와 금리, 관측일, 지수 출처 |
| `coverage` | ticker | 원본·제외·유효 행 수와 시작일, 종료일, 중간 누락 수 |

- `collect.py`는 [Nasdaq](https://api.nasdaq.com/api/quote/list-type/nasdaq100)에서 목록을 받고 Yahoo Finance 차트 API에서 일봉과 기업 행사를 가져온다. Yahoo의 분할 조정 OHLC와 배당까지 반영한 `adj_close`를 구분한다. 분할을 다시 적용하지 않는다. 행사가 없는 날은 `dividend`와 `split_ratio`가 0이다.
- `clean.py`는 뉴욕 날짜와 미국 주식시장 공통 거래일(XNYS)을 기준으로 정렬한다. 완전히 같은 행은 하나만 남기며 값이 충돌하는 중복 키는 오류로 처리한다. 가격 범위가 잘못되거나 가격·거래량이 양수가 아닌 행은 제외한다. 마지막 일봉이 없으면 중단한다.
- 나스닥100과 S&P 500은 [FRED](https://fred.stlouisfed.org/)의 NASDAQ100과 SP500을 우선하고 미발표일은 Yahoo로 보완한다. VIX는 [Cboe](https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv), FRED VIXCLS, Yahoo 순이다. 달러 지수는 Yahoo DX-Y.NYB의 일봉이며 뉴욕 저녁의 다음 세션 실시간 값은 제외한다. 지수별 마감 시각이 다르므로 당일 주식 장 마감 직후 모든 값이 확정된다고 가정하지 않는다.
- FRED의 DGS2·DGS10은 연율 % 단위다. 관측일 원본은 결측을 유지한다. `*_prior`에는 해당 거래일 **이전**의 마지막 관측치만 기록하고 `*_prior_date`에 그 날짜를 저장한다. 7일을 초과하면 중단한다. 과거 공표 시각이나 개정 전 버전까지 재현하지는 않는다.
- 출력 폴더에는 `quant.sqlite`, `summary.json`, `coverage.csv`와 출처별 차이를 기록한 `differences.csv`가 생성된다. 원자료 이용과 재배포는 각 공급처의 약관을 따른다.
