# Quant_Lab.3.0

나스닥100 구성 종목의 최근 5년 일봉과 시장·금리 지표를 수집하고 정제해 SQLite에 저장한다. 학습용 입력 변수와 정답을 만들고 시계열 순서로 분리한다. 12개 변수를 표준화한 뒤 종목 전체에 공통으로 적용하는 Ridge 모델 하나를 학습한다.

## Ridge v0.1.0 평가

**테스트에서 종가 유지 기준보다 오차가 컸다.** 검증 구간에서 10개 후보의 RMSE를 비교해 α=100을 골랐다. 학습용 67,639행으로만 표준화 기준과 회귀계수를 추정했다. 검증·테스트를 합쳐 재학습하지 않았다.

| 테스트 24,727건 | MAE (%p) | RMSE (%p) | R² | 방향 일치율 |
|---|---:|---:|---:|---:|
| Ridge | 2.2554 | 3.5637 | −0.00157 | 50.76% |
| 종가 유지 | 2.2409 | 3.5625 | −0.00093 | — |
| 학습 구간 평균 수익률 | 2.2412 | 3.5609 | −0.00003 | 50.73% |

방향 일치율은 실제 보합인 41건을 제외했다. 검증에서 선택한 α를 고정한 뒤 학습 기간 내부에서 4회 확장 창 검증을 수행했다. 이 중 1회만 종가 유지 기준보다 RMSE가 작았다. 현재 모델이 일관되게 오차를 줄인다는 근거는 부족하다.

[평가 보고서 HTML](reports/v0.1.0/evaluation_report.html) · [성능 지표](reports/v0.1.0/metrics.json) · [모델 계수와 표준화 기준](reports/v0.1.0/parameters.json) · [검증 결과](reports/v0.1.0/validation_grid.json) · [시기별 평가](reports/v0.1.0/walk_forward.json)

### 재실행

아래 데이터 준비 절차를 마친 뒤 프로젝트 루트에서 실행한다. Python 3.12 환경과 requirements.txt를 사용한다.

```bash
python -m unittest
python verify_ready.py data/clean/quant.sqlite data/ready
python train.py data/ready artifacts/v0.1.0
python report.py artifacts/v0.1.0
```

모델은 `artifacts/v0.1.0/model.joblib`에 저장한다. StandardScaler와 Ridge를 포함하므로 입력을 미리 표준화하지 않는다. Joblib 파일은 신뢰할 수 있는 경로에서 생성한 것만 불러온다. GitHub에는 숫자와 열 이름으로 구성한 parameters.json을 공개한다. 파일의 features 순서대로 (입력 − mean) / scale을 계산한 후 coef와 내적하고 intercept를 더하면 소수 단위 수익률이 된다. 원본과 개별 예측 기록은 로컬에만 보관한다.

## 학습용 데이터

[2026-12-29 데이터 명세](reports/2026-12-29/manifest.json) · 원본 수집과 SQLite 생성 명령은 아래 실행 절에 있다.

```bash
python prepare.py data/clean/quant.sqlite data/ready
python verify_ready.py data/clean/quant.sqlite data/ready
```

| 파일 | 입력 거래일 | 마지막 정답일 | 행 수 | 티커 |
|---|---|---|---:|---:|
| train.csv | 2022-01-28 ~ 2024-12-24 | 2024-12-26 | 67,639 | 96 |
| validation.csv | 2024-12-27 ~ 2025-12-26 | 2025-12-29 | 24,199 | 97 |
| test.csv | 2025-12-30 ~ 2026-12-28 | 2026-12-29 | 24,727 | 101 |
| latest.csv | 2026-12-29 | 미관측 | 101 | 101 |

전 종목에 동일한 거래일 구간을 적용한다. 전체 거래일을 앞에서부터 약 60%, 20%, 20%로 분리했다. 종목마다 첫 20일은 계산에만 사용했고(2,020행), 정답이 다른 구간에 걸친 193행을 제외했다. 검증·테스트의 이동창에는 직전 구간에서 이미 관측된 과거 자료도 사용한다. 정답 없는 마지막 날은 별도 보관한다.

```python
from prepare import load_xy

X_train, y_train = load_xy("data/ready")
X_valid, y_valid = load_xy("data/ready", "validation")
```

입력값은 원래 단위다. 표준화는 학습 단계에서 학습 구간에만 맞추고 같은 변환을 다른 구간에 적용한다. 날짜, 티커, 정답 날짜는 입력에서 제외한다. 테스트 구간은 최종 평가용으로 보존한다.

| 열 | 정의 |
|---|---|
| return_1d, return_5d, return_20d | 분할 조정 종가를 1·5·20거래일 전 종가로 나눈 값에서 1을 뺀 수익률 |
| volatility_20d | 일간 수익률 20개의 표본 표준편차. 연율화하지 않음 |
| volume_ratio, ma20_ratio | 당일 거래량 / 20일 평균 거래량, 당일 종가 / 20일 평균 종가 − 1. 평균은 당일 포함 |
| nasdaq_return, sp500_return | 나스닥100과 S&P 500 종가의 전 거래일 대비 변동률 |
| vix, dollar_index | VIX와 미국 달러 지수의 당일 종가 |
| treasury_10y, treasury_2y | 거래일보다 이른 가장 최근 국채 금리 관측값. 연율 % 단위 |
| target_return_1d | 다음 거래일 종가 / 당일 종가 − 1. 배당 재투자 제외. 수익률 1%는 0.01로 표시 |

당일 모든 지표가 확정된 뒤를 기준으로 한다. 지수 확정 시차, 개정된 경제 자료, 현재 구성 종목을 소급 적용한 편향은 남아 있다. 큰 변동률도 임의로 잘라내지 않았다. 검증 스크립트는 내보낸 모든 입력값과 정답을 종목별 NumPy 배열로 다시 계산해 대조한다.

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
