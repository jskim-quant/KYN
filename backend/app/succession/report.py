"""승계 보고서 PDF. analyze() 결과만 받아 조판한다."""
from __future__ import annotations

import os
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.graphics.shapes import Drawing, Line, PolyLine, Polygon, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

INK, GOLD, LINE, SINK = colors.HexColor("#1B2A41"), colors.HexColor("#8A6D3B"), colors.HexColor("#D9D4C7"), colors.HexColor("#F5F2EA")
FONTS = [os.getenv("KYN_PDF_FONT", ""), str(Path(__file__).parent / "fonts" / "NanumGothic.ttf")]


def _font() -> str:
    for f in FONTS:
        if f and Path(f).is_file():
            pdfmetrics.registerFont(TTFont("KYN", f))
            return "KYN"
    pdfmetrics.registerFont(UnicodeCIDFont("HYGothic-Medium"))
    return "HYGothic-Medium"


def eok(v, sign=False) -> str:
    if v is None:
        return "-"
    return f"{v / 1e8:{'+' if sign else ''},.1f}억"


def proposal(r: dict) -> tuple[str, str]:
    """보고서가 다룰 전략. 화면의 첫 추천과 같은 규칙: 세금 목적에서, 지금 구조 말고 다른 답이 나오는 가장 좁은 자금부족 허용 확률."""
    f, hold = r.get("frontier"), r["benchmark_id"]
    live = {p["id"] for p in r["plans"] if p["status"] != "rejected"}
    if f:
        for e in sorted(map(float, f["stops"])):
            row = next(v for k, v in f["stops"].items() if float(k) == e)
            if e >= f["shortfall"] and row.get("tax") in live and row["tax"] != hold:
                return row["tax"], f"자금부족 확률 {e * 100:.0f}% 이내에서 세금이 가장 적은 전략" if e < 1 else "자금부족 확률에 제한을 두지 않고 세금이 가장 적은 전략"
        return hold, "조건에 맞는 다른 전략이 없음"
    x = next(x for x in r["recommendations"] if x["slot"] == "balanced")
    return x["plan_id"] or hold, "세금, 순자산, 하방위험을 함께 본 균형 전략"


def build_pdf(r: dict, plan_id: str | None = None) -> bytes:
    font = _font()
    st = lambda **k: ParagraphStyle("x", fontName=font, textColor=INK, wordWrap="CJK", **k)
    body, small = st(fontSize=10, leading=15), st(fontSize=8.5, leading=12)
    h1, h2 = st(fontSize=20, leading=28, spaceAfter=6), st(fontSize=13, leading=19, spaceBefore=12, spaceAfter=5, keepWithNext=1)
    P = lambda t, s=body: Paragraph(escape(str(t)), s)
    plans, names, meta, det = {p["id"]: p for p in r["plans"]}, r["names"], r["meta"], r["detail"]
    hold = plans[r["benchmark_id"]]
    chosen, basis = (plan_id, "사용자가 고른 전략") if plan_id in plans and plans[plan_id]["status"] != "rejected" else proposal(r)
    best = plans[chosen]
    fr = r.get("frontier")
    pt = next((x for x in fr["points"] if x["id"] == chosen), None) if fr else None
    m, b = best["metrics"], hold["metrics"]
    y0 = r["family"]["assumptions"]["base_year"]
    T = r["family"]["assumptions"]["horizon"]

    def table(rows, widths, head=True, style=small):
        t = Table([[c if hasattr(c, "wrap") else P(c, style) for c in row] for row in rows], colWidths=[w * mm for w in widths],
                  repeatRows=1 if head else 0)
        t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), .4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]
                              + ([("BACKGROUND", (0, 0), (-1, 0), SINK), ("LINEABOVE", (0, 0), (-1, 0), .8, INK)] if head else [])))
        return t

    S = []
    S += [P("가족 자산승계 분석 보고서", h1),
          P(f"{r['family']['name']}{' · 합성 데이터' if meta['synthetic'] else ''}", body),
          P(f"계산일 {meta['generated_at'][:10]} · 법령 기준일 {meta['rules_as_of']} ({meta['law_mode']}) · 규칙 {meta['rule_version']} · "
            f"엔진 {meta['engine_version']} · 시나리오 {meta['scenario_id']} · 전문가 승인: {meta['professional_review']}", small), Spacer(1, 8)]
    S += [P("1. 핵심 요약", h2)]
    if best is hold:
        S.append(P("탐색한 후보 가운데 현재 구조를 유지하는 것보다 나은 전략을 찾지 못했다."))
    else:
        S.append(P(f"{basis}이다. 현재 구조를 유지할 때보다 생애주기 세금(현재가치)이 평균 {eok(-m['tax_vs_hold'])} 줄고, "
                   f"{y0 + T}년 정산 후 가족 순자산은 평균 {eok(m['wealth_vs_hold'])} 늘어난다. "
                   f"전체 경로의 {m['p_better_than_hold'] * 100:.0f}%에서 유지보다 순자산이 많았다."))
        S += [Spacer(1, 4)] + [P(f"· {s['year']}년  {s['text']}{'  (' + s['trigger'] + ')' if s['trigger'] else ''}") for s in best["steps"]]
    S += [Spacer(1, 6), table([["지표", "현재 구조 유지", "제안 전략"],
        ["기대 총세금 (현재가치)", eok(b["tax_pv"]), eok(m["tax_pv"])], ["정산 후 순자산 평균", eok(b["wealth_mean"]), eok(m["wealth_mean"])],
        ["순자산 하위 5%", eok(b["wealth"]["p5"]), eok(m["wealth"]["p5"])],
        ["자금부족을 겪을 확률", f"{b['p_shortfall'] * 100:.0f}%", f"{m['p_shortfall'] * 100:.0f}%"],
        ["부동산 강제매각 확률", f"{b['p_forced_sale'] * 100:.0f}%", f"{m['p_forced_sale'] * 100:.0f}%"],
        ["평균 최대 자금부족액", eok(b["max_gap"]), eok(m["max_gap"])]], [70, 50, 50])]

    S += [P("2. 가족 구조", h2), table([["구성원", "출생", "세법상 거주지", "현금", "세후 연소득"]] + [
        [x["name"], x["birth_year"], x["tax_residency"], eok(x["cash"]), eok(x["net_income"])] for x in r["family"]["members"]], [38, 28, 36, 34, 34])]
    c = r["balance_sheet"]["consolidated"]
    cols = ("real_estate", "business", "financial", "cash", "corporate_equity", "loans", "deposits", "net_worth")
    S += [P("3. 연결 재무상태표", h2), table([["구성원·법인", "부동산", "사업", "금융자산", "현금", "법인지분", "대출", "보증금", "순자산"]] + [
        [x["name"]] + [eok(x.get(k, 0)) for k in cols] for x in r["balance_sheet"]["members"] + r["balance_sheet"]["corporations"]]
        + [["연결 합계 (지분 상계)"] + [eok(c[k]) if k in c else "-" for k in cols]], [30] + [18] * 8)]
    KN = {"inheritance": "상속세", "settle_inheritance": "잔여 상속세 (기간 말 정산)", "gift": "증여세", "cgt": "양도소득세", "acquisition": "취득세",
          "settle_acquisition": "잔여 상속 취득세", "income": "임대·금융소득세", "holding": "보유세", "corporate": "법인세", "settle_corporate": "법인 청산·배당세",
          "registration": "등록면허세", "securities": "증권거래세"}
    keys = [k for k in KN if b["tax_by_type"].get(k) or m["tax_by_type"].get(k)]
    S += [P("4. 세목별 기대 세금 (명목)", h2), table([["세목", "현재 구조 유지", "제안 전략"]] + [
        [KN[k], eok(b["tax_by_type"].get(k, 0)), eok(m["tax_by_type"].get(k, 0))] for k in keys], [70, 50, 50])]
    S += [P("5. 자산가격 가정", h2), table([["자산", "시가", "세법상 평가액", "모형", "기대성장률", "변동성"]] + [
        [a["name"], eok(a["market_value"]), eok(a["tax_value"]), a["price"]["kind"], f"{a['price']['mu'] * 100:.1f}%", f"{a['price']['sigma'] * 100:.0f}%"]
        for a in r["family"]["assets"]], [34, 28, 32, 28, 26, 22]), P("상승률은 전망이 아니라 비교를 위한 입력값이다.", small)]
    S += [P("6. 방법", h2), P(f"자산가격은 실제확률측도에서 GBM·점프확산·평균회귀 모형으로 생성하고 자산과 금리의 상관을 반영했다. "
        f"사망 시점은 {meta['life_table']['name']}의 기대여명에 맞춘 Gompertz 근사로 뽑았다. 전략마다 같은 난수를 쓰는 {meta['paths']:,}개 경로에서 "
        f"세금·현금흐름·소유권을 함께 계산했다. " + (f"후보 {fr['counts']['made']:,}개를 만들어 거래 규칙, 상환 능력, 자금부족 확률의 95% 상한으로 거르고 목적마다 가장 나은 전략을 골랐다. "
        f"결과는 {fr['search']['label']}이며 최적임을 증명하지 못했다. " if fr else f"기대 총세금이 최소인 전략을 찾고 그 {meta['tax_tolerance'] * 100:.0f}% 안에서 순자산·하방위험·자금부족을 함께 보고 골랐다. ") + "탐색과 평가에 서로 다른 난수를 썼다.")]
    S.append(P("7. 전략 비교", h2))
    rows = [["전략", "세금(현재가치)", "순자산", "유지 대비", "자금부족", "판정"]]
    V = {"beneficial": "유지보다 유리", "not_beneficial": "실익 없음", "benchmark": "기준", "rejected": "제외"}
    for p in sorted((p for p in r["plans"] if p["status"] != "rejected"), key=lambda p: p["metrics"]["tax_pv"]):
        q = p["metrics"]
        rows.append([p["name"], eok(q["tax_pv"]), eok(q["wealth_mean"]), eok(q["wealth_vs_hold"], True), f"{q['p_shortfall'] * 100:.0f}%",
                     V[p["status"]] + (" · 전문가 검토" if p["needs_expert"] else "")])
    S.append(table(rows, [64, 24, 22, 22, 18, 24]))
    S += [P("8. 거래 순서에 따른 차이", h2)]
    ref = r.get("reference_id") == chosen
    if not ref:
        S.append(P("제안 전략은 실행 순서를 바꾼 비교를 하지 않았다."))
    elif r["sequence"]:
        S.append(table([["실행 순서", "세금(현재가치)", "순자산"]] + [[" → ".join(x["order"]) + (" (선택안)" if x["is_current"] else ""), eok(x["tax_pv"]), eok(x["wealth"])] for x in r["sequence"]], [118, 28, 26]))
    else:
        S.append(P("제안 전략의 거래가 모두 같은 해에 있어 순서 비교 대상이 없다."))
    S += [KeepTogether([P("9. 가족 순자산 분포 (제안 전략, 정산 전)", h2), _fan(det[best["id"]]["fan"], font)])]
    S += [P("10. 유동성", h2), P(f"유지할 때 자금부족을 한 번이라도 겪을 확률은 {b['p_shortfall'] * 100:.0f}%, 제안 전략은 {m['p_shortfall'] * 100:.0f}%다. "
        f"상위 5% 경로의 최대 부족액은 각각 {eok(b['max_gap_p95'])}, {eok(m['max_gap_p95'])}이다.")]
    cases = [[x["case"], eok(x["wealth_gain"], True), eok(x["se"]), eok(-x["tax_saved"], True)] for x in (pt or {}).get("models") or []] or (
        [[x["case"], eok(x["wealth_vs_hold"], True), eok(x["se"]), eok(x["tax_vs_hold"], True)] for x in r["robustness"]] if ref else [])
    S.append(P("11. 가정이 틀렸을 때 (제안 전략 - 유지)", h2))
    S.append(table([["상황", "순자산 차이", "표준오차", "세금 차이"]] + cases, [76, 32, 30, 32]) if cases else P("이 전략은 가정을 바꾼 시험을 하지 않았다."))
    S.append(P("12. 적용 법령", h2))
    KS = {"official_verified": "전문가 검토", "text_checked": "원문 대조", "secondary_checked": "2차 자료 확인", "pending_review": "미확인"}
    S.append(table([["법령", "조문", "시행일", "검증 상태"]] + [[x["law"], x["article"], x["effective_from"] + (f" ~ {x['effective_to']}" if x["effective_to"] else ""), KS[x["status"]]] for x in r["rules"]], [58, 52, 38, 26]))
    S.append(P("13. 실행 일정과 확인 사항", h2))
    for s in best["steps"]:
        S.append(P(f"{s['year']}년  {s['text']}{' — ' + s['trigger'] if s['trigger'] else ''}"))
    for f in best["findings"]:
        S.append(P(f"· {f['message']}{' (' + f['law'] + ')' if f['law'] else ''}", small))
    S.append(P("14. 대안 전략", h2))
    S.append(table([["목적", "전략", "판정"]] + [[x["title"], plans[x["plan_id"]]["name"] if x["plan_id"] else "-", x["verdict"]] for x in r["recommendations"]], [44, 88, 42]))
    L = (fr or {}).get("lenses")
    if L:
        S.append(P("15. 목적별 전략", h2))
        look = lambda i: plans.get(hold["id"] if i == "HOLD" else i) if i else None
        S.append(table([["목적", "전략", "세금(현재가치)", "순자산", "자금부족"]] + [[t, look(L["picks"][k])["name"], eok(look(L["picks"][k])["metrics"]["tax_pv"]), eok(look(L["picks"][k])["metrics"]["wealth_mean"]), f"{look(L['picks'][k])['metrics']['p_shortfall'] * 100:.0f}%"]
                        if look(L["picks"][k]) else [t, "조건에 맞는 전략 없음", "-", "-", "-"] for k, t in L["names"].items()], [42, 62, 26, 24, 20]))
    if pt and pt.get("stress"):
        S.append(P("16. 스트레스 (확률을 부여하지 않은 가정)", h2))
        S.append(table([["상황", "순자산 감소", "자금부족", "유지 대비 순자산", "유지 대비 세금"]] + [[x["name"], eok(max(x["loss"], 0)), f"{x['short'] * 100:.0f}%", eok(x["wealth_gain"], True), eok(-x["tax_saved"], True)] for x in pt["stress"] if x["applies"]], [58, 28, 24, 32, 32]))
    S.append(P("17. 한계와 전문가 검토", h2))
    S += [P(f"· {x}") for x in r["input_warnings"] + r["limitations"]]
    S.append(Spacer(1, 6))
    S.append(P("이 문서는 계산 참고자료이며 세무·법률·투자 자문이 아니다. 실행 전 세무사와 변호사의 검토를 받아야 한다."))
    buf = BytesIO()
    foot = lambda cv, d: (cv.setFont(font, 7.5), cv.setFillColor(INK), cv.drawString(18 * mm, 10 * mm, f"KYN {meta['engine_version']} · {meta['scenario_id']}"),
                          cv.drawRightString(192 * mm, 10 * mm, str(d.page)))
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=18 * mm,
                      title="KYN 자산승계 분석 보고서", author="KYN").build(S, onFirstPage=foot, onLaterPages=foot)
    return buf.getvalue()


def _fan(fan: list[dict], font: str) -> Drawing:
    W, H, L, B = 480, 190, 44, 22
    d = Drawing(W, H)
    hi = max(x["p95"] for x in fan) * 1.04
    X = lambda i: L + i * (W - L - 8) / (len(fan) - 1)
    Y = lambda v: B + max(v, 0) / hi * (H - B - 8)
    for k in range(5):
        v = hi * k / 4
        d.add(Line(L, Y(v), W - 8, Y(v), strokeColor=LINE, strokeWidth=.4))
        d.add(String(L - 4, Y(v) - 3, f"{v / 1e8:.0f}억", fontName=font, fontSize=7, textAnchor="end", fillColor=INK))
    for lo, up, c in (("p5", "p95", "#E6DFCD"), ("p25", "p75", "#CDBE98")):
        pts = [c2 for i, x in enumerate(fan) for c2 in (X(i), Y(x[up]))] + [c2 for i, x in reversed(list(enumerate(fan))) for c2 in (X(i), Y(x[lo]))]
        d.add(Polygon(pts, fillColor=colors.HexColor(c), strokeColor=None))
    d.add(PolyLine([c for i, x in enumerate(fan) for c in (X(i), Y(x["p50"]))], strokeColor=INK, strokeWidth=1.6))
    for i in range(0, len(fan), max(1, len(fan) // 5)):
        d.add(String(X(i), 8, str(fan[i]["year"]), fontName=font, fontSize=7, textAnchor="middle", fillColor=INK))
    d.add(String(L + 6, H - 14, "선: 중앙값, 진한 띠: 25~75%, 옅은 띠: 5~95%", fontName=font, fontSize=7.5, fillColor=INK))
    return d
