"""Write a standalone aggregate evaluation report from a train.py run."""

import json
import sys
from pathlib import Path

import pandas as pd

from prepare import TARGET


def render(out):
    def read(name):
        return json.loads((out / f"{name}.json").read_text(encoding="utf-8"))

    meta = read("metadata")
    data = read("metrics")
    folds = read("walk_forward")
    test = data["test"]
    m = test["ridge"]
    b = test["unchanged"]
    delta = 100 * (m["mae"] - b["mae"])
    audit = pd.read_csv(out / "test_predictions.csv")
    differences = 100 * (audit.residual.abs() - audit[TARGET].abs())
    monthly = differences.groupby(audit.target_date.str[:7]).mean()
    bars = ""
    for month, d in monthly.items():
        width = abs(d) / max(monthly.abs().max(), 1e-9) * 49
        start = 50 - width if d < 0 else 50
        color = "#08786d" if d < 0 else "#b64726"
        bars += f'<div class="row"><span>{month}</span><div class="track"><i style="left:{start}%;width:{width}%;background:{color}"></i></div><strong style="color:{color}">{d:+.4f}</strong></div>'
    rows = ""
    for label, key in [
        ("Ridge", "ridge"),
        ("종가 유지", "unchanged"),
        ("학습 구간 평균 수익률", "train_mean"),
    ]:
        q = test[key]
        direction = "—" if q["direction"] is None else f"{q['direction']:.2%}"
        rows += f"<tr><td>{label}</td><td>{q['mae'] * 100:.4f}</td><td>{q['rmse'] * 100:.4f}</td><td>{q['r2']:.5f}</td><td>{direction}</td></tr>"
    period = meta["sets"]["test"]
    wins = sum(f["ridge"]["rmse"] < f["unchanged"]["rmse"] for f in folds)
    grid = read("validation_grid")
    html = f"""<!doctype html><html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Quant Lab · 다음 거래일 수익률 검증</title>
<style>
body{{margin:auto;padding:5vw;max-width:870px;font:16px/1.65 system-ui,sans-serif;color:#142d40;background:#f8fafb;font-variant-numeric:tabular-nums;word-break:keep-all}}
header{{border-top:5px solid #08786d;padding-top:16px;font-size:13px;font-weight:700;letter-spacing:2px;color:#08786d}}
h1{{font-size:clamp(24px,4vw,36px);line-height:1.35}} h2{{margin-top:38px;font-size:21px}}
p{{color:#42576b}} section{{background:white;border:1px solid #d8e2e8;border-radius:12px;padding:18px;overflow:auto}}
table{{border-collapse:collapse;width:100%;white-space:nowrap;font-size:14px}}
td,th{{padding:10px;text-align:right;border-bottom:1px solid #d8e2e8}}
td:first-child,th:first-child{{text-align:left}}tr:nth-child(2){{background:#eaf5f3}}
.row{{display:grid;grid-template-columns:70px 1fr 74px;align-items:center;font-size:13px;line-height:2}}
.track{{position:relative;height:100%;background:linear-gradient(to right,transparent 49.9%,#9aafbd 49.9% 50.1%,transparent 50.1%)}}
i{{position:absolute;top:25%;height:50%;border-radius:2px}} strong{{text-align:right}}
small{{color:#52687a}} @media print{{body{{padding:0;font-size:12px}}h2{{margin-top:14px}}.row{{line-height:1.5}}section{{break-inside:avoid}}}}
</style>
<header>QUANT LAB 3.0 / RIDGE · 0.1.0</header>
<h1>다음 거래일 수익률 예측 결과</h1>
<p>테스트 구간에서 모델의 평균 절대 오차는 종가 유지 기준보다 {abs(delta):.4f}%p {"컸다" if delta > 0 else "작았다" if delta < 0 else "차이가 났다"}. 실제 수익률이 0이 아닌 {test["nonflat_rows"]:,}건의 방향 일치율은 {m["direction"]:.2%}였다. 항상 상승으로 분류한 경우는 {test["up_fraction"]:.2%}였다.</p>
<h2>테스트 구간 비교</h2>
<p>{period["start"]} 입력부터 {period["last_target"]} 정답까지 · {period["tickers"]}개 티커 · {period["rows"]:,}건</p>
<section><table><tr><th>예측 방식</th><th>MAE (%p)</th><th>RMSE (%p)</th><th>R²</th><th>방향 일치율</th></tr>{rows}</table></section>
<p>MAE는 평균 절대 오차이고 RMSE는 큰 오차에 더 민감하다. 두 값 모두 작을수록 좋다. 음의 R²는 해당 구간의 실제 평균을 일괄 적용했을 때보다 제곱 오차가 컸다는 뜻이다.</p>
<h2>월별 평균 절대 오차 차이 (%p)</h2>
<p>모델 오차에서 종가 유지 기준의 오차를 뺐다. 왼쪽은 모델의 오차가 작은 달, 오른쪽은 큰 달이다.</p>
<section>{bars}</section>
<small>정답 날짜 기준. 첫 달과 마지막 달은 테스트에 포함된 거래일만 집계했다.</small>
<h2>학습과 검증 방법</h2>
<p>학습 {meta["sets"]["train"]["rows"]:,}행으로 12개 변수의 평균과 표준편차를 구하고 공통 회귀 모델을 학습했다. 검증 {meta["sets"]["validation"]["rows"]:,}행에서 후보 {len(grid)}개 중 RMSE가 가장 낮은 α={meta["alpha"]:g}을 선택했다. 테스트 결과로 설정을 다시 조정하지 않았다.</p>
<p>선택한 α로 학습 기간을 늘려 가며 과거 성능을 점검했을 때 {len(folds)}개 구간 중 {wins}개에서 종가 유지 기준보다 RMSE가 작았다. 이 점검은 별도 테스트에 앞선 보조 분석이다.</p>
<p>자료 수집 당시 나스닥100 구성 종목을 과거에 적용해 생존자 편향이 있다. 경제 지표의 과거 공표 버전과 시각까지 복원하지 않았다. 종목들이 같은 거래일의 시장 상황을 공유하므로 각 행을 독립적인 실험으로 해석하기 어렵다.</p></html>"""
    (out / "evaluation_report.html").write_text(html, encoding="utf-8")


if __name__ == "__main__":
    render(Path(sys.argv[1]))
