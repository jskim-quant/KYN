"""확률적 다목적 최적화. 실행 가능한 전략 공간을 여러 차원으로 펼치고, 점마다 결합분포를 계산해 고른다.

결정변수  증여(자산·금액·시점·받는 사람, 해마다 되풀이), 매각(살아서, 물려받은 뒤), 법인에 해마다 증여, 담보대출, 법인(출자금·지분·대여금·금리·배당), 투자 비중, 상속 방법
제약      법률·실질 검사, 재원, 지급불능, 자산 보존, 순자산 실익, 유동성 부족 확률(chance constraint)
탐색      Sobol 표본과 검증된 전략 틀에서 시작해 NSGA-II로 세금·순자산·CVaR·유동성 부족 확률을 함께 줄인다
확인      적은 경로로 거르고, 남은 점만 많은 경로로 다시 계산하고, 추천은 처음 보는 경로로 한 번 더 확인한다
고르는 법  가중치 합을 쓰지 않는다. 다른 목표를 한도로 묶고 하나의 목표만 최적화한다(epsilon-constraint)

전체 문제의 전역 최적은 증명하지 못한다. 결과는 근사 최적해로 표시한다.
"""
from __future__ import annotations

import multiprocessing as mp
import os
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from time import time
from typing import Callable, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from scipy.optimize import minimize_scalar
from scipy.stats import qmc

from . import regions, stress
from .model import Action, AssetKind, Credit, Family, Plan, Trigger
from .optimize import (EOK, Optimizer, Settings, _elder, _next, _owners, describe, generate_atoms, heir_sales, label, order, pair_stats,
                       template_plans, whole_sale)
from .rulebook import RuleBook
from .simulate import CORP, Simulator, build_market
from .substance import check_plan, check_result

HOLD = Plan(id="HOLD", code="S01", name="현재 구조 유지")
LEVELS = (1, 5, 25, 50, 75, 95, 99)
EPS = (.01, .02, .05, .1, .15, .2, .3, .5, 1.0)
KL = .05                # 분포가 틀릴 수 있는 폭(KL 거리)
PRESERVE = .9           # 하위 5% 순자산이 지금 구조의 90%보다 낮아지면 제외
MAX_DEALS = 8           # 실제로 챙길 수 있는 거래 수
SIMPLER = .01        # 목표값 차이가 이보다 작으면 같다고 본다
GOALS = {"tax": "절세 극대화", "robust": "위험 대비 세후 자산 극대화", "growth": "기대 자산성장 극대화"}
# 세금 효과가 해석이나 확인되지 않은 규칙에 달린 거래. 계산은 보여 주되 추천하지 않는다
UNCLEAR = {"UNEQUAL_ISSUE", "CONTRIBUTION", "UNEQUAL_REDUCTION", "UNFAIR_MERGER", "MERGER", "LOAN_SPLIT", "DE_GIFT_TAX", "NONRESIDENT", "EXCHANGE"}


class FrontierRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    family: Family
    depth: Literal["quick", "standard", "deep"] = "standard"
    seed: int = Field(20270201, ge=0, le=2**31 - 10)
    law_mode: Literal["current", "promulgated", "hypothetical"] = "promulgated"
    shortfall: float = Field(.05, ge=0, le=1, description="허용하는 유동성 부족 확률")


SIZE = {"quick": dict(start=64, pop=20, gens=3, low=200, mid=1000, keep=14, final=4000, polish=4, brood=6),
        "standard": dict(start=256, pop=40, gens=8, low=400, mid=4000, keep=30, final=20000, polish=24, brood=7),
        "deep": dict(start=512, pop=64, gens=16, low=400, mid=8000, keep=44, final=60000, polish=60, brood=12)}


# ── 점 하나의 위험 ──────────────────────────────────────────

def tail(loss: np.ndarray, level: float) -> tuple[float, float]:
    """(VaR, ES). ES는 손실이 큰 쪽 (1-level) 몫의 평균이고, 경로 수가 나누어떨어지지 않으면 비례해서 센다."""
    x = np.sort(loss)[::-1]
    m = len(x) * (1 - level)
    k = int(m)
    es = (x[:k].sum() + (m - k) * x[min(k, len(x) - 1)]) / m
    return float(x[min(k, len(x) - 1)]), float(es)


def worst_mean(x: np.ndarray, radius: float = KL) -> float:
    """KL 거리 radius 안의 모든 분포 중 가장 불리한 평균. sup_h -h log E[exp(-x/h)] - h radius."""
    s = float(x.std())
    if s < 1:
        return float(x.mean())
    z = (x - x.mean()) / s

    def dual(u: float) -> float:
        h = np.exp(u)
        a = -z / h
        m = a.max()
        return h * (m + np.log(np.exp(a - m).mean())) + h * radius
    return float(x.mean() - s * minimize_scalar(dual, bounds=(-3, 6), method="bounded").fun)


def upper(p: float, n: int) -> float:
    """발생 확률의 95% 신뢰상한(Wilson). 제약은 추정값이 아니라 이 값으로 지킨다."""
    z = 1.645
    return float((p + z * z / (2 * n) + z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / (1 + z * z / n))


def spread(x: np.ndarray) -> dict:
    return {f"p{k}": float(v) for k, v in zip(LEVELS, np.percentile(x, LEVELS))} | {"mean": float(x.mean()), "sd": float(x.std(ddof=1))}


class World:
    """한 가족의 시장 표본과 기준 전략 결과. 같은 표본을 모든 전략에 쓴다."""
    def __init__(self, fam: Family, law_mode: str, seed: int):
        self.fam, self.seed = fam, seed
        a = fam.assumptions
        self.rb = RuleBook(date(min(a.base_year - 1, date.today().year), 12, 27), law_mode)
        self.df = (1 + a.discount_rate) ** -a.horizon
        self.members = {m.id: i for i, m in enumerate(fam.members)}
        self._mk, self._hold = {}, {}

    def market(self, n: int, salt: int, fam: Family | None = None, tag: str = ""):
        if (n, salt, tag) not in self._mk:
            for k in [k for k in self._mk if k[0] >= 4000 and n >= 4000]:
                del self._mk[k]  # 큰 표본은 하나만 들고 있는다
            self._mk[n, salt, tag] = build_market(fam or self.fam, n, self.seed + salt)
        return self._mk[n, salt, tag]

    def simulate(self, plan: Plan, mk, fam: Family | None = None, **k):
        r = Simulator(fam or self.fam, mk, self.rb, collect_log=True, **k).run(plan)
        live = lambda x, y: mk.death[self.members[x]] >= max(y, 1) if x in self.members else np.ones(mk.n, bool)
        r.alive_at = {(a.source, a.target, a.year): float((live(a.source, a.year) & (live(a.target, a.year) if a.target else True)).mean()) for a in plan.actions}
        return r

    def hold(self, n: int, salt: int):
        if (n, salt) not in self._hold:
            self._hold[n, salt] = self.simulate(HOLD, self.market(n, salt), trace=True)
        return self._hold[n, salt]

    def score(self, plan: Plan, n: int, salt: int, rich: bool = False) -> dict:
        """이 전략의 결합분포에서 뽑은 지표. rich면 스펙트럼까지."""
        base = self.hold(n, salt)
        mk = self.market(n, salt)
        r = self.simulate(plan, mk, trace=rich)
        w0, w, wh = float(base.wealth[0].mean()), r.settled * self.df, base.settled * self.df
        loss = w0 - w
        q = lambda x: float(np.percentile(x, 5))
        bad = [f.dict() for f in check_result(plan, r, base) if f.level == "reject"]
        m = {"tax": float(r.tax_pv.mean()), "wealth": float(w.mean()), "short": float(r.shortfall.mean()), "forced": float(r.forced_sale.mean()),
             "insolvent": float((r.unresolved > 1e6).mean()), "gap": float(np.percentile(r.max_gap, 99)), "worst": worst_mean(w),
             "short_hi": upper(float(r.shortfall.mean()), n), "tax_saved": float((base.tax_pv - r.tax_pv).mean()), "wealth_gain": float((w - wh).mean()), "p_better": float((w > wh).mean()),
             "wealth_p5": q(w), "loss_sd": float(loss.std(ddof=1))}
        m |= self._shape(plan, r)
        for lv, name in ((.95, "95"), (.99, "99"), (.995, "995")):
            m[f"var{name}"], m[f"cvar{name}"] = tail(loss, lv)
        ph = float((base.unresolved > 1e6).mean())
        hard = [x["code"] for x in bad]
        if m["insolvent"] > ph + .01 and "INSOLVENT" not in hard:
            hard.append("INSOLVENT")
        if m["wealth_p5"] < PRESERVE * q(wh):
            hard.append("ASSET_LOSS")
        if m["wealth_gain"] < -1e6:
            hard.append("NO_BENEFIT")
        out = {"m": m, "hard": hard, "messages": bad}
        if rich:
            out |= self._rich(plan, r, base, w, wh)
        return out

    def _shape(self, plan: Plan, r) -> dict:
        """돈으로 재지 않는 성질: 남는 부동산의 비율, 형제자매 사이의 고른 정도, 거래 수."""
        estate = [a for a in self.fam.assets if a.is_real_estate]
        value = sum(a.market_value for a in estate)
        kept = sum(a.market_value * min(sum(r.ownership_end.get(a.id, {}).values()), 1) for a in estate) / value if value else None
        ratios = []
        for m in self.fam.members:
            same = {x.id for x in self.fam.members if x.parent_ids and set(x.parent_ids) & set(m.parent_ids)}
            if m.id == min(same, default=None) and len(same) > 1:
                w = [max(r.worth_after.get(i, 0.0), 0.0) for i in same]
                ratios.append(min(w) / max(w) if max(w) > 0 else 1.0)
        return {"kept": None if kept is None else float(kept), "balance": min(ratios) if ratios else None, "deals": deals(plan)}

    def _rich(self, plan: Plan, r, base, w, wh) -> dict:
        y0, T = self.fam.assumptions.base_year, self.fam.assumptions.horizon
        se = lambda x: pair_stats(x)[1]
        years = lambda v: [{"year": y0 + t, **{f"p{k}": float(x) for k, x in zip(LEVELS, np.percentile(v[t], LEVELS))}} for t in range(T + 1)]
        p = r.path
        band = {"wealth": years(r.wealth), "liquid": years(p["liquid"]), "debt": years(p["debt"]), "tax": years(p["tax"]), "estate": years(p["estate"]), "corp": years(p["corp"])}
        low, debt = p["liquid"][1:].min(0), p["debt"].max(0)
        ret = np.maximum(r.wealth[-1] / np.maximum(r.wealth[0], 1), 1e-9) ** (1 / T) - 1
        joint = {"순자산": w, "세금": r.tax_pv, "가장 적은 현금": low, "가장 많은 빚": debt, "법인 지분": p["corp"][-1], "순자산 수익률": ret}
        live = {k: v for k, v in joint.items() if v.std() > 1e-9 * max(abs(float(v.mean())), 1)}
        c = np.corrcoef(np.array(list(live.values()))) if len(live) > 1 else np.eye(len(live))
        bad = w <= np.percentile(w, 5)
        asked = sum(a.amount for a in plan.actions if a.kind == "borrow") + sum(a.bank_loan for a in plan.actions if a.kind == "related_sale")
        got = [x for x in r.log if x["kind"] == "borrow"]
        cover = p["cover"][1:].min(0)
        d = w - wh
        return {"dist": {"wealth": spread(w), "tax": spread(r.tax_pv), "low_cash": spread(low), "debt": spread(debt), "corp": spread(p["corp"][-1]), "return": spread(ret)},
                "hold_dist": {"wealth": spread(wh), "tax": spread(base.tax_pv)},
                "band": band, "joint": {"names": list(live), "corr": np.atleast_2d(c).tolist(),
                                       "bad_case": {k: {"bad": float(v[bad].mean()), "usual": float(v.mean())} for k, v in live.items()}},
                "loan": {"asked": float(asked), "approval": float(1 - r.loan_denied.mean()) if asked or r.loan_denied.any() else None, "got": float(sum(x.get("debt", 0) or 0 for x in got)),
                         "refinance_failed": float(r.refinance_failed.mean()), "peak": spread(debt), "cover_low": spread(np.minimum(cover, 99)), "p_cover_below_1": float((cover < 1).mean())},
                "tax_by_type": {k: float(v.mean()) for k, v in r.tax_nominal.items() if v.mean() > 1},
                "se": {"tax": se(r.tax_pv), "wealth": se(w), "tax_saved": se(base.tax_pv - r.tax_pv), "wealth_gain": se(d), "worst": se(w)},
                "short_by_year": [{"year": y0 + t, "p": float(v)} for t, v in enumerate(r.short_by_year)]}


# ── 여러 프로세스에서 계산 ──────────────────────────────────

_W: World | None = None


def _start(fam: str, law: str, seed: int):
    global _W
    _W = World(Family.model_validate_json(fam), law, seed)


def _call(job: tuple):
    return globals()[job[0]](_W, *job[1:])


def j_score(w: World, plan: Plan, n: int, salt: int, rich: bool = False) -> dict:
    return w.score(plan, n, salt, rich)


def j_stress(w: World, plan: Plan, n: int, shock: stress.Shock) -> dict:
    return stress.run(w.fam, w.market(n, 3), w.rb, shock, plan, w.df)


def j_crisis(w: World, plan: Plan, n: int) -> dict:
    """복합위기가 왔을 때 해마다의 가운데 값."""
    r = Simulator(w.fam, stress.shocked(w.fam, w.market(n, 3), stress.WORST), w.rb, trace=True).run(plan)
    return {k: np.median(v, 1).tolist() for k, v in (("wealth", r.wealth), *((k, r.path[k]) for k in ("liquid", "debt", "tax", "estate", "corp")))}


def j_reverse(w: World, plan: Plan, n: int) -> list[dict]:
    return stress.reverse(w.fam, w.market(n, 3), w.rb, plan, HOLD, w.df, w.members[_elder(w.fam)])


def j_model(w: World, plan: Plan, n: int, name: str, patch: dict) -> dict:
    """모형이 달랐다면. 같은 난수로 가정 하나만 바꾼다."""
    fam = w.fam
    if "drift" in patch or "vol" in patch:
        fam = fam.model_copy(update={"assets": [a.model_copy(update={"price": a.price.model_copy(update={
            "mu": a.price.mu + patch.get("drift", 0), "sigma": min(a.price.sigma * patch.get("vol", 1), 1.0)})}) for a in fam.assets]})
    rest = {k: v for k, v in patch.items() if k not in {"drift", "vol"}}
    if rest:
        fam = fam.model_copy(update={"assumptions": fam.assumptions.model_copy(update=rest)})
    mk = build_market(fam, n, w.seed + 4)
    h, r = (w.simulate(p, mk, fam) for p in (HOLD, plan))
    gain, se = pair_stats((r.settled - h.settled) * w.df)
    return {"case": name, "tax_saved": float((h.tax_pv - r.tax_pv).mean()), "wealth_gain": gain, "se": se, "short": float(r.shortfall.mean())}


def j_heat(w: World, plan: Plan, n: int, estate: float, rate: float) -> dict:
    s = stress.Shock("", "", "", estate=estate, rate=rate)
    a, b = (stress.run(w.fam, w.market(n, 3), w.rb, s, p, w.df) for p in (plan, HOLD))
    return {"estate": estate, "rate": rate, "tax_saved": b["tax"] - a["tax"], "wealth_gain": a["wealth"] - b["wealth"], "short": a["short"]}


class Pool:
    """프로세스를 쓸 수 없는 환경이면 하나씩 계산한다. 결과는 같다."""
    def __init__(self, fam: Family, law: str, seed: int, workers: int | None = None):
        n = workers or max(1, min(8, (os.cpu_count() or 2) - (1 if (os.cpu_count() or 2) > 4 else 0)))
        self.args, self.ex, self.count = (fam.model_dump_json(), law, seed), None, 0
        self.workers = n
        if n > 1:
            self.ex = ProcessPoolExecutor(n, mp_context=mp.get_context("spawn"), initializer=_start, initargs=self.args)
        else:
            _start(*self.args)

    def map(self, jobs: list[tuple]) -> list:
        self.count += len(jobs)
        if not self.ex:
            return [_call(j) for j in jobs]
        return list(self.ex.map(_call, jobs, chunksize=max(1, min(8, len(jobs) // (4 * self.workers)))))

    def later(self, job: tuple) -> Callable:
        if not self.ex:
            return lambda: _call(job)
        f = self.ex.submit(_call, job)
        return f.result

    def close(self):
        if self.ex:
            self.ex.shutdown(cancel_futures=True)


# ── 결정변수 ────────────────────────────────────────────────

class Space:
    """결정변수 벡터 [0,1]^D를 거래 계획으로 바꾸고, 계획을 조금씩 바꾸거나 섞는다."""
    D = 32

    def __init__(self, fam: Family, seed: int):
        self.fam, self.rng = fam, np.random.default_rng([seed, 9])
        self.elder = _elder(fam)
        self.kids, self.grand = _next(fam, self.elder, 1), _next(fam, self.elder, 2)
        self.sp = next(m.spouse_id for m in fam.members if m.id == self.elder)
        self.T = fam.assumptions.horizon
        self.cash = {m.id: m.cash for m in fam.members}
        own = [(a, h) for a, h in _owners(fam) if a.is_real_estate and fam.generation(h.owner_id) > 0 and a.kind != AssetKind.HOME]
        self.give = [(a, h) for a, h in own if not a.no_transfer]
        self.sale = [a for a in {a.id: a for a, _ in own}.values() if not a.no_sale and not a.lived_in]
        self.pledge = own
        people = {m.id for m in fam.members}
        # 물려받은 뒤 팔 수 있는 부동산. 사는 집도 부모가 떠난 뒤에는 팔 수 있다
        self.later = [a.id for a in fam.assets if a.is_real_estate and not a.no_sale and all(h.owner_id in people for h in a.holdings)
                      and any(fam.generation(h.owner_id) > 0 for h in a.holdings)]
        self.yearly = self._yearly()
        self.atoms = generate_atoms(fam)
        # 기존 탐색에 없는 거래: 은행 빚 갚기. 배우자 몫의 빚은 돈을 증여해 함께 갚는다
        self.repays = []
        for a in fam.assets:
            for h in a.holdings:
                if h.loan > 0:
                    pay = Action(kind="repay", year=0, source=h.owner_id, asset_id=a.id)
                    self.repays.append([pay])
                    if h.owner_id == self.sp:
                        self.repays.append([Action(kind="gift_cash", year=0, source=self.elder, target=self.sp, amount=int(h.loan)), pay])
                    if h.owner_id not in {m.id for m in fam.members}:  # 법인 빚은 부모가 정상 이자로 빌려준 돈으로 갚는다
                        self.repays.append([Action(kind="family_loan", year=0, source=self.elder, target=h.owner_id, amount=int(h.loan * .5)), pay])

    def _below(self, shares: dict[str, float]) -> int:
        """주주마다 한 해 이익이 1억원에 닿지 않는 가장 큰 법인 증여액. 법인세를 뺀 이익으로 따지고 백만원 단위로 내린다."""
        top = max((v for k, v in shares.items() if k != self.elder), default=0)
        return int(99_000_000 / top / .8 // 1_000_000) * 1_000_000 if top > 0 else 0

    def _yearly(self) -> list[list[Action]]:
        """해마다 되풀이하는 증여. 이미 있는 가족법인과 자녀·손자녀가 받는다."""
        out, span = [], sorted({min(y, self.T) for y in (5, 10, self.T)})
        for c in self.fam.corporations:
            mine = {h.owner_id: h.share for h in c.shareholders if h.owner_id in self.cash}
            if any(k in self.kids + self.grand for k in mine) and (amt := self._below(mine)):
                out += [[Action(kind="corp_gift", year=0, source=self.elder, target=c.id, amount=amt, repeat=n), Action(kind="invest", year=0, source=c.id, repeat=n)] for n in span]
        for who in self.kids + self.grand:
            out += [[Action(kind="gift_cash", year=0, source=self.elder, target=who, amount=x, repeat=n)] for x in (20_000_000, 50_000_000, 100_000_000) for n in span]
        return out

    def after(self, k: int) -> dict[str, int]:
        return {a: k for a in self.later}

    def decode(self, u: np.ndarray) -> Plan:
        v = iter(u)
        nx = lambda: float(next(v))
        pick = lambda xs, x: xs[min(int(x * len(xs)), len(xs) - 1)] if xs else None
        year = lambda x: min(int(x * 13), self.T - 1) if self.T > 1 else 0
        money = lambda x, lo, hi: int(lo * (hi / lo) ** x * EOK)
        acts: list[Action] = []
        cfg = dict(spouse_share=pick(["legal", "deduction_max", "none"], nx()), bridge_loan=nx() > .5, installment=nx() > .3, dividend_payout=round(nx(), 2), invest_weight=round(nx(), 2))
        # 재원: 매각, 담보대출, 없음
        src, which, size = nx(), nx(), nx()
        sold = None
        if src < .4 and self.sale:
            sold = pick(self.sale, which)
            acts += whole_sale(sold)
        elif src < .8 and self.pledge:
            a, h = pick(self.pledge, which)
            acts.append(Action(kind="borrow", year=0, source=h.owner_id, asset_id=a.id, amount=max(int(a.market_value * h.share * .7 * size), 10_000_000)))
        if nx() < .4:
            acts += [x for m in self.repays for x in m]
        # 자녀와 손자녀에게 증여
        for heirs, top, on in ((self.kids, 20, nx() < .7), (self.grand, 6, nx() < .5)):
            who, how, when, amt, twice = nx(), nx(), nx(), nx(), nx()
            left = [(a, h) for a, h in self.give if a is not sold]
            if not on or not heirs:
                continue
            to, y, x = pick(heirs, who), year(when), money(amt, .3, top)
            if left and how < (.6 if sold else .95):
                a, h = pick(left, how / (.6 if sold else .95))
                f = min(1.0, round(x / (a.market_value * h.share), 4))
                g = Action(kind="gift_asset", year=y, source=h.owner_id, target=to, asset_id=a.id, fraction=max(f, .001), assume_debt=True, donor_pays_tax=True)
            else:
                g = Action(kind="gift_cash", year=y, source=self.elder, target=to, amount=x)
            acts.append(g)
            if twice > .6 and y + 10 < self.T:
                acts.append(g.model_copy(update={"year": y + 10}))
        # 팔지 않은 부동산을 물려받은 뒤 팔지, 몇 년 뒤에 팔지
        wait = {}
        for a in self.later[:4]:
            if nx() < .5:
                wait[a] = (0, 1, 3, 5)[min(int(nx() * 4), 3)]
        # 가족법인: 출자금, 부모 지분, 대여금, 해마다 주는 돈
        if nx() < .45 and (self.grand or self.kids):
            eq, part, lend = nx(), nx(), nx()
            young = self.grand or self.kids
            total = money(eq, .1, 10)
            mine = {x: min(int(total * (1 - part) / len(young)), int(self.cash[x] * .8)) for x in young}
            shares = {k: x for k, x in mine.items() if x >= 1_000_000}
            if part > .05:
                shares[self.elder] = max(int(total * part), 1_000_000)
            if shares:
                acts += [Action(kind="found_corp", year=0, source=next(iter(shares)), shares=shares), Action(kind="invest", year=0, source=CORP)]
                if lend > .15:
                    acts.append(Action(kind="family_loan", year=0, source=self.elder, target=CORP, amount=money(lend, .3, 20), loan_rate=0 if lend < .7 else None))
                each, span = nx(), nx()
                total = sum(shares.values())
                if each > .4 and (top := self._below({k: v / total for k, v in shares.items()})):
                    n = max(2, int(span * self.T))
                    acts += [Action(kind="corp_gift", year=0, source=self.elder, target=CORP, amount=max(int(top * (each - .3) / .7), 1_000_000), repeat=n),
                             Action(kind="invest", year=0, source=CORP, repeat=n)]
        return self.tidy(Plan(id="S", name="", actions=acts, sell_after=wait, **cfg))

    @staticmethod
    def tidy(p: Plan) -> Plan:
        """중복 거래를 지우고, 매각이 사라지면 그 매각대금 투자도 지운다."""
        seen, acts = set(), []
        for a in p.actions:
            k = (a.kind, a.source, a.target, a.asset_id, a.year)
            if k not in seen:
                seen.add(k)
                acts.append(a)
            elif a.kind == "invest" and a.repeat > 1:  # 같은 사람의 투자는 긴 쪽 하나로
                i = next(i for i, x in enumerate(acts) if (x.kind, x.source, x.target, x.asset_id, x.year) == k)
                acts[i] = acts[i].model_copy(update={"repeat": max(acts[i].repeat, a.repeat)})
        sold = {(a.asset_id, a.source): a.year for a in acts if a.kind == "sell"}  # 판 뒤에는 증여하거나 담보로 잡을 수 없다
        acts = [a for a in acts if a.kind == "sell" or a.trigger or (a.asset_id, a.source) not in sold or a.year < sold[a.asset_id, a.source]]
        gone = {a for a, _ in sold}
        return p.model_copy(update={"actions": order(acts), "sell_after": {k: v for k, v in sorted(p.sell_after.items()) if k not in gone}, "id": "S", "code": "", "name": ""})

    def start(self, n: int) -> list[Plan]:
        u = qmc.Sobol(self.D, scramble=True, seed=self.rng).random(n)
        return [self.decode(np.clip(x, 0, 1 - 1e-9)) for x in u]

    def mutate(self, p: Plan) -> Plan:
        r, acts = self.rng, list(p.actions)
        up: dict = {}
        for _ in range(int(r.integers(1, 4))):
            roll = r.random()
            free = [i for i, a in enumerate(acts) if a.kind not in {"invest", "sell"}]
            if self.later and r.random() < .15:
                wait = dict(up.get("sell_after", p.sell_after))
                a = str(r.choice(self.later))
                if a in wait and r.random() < .5:
                    del wait[a]
                else:
                    wait[a] = int(r.choice([0, 1, 2, 3, 5]))
                up["sell_after"] = wait
            elif roll < .5 and free:
                i = int(r.choice(free))
                a, k = acts[i], float(np.exp(r.normal(0, .5)))
                if a.kind == "found_corp":
                    who = str(r.choice(list(a.shares)))
                    acts[i] = a.model_copy(update={"shares": {**a.shares, who: max(int(a.shares[who] * k), 1_000_000)}})
                elif a.repeat > 1 and r.random() < .4:
                    n = int(np.clip(a.repeat + r.integers(-4, 5), 2, self.T - a.year))
                    acts = [x.model_copy(update={"repeat": n}) if i == j or (x.kind == "invest" and x.source == a.target and x.repeat > 1) else x for j, x in enumerate(acts)]
                elif a.trigger is None and a.repeat == 1 and a.kind in {"gift_asset", "gift_cash"} and r.random() < .35:
                    y = int(np.clip(a.year + r.integers(-4, 5), 0, self.T - 1))
                    acts[i] = a.model_copy(update={"year": y})
                elif a.kind in {"gift_asset", "gift_cash"} and r.random() < .15:
                    heirs = [x for x in self.kids + self.grand if x != a.source]
                    acts[i] = a.model_copy(update={"target": str(r.choice(heirs))}) if heirs else a
                elif a.asset_id and a.kind != "borrow":
                    acts[i] = a.model_copy(update={"fraction": float(np.clip(round(a.fraction * k, 4), .001, 1)), "bank_loan": int(a.bank_loan * k)})
                elif a.amount:
                    acts[i] = a.model_copy(update={"amount": max(int(a.amount * k), 1_000_000)})
            elif roll < .58 and self.repays:
                for m in self.repays if r.random() < .5 else [self.repays[int(r.integers(len(self.repays)))]]:
                    acts += m
            elif roll < .62 and self.yearly:
                acts += self.yearly[int(r.integers(len(self.yearly)))]
            elif roll < .7 and self.atoms:
                acts += self.atoms[int(r.integers(len(self.atoms)))]
            elif roll < .8 and acts:
                a = acts[int(r.integers(len(acts)))]
                if a.kind == "sell":
                    gone = {x.source for x in acts if x.kind == "sell" and x.asset_id == a.asset_id}
                    acts = [x for x in acts if not (x.kind == "sell" and x.asset_id == a.asset_id) and not (x.kind == "invest" and x.source in gone)]
                elif a.kind == "found_corp":
                    c = a.target or CORP
                    acts = [x for x in acts if x is not a and c not in {x.source, x.target}]
                elif a.kind != "invest":
                    acts.remove(a)
            else:
                k = r.integers(5)
                up |= [{"spouse_share": str(r.choice(["legal", "deduction_max", "none"]))}, {"bridge_loan": not p.bridge_loan}, {"installment": not p.installment},
                       {"invest_weight": float(np.clip(round(p.invest_weight + r.normal(0, .25), 2), 0, 1))},
                       {"dividend_payout": float(np.clip(round(p.dividend_payout + r.normal(0, .25), 2), 0, 1))}][k]
        return self.tidy(p.model_copy(update={"actions": acts, **up}))

    def swap_sale(self, p: Plan) -> list[Plan]:
        """거래 구성은 그대로 두고 부동산을 파는 시점만 바꾼 계획들."""
        out = []
        for a in self.later:
            sells = {x.source for x in p.actions if x.kind == "sell" and x.asset_id == a}
            acts = [x for x in p.actions if not (x.kind == "sell" and x.asset_id == a) and not (x.kind == "invest" and x.source in sells)]
            rest = {k: v for k, v in p.sell_after.items() if k != a}
            out += [p.model_copy(update={"actions": acts, "sell_after": {**rest, **w}}) for w in ({}, {a: 0}, {a: 1}) if sells or {**rest, **w} != p.sell_after]
        return out

    def simplify(self, p: Plan) -> Plan:
        """같은 사람 사이의 증여 둘을 하나로 합치거나 거래 하나를 뺀다. 거래가 많으면 여러 번 되풀이한다."""
        r, acts = self.rng, list(p.actions)
        for _ in range(max(1, deals(p) - MAX_DEALS)):
            twins = [(i, j) for i, a in enumerate(acts) for j, b in enumerate(acts) if i < j and a.kind == b.kind and a.kind in {"gift_asset", "gift_cash"}
                     and (a.target, a.asset_id, a.repeat, b.repeat) == (b.target, b.asset_id, 1, 1) and (a.source == b.source or a.kind == "gift_cash")]
            if twins and r.random() < .6:
                i, j = twins[int(r.integers(len(twins)))]
                a, b = acts[i], acts[j]
                more = {"amount": a.amount + b.amount} if a.kind == "gift_cash" else {"fraction": round(1 - (1 - a.fraction) * (1 - b.fraction), 4)}
                acts[i] = (a if r.random() < .5 else b).model_copy(update=more)
                del acts[j]
            else:
                free = [i for i, a in enumerate(acts) if a.kind not in {"invest", "sell", "found_corp"}]
                if free:
                    del acts[int(r.choice(free))]
        return self.tidy(p.model_copy(update={"actions": acts}))

    def cross(self, a: Plan, b: Plan) -> Plan:
        """거래 묶음 단위로 섞는다. 법인과 매각은 관련 거래를 함께 옮긴다."""
        def parts(p: Plan):
            out: dict = {}
            sells = {x.source: x.asset_id for x in p.actions if x.kind == "sell"}
            corps = {x.target or CORP for x in p.actions if x.kind == "found_corp"}
            for i, x in enumerate(p.actions):
                c = next((c for c in corps if c in {x.source, x.target} or (x.kind == "found_corp" and (x.target or CORP) == c)), None)
                k = ("corp", c) if c else ("sell", x.asset_id if x.kind == "sell" else sells[x.source]) if x.kind == "sell" or (x.kind == "invest" and x.source in sells) else ("one", i, id(p))
                out.setdefault(k, []).append(x)
            return out
        pa, pb = parts(a), parts(b)
        acts = []
        for k in {**pa, **pb}:
            own = [g for g in (pa.get(k), pb.get(k)) if g]
            if self.rng.random() < (.55 if len(own) == 1 else 1):
                acts += own[int(self.rng.integers(len(own)))]
        cfg = {k: getattr(a if self.rng.random() < .5 else b, k) for k in ("spouse_share", "bridge_loan", "installment", "invest_weight", "dividend_payout", "in_kind", "sell_after")}
        return self.tidy(a.model_copy(update={"actions": acts, **cfg}))


def decisions(fam: Family, p: Plan) -> dict:
    """그림의 축으로 쓰는 결정변수 값."""
    val = {a.id: a.market_value for a in fam.assets}
    held = {(a.id, h.owner_id): h.share for a in fam.assets for h in a.holdings}
    nav = fam.corp_nav()
    worth = lambda a: val[a.asset_id] * held.get((a.asset_id, a.source), 0) if a.asset_id in val else nav.get((a.asset_id or "")[:-3], 0) * next(
        (h.share for c in fam.corporations if f"{c.id}_EQ" == a.asset_id for h in c.shareholders if h.owner_id == a.source), 0)
    gifts = [a for a in p.actions if a.kind in {"gift_asset", "gift_cash"}]
    size = [a.amount * a.repeat if a.kind == "gift_cash" else a.fraction * worth(a) for a in gifts]
    corp = [a for a in p.actions if a.kind == "found_corp"]
    people = {m.id for m in fam.members}
    return {"gift": float(sum(size)), "year": float(np.average([a.year for a in gifts], weights=size)) if sum(size) > 0 else None,
            "sale": float(sum(worth(a) for a in p.actions if a.kind == "sell")),
            "equity": float(sum(sum(a.shares.values()) for a in corp) + sum(sum(a.shares.values()) for a in p.actions if a.kind == "capital_increase")),
            "parent_share": float(sum(v for a in corp for k, v in a.shares.items() if fam.generation(k) > 0) / max(sum(sum(a.shares.values()) for a in corp), 1)) if corp else None,
            "lend": float(sum(a.amount for a in p.actions if a.kind == "family_loan" and a.target not in people)),
            "borrow": float(sum(a.amount for a in p.actions if a.kind == "borrow") + sum(min(a.bank_loan, a.fraction * worth(a)) for a in p.actions if a.kind == "related_sale")),
            "corp_gift": float(sum(a.amount * a.repeat for a in p.actions if a.kind == "corp_gift")), "heir_sale": float(sum(val[k] for k in p.sell_after if k in val)),
            "risky": p.invest_weight, "payout": p.dividend_payout}


# ── 다목적 탐색 ─────────────────────────────────────────────

AIMS = ("tax", "wealth", "cvar95", "short")


def aims(m: dict) -> list[float]:
    return [m["tax"], -m["wealth"], m["cvar95"], m["short"]]


def rank(F: np.ndarray, bad: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """비지배 순위와 혼잡 거리. 제약을 덜 어긴 쪽이 항상 앞선다."""
    n = len(F)
    better = (F[:, None] <= F[None]).all(2) & (F[:, None] < F[None]).any(2)
    dom = (bad[:, None] < bad[None]) | ((bad[:, None] == bad[None]) & better)
    level, left, k = np.full(n, -1), np.ones(n, bool), 0
    while left.any():
        front = left & ~(dom & left[:, None]).any(0)
        level[front], left[front], k = k, False, k + 1
    crowd = np.zeros(n)
    for k in range(level.max() + 1):
        i = np.flatnonzero(level == k)
        for j in range(F.shape[1]):
            o = i[np.argsort(F[i, j])]
            width = F[o[-1], j] - F[o[0], j]
            crowd[o[[0, -1]]] = np.inf
            if width > 0 and len(o) > 2:
                crowd[o[1:-1]] += (F[o[2:], j] - F[o[:-2], j]) / width
    return level, crowd


def nondominated(F: np.ndarray) -> np.ndarray:
    return np.array([not ((F <= f).all(1) & (F < f).any(1)).any() for f in F], bool)


def volume(F: np.ndarray, lo: np.ndarray, hi: np.ndarray, n: int = 20_000) -> float:
    """정해 둔 상자 안에서 후보들이 지배하는 부피의 비율. 세대가 지나도 늘지 않으면 탐색이 수렴한 것이다."""
    x = lo + (hi - lo) * np.random.default_rng(1).random((n, F.shape[1]))
    hit = np.zeros(n, bool)
    for f in F:
        hit |= (f <= x).all(1)
    return float(hit.mean())


def choose(points: list[dict], goal: str, eps: float, hold: dict) -> dict | None:
    """epsilon-constraint. 제약을 지키는 점만 남기고 목표 하나로 고른다. 화면의 규칙과 같아야 한다."""
    ok = [p for p in points if not p["hard"] and not p["review"] and (p["m"]["short_hi"] <= eps or eps >= 1)]
    if goal == "robust":
        ok = [p for p in ok if p["m"]["cvar99"] <= max(hold["cvar99"], 0) + 1e6 or p["id"] == "HOLD"]
    if not ok:
        return None
    key = lambda p: {"tax": p["m"]["tax"], "robust": -p["m"]["worst"], "growth": -p["m"]["wealth"]}[goal]
    best = min(map(key, ok))
    near = [p for p in ok if key(p) <= best + SIMPLER * abs(best)]
    return min(near, key=lambda p: (deals(p["plan"]), key(p)))  # 결과가 거의 같으면 거래가 적은 쪽


LENSES = {"growth": "가족 순자산을 가장 많이", "tax": "세금을 가장 적게", "liquidity": "돈이 모자랄 걱정을 가장 적게", "estate": "부동산을 가장 많이 남기기",
          "balance": "형제자매에게 가장 고르게", "simple": "가장 간단하게"}


def lens(points: list[dict], key: str, eps: float, hold: dict) -> dict | None:
    """목적 하나를 가장 앞에 두고 고른다. 부동산·균형·단순함은 가장 좋은 값과 거의 같은 것들 가운데 세금이 적은 쪽."""
    if key in {"growth", "tax"}:
        return choose(points, key, eps, hold)
    ok = [p for p in points if not p["hard"] and not p["review"] and p["id"] != "HOLD" and (p["m"]["short_hi"] <= eps or eps >= 1) and p["m"]["tax_saved"] > 0]
    if key == "balance":
        ok = [p for p in ok if p["m"]["balance"] is not None]
    if not ok:
        return None
    score, slack = {"liquidity": (lambda m: -m["short_hi"], .002), "estate": (lambda m: m["kept"] or 0, .01), "balance": (lambda m: m["balance"], .02), "simple": (lambda m: -m["deals"], 0)}[key]
    top = max(score(p["m"]) for p in ok)
    return min((p for p in ok if score(p["m"]) >= top - slack - 1e-12), key=lambda p: p["m"]["tax"])


def deals(p: Plan) -> int:
    """투자를 뺀 거래 수. 공동소유자가 함께 파는 것은 한 건이다."""
    return len({(a.kind, a.asset_id) if a.kind == "sell" else i for i, a in enumerate(p.actions) if a.kind != "invest"}) + len(p.sell_after)


class Frontier:
    def __init__(self, req: FrontierRequest, progress: Callable[[str], None] = lambda s: None, workers: int | None = None):
        fam = req.family
        self.assumed_credit = fam.assumptions.credit is None
        if self.assumed_credit:
            fam = fam.model_copy(update={"assumptions": fam.assumptions.model_copy(update={"credit": Credit()})})
        self.fam, self.req, self.say, self.z = fam, req, progress, SIZE[req.depth]
        self.pool = Pool(fam, req.law_mode, req.seed, workers)
        self.space = Space(fam, req.seed)
        self.points: dict[str, dict] = {}
        self.rejected: dict[str, int] = {}
        self.history: list[dict] = []
        self.box = None

    @staticmethod
    def key(p: Plan) -> str:
        return p.model_dump_json(exclude={"id", "name", "code", "note"})

    def explore(self, plans: list[Plan], origin: str) -> list[dict]:
        """법률·실질 검사를 통과한 새 계획만 시뮬레이션한다."""
        fresh = []
        for p in plans:
            k = self.key(p)
            if k in self.points:
                continue
            f = check_plan(self.fam, p)
            hard = sorted({x.code for x in f if x.level == "reject"}
                           | ({"TOO_MANY"} if deals(p) > 2 * MAX_DEALS else set()))
            review = sorted({x.message for x in f if x.code in UNCLEAR})
            pt = {"id": f"P{len(self.points):04d}", "plan": p, "origin": origin, "x": decisions(self.fam, p), "hard": hard, "review": review, "m": None,
                  "advice": sorted({x.message for x in f if x.level == "expert_review"})}
            self.points[k] = pt
            if not hard:
                fresh.append(pt)
        for pt, r in zip(fresh, self.pool.map([("j_score", pt["plan"], self.z["low"], 1) for pt in fresh])):
            # 거래가 많은 계획도 계산은 해 둔다. 추천할 수는 없지만 거래를 합치고 덜어 내는 출발점이 된다
            pt["m"], pt["hard"] = r["m"], r["hard"] + (["TOO_MANY"] if deals(pt["plan"]) > MAX_DEALS else [])
        return fresh

    @staticmethod
    def violation(p: dict) -> float:
        m = p["m"]
        return 0.0 if not p["hard"] else 1.0 + len(p["hard"]) + max(m["insolvent"], 0)

    def record(self) -> None:
        done = [p for p in self.points.values() if p["m"] and not p["hard"]]
        F = np.array([aims(p["m"]) for p in done])
        if self.box is None:  # 상자는 처음에 정하고 바꾸지 않는다
            w = np.ptp(F, 0)
            self.box = F.min(0) - .4 * w - 1e-9, F.max(0) + 1e-9
        self.history.append({"round": len(self.history), "evaluated": sum(p["m"] is not None for p in self.points.values()), "feasible": len(done), "volume": volume(F[nondominated(F)], *self.box)})

    def evolve(self, pop: list[dict]) -> None:
        z, rng = self.z, self.space.rng
        for g in range(z["gens"] + 1):
            self.record()
            if g == z["gens"]:
                return
            self.say(f"실행 가능 공간 탐색 {g + 1}/{z['gens']} (후보 {len(self.points)}개)")
            level, crowd = rank(np.array([aims(p["m"]) for p in pop]), np.array([self.violation(p) for p in pop]))
            o = np.lexsort((-crowd, level))[:z["pop"]]
            pop = [pop[i] for i in o]
            place = {id(p): i for i, p in enumerate(pop)}
            duel = lambda: min((pop[int(i)] for i in rng.integers(len(pop), size=2)), key=lambda p: place[id(p)])
            kids = [self.space.mutate(self.space.cross(duel()["plan"], duel()["plan"]) if rng.random() < .5 else duel()["plan"]) for _ in range(z["pop"])]
            pop = pop + self.explore(kids, "탐색")

    def intensify(self, hold: dict) -> None:
        """목표와 허용 확률마다 가장 나은 점 주위를 집중해서 다시 찾는다. 넓은 탐색만으로는 난수에 따라 답이 흔들린다."""
        rng, moves = self.space.rng, [[], *self.space.repays, *self.space.atoms, *self.space.yearly]
        spots = [(g, e) for g in GOALS for e in dict.fromkeys((self.req.shortfall, .2, 1.0))]
        best, still = {}, 0
        for k in range(self.z["polish"]):
            self.say(f"추천 주변을 집중 탐색 {k + 1}/{self.z['polish']} (후보 {len(self.points)}개)")
            done = [p for p in self.points.values() if p["m"] and not p["hard"]]
            wide = [p for p in done if not p["review"]]
            top = {(g, e): p for g, e in spots if (p := choose(done, g, e, hold)) is not None}
            score = {s: {"tax": -p["m"]["tax"], "robust": p["m"]["worst"], "growth": p["m"]["wealth"]}[s[0]] for s, p in top.items()}
            still = 0 if any(s not in best or v > best[s] + .001 * abs(best[s]) for s, v in score.items()) else still + 1
            best = {s: max(v, best.get(s, v)) for s, v in score.items()}
            if still >= 6:  # 여섯 번 이어서 0.1%도 나아지지 않으면 멈춘다
                break
            loose = [{**p, "hard": []} for p in self.points.values() if p["m"] and p["hard"] == ["TOO_MANY"]]
            free = [choose([*done, *loose], g, e, hold) for g, e in spots]
            # 한 구조에 갇히지 않게, 파는 자산과 빚 갚기·법인 사용이 다른 구조마다 가장 나은 점도 이어서 키운다
            kinds: dict = {}
            for p in [*done, *loose]:
                a = p["plan"].actions
                kinds.setdefault((frozenset(x.asset_id for x in a if x.kind == "sell"), any(x.kind == "repay" for x in a), any(x.kind == "found_corp" for x in a), any(x.kind == "related_sale" for x in a),
                                  bool(p["plan"].sell_after), any(x.kind == "corp_gift" for x in a)), []).append(p)
            best_of = [q for ps in kinds.values() if (q := choose(ps, "tax", self.req.shortfall, hold))]
            leads = {p["id"]: p for p in [*top.values(), *(p for p in free if p), *sorted(best_of, key=lambda p: p["m"]["tax"])[:6]]}
            kids = []
            for p in leads.values():
                near = sorted(wide, key=lambda q: abs(q["m"]["tax"] - p["m"]["tax"]) + abs(q["m"]["wealth"] - p["m"]["wealth"]))[1:12] or [p]
                for i in range(self.z["brood"]):
                    if deals(p["plan"]) > MAX_DEALS - 2 and i % 2 == 0:
                        kids.append(self.space.simplify(p["plan"]))
                    elif i % 3 == 0:
                        kids.append(self.space.mutate(p["plan"]))
                    elif i % 3 == 1:  # 거래 하나를 더해 본다. 여러 해에 걸쳐 차례로 모두 시험한다
                        kids.append(Space.tidy(p["plan"].model_copy(update={"actions": [*p["plan"].actions, *moves[int(rng.integers(len(moves)))]]})))
                    else:
                        kids.append(self.space.cross(p["plan"], near[int(rng.integers(len(near)))]["plan"]))
            self.explore(kids, "집중 탐색")
            if k % 4 == 3:
                self.record()

    def shortlist(self, hold: dict) -> list[dict]:
        """허용 확률과 목표마다 앞선 점, 그리고 비지배 점을 골고루."""
        done = [p for p in self.points.values() if p["m"] and not p["hard"]]
        picks: list[dict] = []
        take = lambda p: picks.append(p) if p is not None and all(p is not q for q in picks) else None
        for depth in range(3):
            for eps in EPS:
                for g in GOALS:
                    take(choose([p for p in done if all(p is not q for q in picks) or depth == 0], g, eps, hold))
        for e in (self.req.shortfall, 1.0):
            for k in LENSES:
                take(lens(done, k, e, hold))
        front = [p for p, k in zip(done, nondominated(np.array([aims(p["m"]) for p in done]))) if k]
        for p in sorted(front, key=lambda p: p["m"]["cvar95"])[:: max(1, len(front) // 8)]:
            take(p)
        must = [p for p in self.points.values() if p["origin"] == "기존 탐색" and p["m"] and not p["hard"]]
        for p in sorted(must, key=lambda p: p["m"]["tax"])[:2] + sorted(must, key=lambda p: -p["m"]["wealth"])[:2]:
            take(p)
        return picks[: self.z["keep"]] + [p for p in picks[self.z["keep"]:] if p["origin"] == "기존 탐색"][:3]

    def result(self) -> dict:
        return tidy(self.run())

    def run(self) -> dict:
        try:
            return self._run()
        finally:
            self.pool.close()

    def _run(self) -> dict:
        t0, z, fam = time(), self.z, self.fam
        self.say("검증된 전략 틀과 기존 탐색 결과를 모으는 중")
        base = self.explore([HOLD.model_copy(update={"id": "S", "name": "", "code": ""})], "현재 구조")[0]
        base["id"] = "HOLD"
        simple = self.explore([Space.tidy(p) for p in template_plans(fam)], "전략 틀")
        later = self.explore([Space.tidy(HOLD.model_copy(update={"sell_after": x, "installment": i})) for k in (0, 1, 3) for i in (True, False)
                              for x in [self.space.after(k), *({a: k} for a in self.space.later)] if x], "물려받은 뒤 팔기")
        quick = dict(search_paths=200, beam=4, depth=2, pool=10) if self.req.depth != "quick" else dict(search_paths=200, beam=2, depth=2, pool=6)
        waiting = self.pool.later(("j_old", self.req.seed, quick))
        self.say(f"방법 후보 {z['start']}개 계산")
        first = self.explore(self.space.start(z["start"]), "공간 표본")
        plans, old_time = waiting()
        old = self.explore([Space.tidy(p) for p in plans], "기존 탐색")
        self.evolve([base, *simple, *later, *old, *first])
        self.intensify(base["m"])
        search_time = time() - t0

        self.say("거래를 하나씩 빼도 되는지 확인")
        for _ in range(2):  # 도움이 되지 않는 거래를 덜어 낸 계획도 후보에 넣는다
            lean = [p for p in self.shortlist(base["m"])[:12] if deals(p["plan"]) > 1]
            self.explore([Space.tidy(p["plan"].model_copy(update={"actions": [a for a in p["plan"].actions if a is not x]})) for p in lean for x in p["plan"].actions if x.kind in {"gift_asset", "gift_cash", "borrow", "family_loan", "repay", "corp_gift"}], "거래 덜기")
            # 파는 시점만 바꿔 본다: 살아서 팔기로 한 것을 물려받은 뒤로 미루거나, 미룬 것을 없앤다
            self.explore([Space.tidy(q) for p in lean for q in self.space.swap_sale(p["plan"])], "파는 시점 바꾸기")
        self.say("남은 후보를 많은 경로로 다시 계산")
        picks = [base] + [p for p in self.shortlist(base["m"]) if p is not base]
        rich = self.pool.map([("j_score", p["plan"], z["mid"], 2, True) for p in picks])
        for p, r in zip(picks, rich):
            p["low"], p["m"], p["hard"], p["detail"] = p["m"], r["m"], r["hard"], {k: v for k, v in r.items() if k not in {"m", "hard"}}
        worst = self.pool.map([("j_stress", p["plan"], 400, stress.WORST) for p in picks])
        calm = self.pool.map([("j_stress", p["plan"], 400, stress.Shock("", "", "")) for p in picks])
        for p, a, b in zip(picks, worst, calm):
            p["m"]["stress_loss"] = b["wealth"] - a["wealth"]
            p["m"]["stress_short"] = a["short"]
        for p in picks:
            p["checked"] = True

        eps = self.req.shortfall
        chosen = {g: choose(picks, g, eps, base["m"]) for g in GOALS}
        self.stops = {f"{e}": {g: choose(picks, g, e, base["m"]) for g in GOALS} for e in dict.fromkeys((eps, *EPS))}
        narrow = next((e for e in sorted({eps, *EPS}) if e >= eps and any(p and p is not base for p in self.stops[f"{e}"].values())), 1.0)
        self.lenses = {"eps": narrow, "picks": {k: lens(picks, k, narrow, base["m"]) for k in LENSES}}
        finals = list({id(p): p for d in (*self.stops.values(), self.lenses["picks"]) for p in d.values() if p is not None and p is not base}.values())
        # 단순한 방법과 비교: 같은 규칙으로 후보 집합만 바꿔 고른다
        sets = {"현재 구조 유지": [base], "전략 틀만 비교": [base] + self._recheck(simple, picks), "기존 엔진 (Beam)": [base] + self._recheck(old, picks), "새 엔진": picks}
        duel = {(name, e): {g: choose(ps, g, e, base["m"]) for g in GOALS} for name, ps in sets.items() for e in dict.fromkeys((eps, 1.0))}

        self.say("처음 보는 경로로 추천을 다시 확인")
        look = list({id(p): p for p in [base, *finals, *(q for d in duel.values() for q in d.values() if q is not None)]}.values())
        for p, r in zip(look, self.pool.map([("j_score", p["plan"], z["final"], 5, True) for p in look])):
            p["holdout"] = {"m": r["m"], "se": r["se"], "hard": r["hard"], "paths": z["final"], "tax_gap": r["m"]["tax_saved"] - p["m"]["tax_saved"], "wealth_gap": r["m"]["wealth_gain"] - p["m"]["wealth_gain"]}
            p["detail"] = {k: v for k, v in r.items() if k not in {"m", "hard"}}
        self.say("스트레스 시험")
        self._stress([base, *finals])
        self.say("모형 가정과 금리·가격 민감도")
        self._models(finals)
        lead = chosen["tax"] if chosen["tax"] is not base else None
        lead = lead or next((p for p in chosen.values() if p is not None and p is not base), None) or next(iter(finals), None)
        slices = self.slice(lead) if lead else None
        self.say("5년 뒤에 다시 정하는 계획")
        rolling = self.rolling(lead) if lead else None
        self.limits = self.pool.map([("j_limit", 4000)])[0]
        self.say("부동산마다 언제 파는 것이 나은지 비교")
        self.sales = self.sale_times(base)
        self.say("해마다 넘기는 방법을 비교")
        self.gifts = self.gift_ways(lead)
        return self._pack(picks, chosen, finals, duel, slices, rolling, {"search": search_time, "old": old_time, "total": time() - t0})

    def sale_times(self, base: dict, most: int = 4) -> list[dict]:
        """다른 거래는 하지 않고 부동산 하나를 파는 시점만 바꿔 비교한다. 모두 같은 미래를 쓴다."""
        fam, T = self.fam, self.fam.assumptions.horizon
        assets = sorted((a for a in fam.assets if a.id in self.space.later), key=lambda a: -a.market_value)[:most]
        ways = [(f"now{y}" if y else "now", y) for y in (0, 5, 10) if y < T]
        todo = []
        for a in assets:
            # 살고 있는 집은 부모가 살아 있는 동안 파는 것을 비교하지 않는다
            todo += [(a, k, HOLD.model_copy(update={"id": "S", "actions": whole_sale(a, y)})) for k, y in ways if not a.lived_in]
            todo += [(a, f"after{w}", HOLD.model_copy(update={"id": "S", "sell_after": {a.id: w}})) for w in (0, 1, 3)]
        n = min(self.z["mid"], 2000)
        keep = self.pool.map([("j_score", HOLD, n, 2, True)])[0]
        rows = self.pool.map([("j_score", p, n, 2, True) for _, _, p in todo])
        years = self.pool.map([("j_sale", a.id, 1000) for a in assets])
        take = lambda k, r: {"key": k, **{x: r["m"][x] for x in ("tax", "wealth", "tax_saved", "wealth_gain", "short", "forced")}, "se": r["se"]["wealth_gain"],
                             "cgt": r["tax_by_type"].get("cgt", 0.0), "inheritance": r["tax_by_type"].get("inheritance", 0.0) + r["tax_by_type"].get("settle_inheritance", 0.0)}
        out = []
        for a, ys in zip(assets, years):
            mine = [take(k, r) for (b, k, p), r in zip(todo, rows) if b is a and not any(f.level == "reject" for f in check_plan(fam, p))]
            out.append({"asset": a.id, "name": a.name, "value": a.market_value, "tax_value": a.tax_value or a.market_value, "paths": n,
                        "basis": float(sum(h.acquisition_cost for h in a.holdings)), "since": min(h.acquisition_year for h in a.holdings), "idle_land": a.non_business_land, "years": ys, "ways": [take("keep", keep), *mine]})
        return out

    def gift_ways(self, lead: dict | None, years: int = 10) -> dict | None:
        """같은 돈을 개인에게 줄 때와 가족법인에 줄 때. 추천한 방법에 해마다 증여 하나만 더해 비교한다."""
        sp, fam = self.space, self.fam
        n, years = min(self.z["mid"], 2000), min(years, fam.assumptions.horizon)
        old = [(c.id, {h.owner_id: h.share for h in c.shareholders if h.owner_id in sp.cash}) for c in fam.corporations]
        old = [(c, own) for c, own in old if sum(v for k, v in own.items() if k in sp.kids + sp.grand) > .5]
        first: list[Action] = []
        if old:
            corp, own = max(old, key=lambda x: sum(v for k, v in x[1].items() if k in sp.kids + sp.grand))
        else:
            who = [k for k in sp.grand + sp.kids if sp.cash[k] >= 5_000_000]
            if not who:
                return None
            corp, own = CORP, {k: 1 / len(who) for k in who}
            first = [Action(kind="found_corp", year=0, source=who[0], target=CORP, shares={k: 4_000_000 for k in who})]
        top = sp._below(own)
        takers = [k for k in own if k != sp.elder]
        if not top or not takers:
            return None
        strip = lambda p: p.model_copy(update={"actions": [a for a in p.actions if a.kind not in {"gift_cash", "corp_gift", "found_corp"} and CORP not in {a.source, a.target}]})
        bases = [("lead", strip(lead["plan"]))] if lead else []
        if sp.sale:  # 추천한 방법에 현금이 없으면 부동산 하나를 판 돈으로 주는 경우를 본다
            big = max(self.sales, key=lambda x: next((w["wealth"] for w in x["ways"] if w["key"] == "now"), -1e18), default=None)
            asset = next((a for a in sp.sale if big and a.id == big["asset"]), sp.sale[0])
            bases.append((asset.name, HOLD.model_copy(update={"id": "S", "actions": whole_sale(asset)})))
        df = (1 + fam.assumptions.discount_rate) ** -fam.assumptions.horizon
        found = None
        for name, base in bases:
            todo = [("none", 0, base)]
            for x in (top // 2, top):
                each = int(x / len(takers))
                todo += [("person", x, base.model_copy(update={"actions": order([*base.actions, *(Action(kind="gift_cash", year=0, source=sp.elder, target=k, amount=each, repeat=years) for k in takers)])})),
                         ("corp", x, base.model_copy(update={"actions": order([*base.actions, *first, Action(kind="corp_gift", year=0, source=sp.elder, target=corp, amount=x, repeat=years), Action(kind="invest", year=0, source=corp, repeat=years)])}))]
            todo = [(k, x, Space.tidy(p)) for k, x, p in todo]
            if any(f.level == "reject" for _, _, p in todo for f in check_plan(fam, p)):
                continue
            rows = []
            for (k, x, _), r in zip(todo, self.pool.map([("j_score", p, n, 2, True) for _, _, p in todo])):
                t = r["tax_by_type"]
                out = t.get("settle_corporate", 0.0) * df
                rows.append({"key": k, "yearly": x, **{q: r["m"][q] for q in ("tax", "wealth", "short")}, "gift": t.get("gift", 0.0), "corporate": t.get("corporate", 0.0), "out": out,
                             "kept": r["m"]["wealth"] + out, "se": r["se"]["wealth_gain"], "ok": not {"UNFUNDED", "INSOLVENT", "TAX_FUNDING_GAP"} & set(r["hard"])})
            found = {"base": name, "years": years, "corp": corp, "new": not old, "holders": list(own), "line": top, "rows": rows}
            if any(r["ok"] for r in rows if r["key"] != "none"):
                return found
        return found

    def _recheck(self, ps: list[dict], picks: list[dict]) -> list[dict]:
        """비교 대상도 같은 큰 표본으로 고르게 한다."""
        done = [p for p in ps if p["m"] and not p["hard"]]
        top = {id(p): p for k, s in (("tax", 1), ("worst", -1), ("wealth", -1)) for e in (self.req.shortfall, 1.0)
               for p in sorted((q for q in done if (q["m"]["short_hi"] <= e or e >= 1) and not q["review"]), key=lambda q: s * q["m"][k])[:3]}
        todo = [p for p in top.values() if not p.get("checked")]
        for p, r in zip(todo, self.pool.map([("j_score", p["plan"], self.z["mid"], 2, True) for p in todo])):
            p["low"], p["m"], p["hard"], p["detail"] = p["m"], r["m"], r["hard"], {k: v for k, v in r.items() if k not in {"m", "hard"}}
            p["checked"] = True
            picks.append(p)
        if todo:
            both = self.pool.map([("j_stress", p["plan"], 400, s) for p in todo for s in (stress.WORST, stress.Shock("", "", ""))])
            for i, p in enumerate(todo):
                p["m"]["stress_loss"], p["m"]["stress_short"] = both[2 * i + 1]["wealth"] - both[2 * i]["wealth"], both[2 * i]["short"]
        return list(top.values())

    def _stress(self, ps: list[dict]):
        n = 400
        cases = [s for s in (*stress.HISTORICAL, *stress.HYPOTHETICAL, *stress.COMBINED)]
        live = [s for s in cases if stress.applies(self.fam, s)]
        calm = stress.Shock("", "", "")
        res = iter(self.pool.map([("j_stress", p["plan"], n, s) for p in ps for s in (calm, *live)]))
        table = {id(p): {s.key: next(res) for s in (calm, *live)} for p in ps}
        hold = table[id(ps[0])]
        for p in ps:
            t = table[id(p)]
            p["stress"] = [{"key": s.key, "name": s.name, "group": s.group, "note": s.note, "applies": s in live,
                            **({"loss": t[""]["wealth"] - t[s.key]["wealth"], "tax": t[s.key]["tax"], "tax_saved": hold[s.key]["tax"] - t[s.key]["tax"],
                                "wealth_gain": t[s.key]["wealth"] - hold[s.key]["wealth"], "short": t[s.key]["short"], "forced": t[s.key]["forced"], "insolvent": t[s.key]["insolvent"], "gap": t[s.key]["gap"]} if s in live else {})}
                           for s in cases]
        for p, r in zip(ps, self.pool.map([("j_crisis", p["plan"], n) for p in ps])):
            p["crisis"] = r
        for p, r in zip(ps[1:], self.pool.map([("j_reverse", p["plan"], 200) for p in ps[1:]])):
            p["reverse"] = r

    def _models(self, ps: list[dict]):
        A = self.fam.assumptions
        cases = [("기본", {}), ("부동산 상승률 2%p 낮음", {"drift": -.02}), ("부동산 변동성 1.5배", {"vol": 1.5}), ("함께 급락 (t-copula 4)", {"t_dof": 4.0}),
                 ("투자수익률 2%p 낮음", {"portfolio_mu": A.portfolio_mu - .02}), ("금리 변동 2배", {"rate_sigma": min(A.rate_sigma * 2, .1)}), ("사망 위험 2배", {"mortality": "stress"})]
        res = iter(self.pool.map([("j_model", p["plan"], 600, n, k) for p in ps for n, k in cases]))
        for p in ps:
            p["models"] = [next(res) for _ in cases]
        grid = [(e, r) for r in (0, .01, .02, .03, .04) for e in (-.4, -.3, -.2, -.1, 0)]
        res = iter(self.pool.map([("j_heat", p["plan"], 200, e, r) for p in ps for e, r in grid]))
        for p in ps:
            p["heat"] = [next(res) for _ in grid]

    def slice(self, p: dict) -> dict | None:
        """추천 전략의 두 변수만 바꾼 단면. 나머지 변수는 그대로 둔다."""
        plan, loans = p["plan"], [a for a in p["plan"].actions if a.kind == "borrow"]
        corp = next((a for a in plan.actions if a.kind == "found_corp"), None)
        lend = next((a for a in plan.actions if a.kind == "family_loan"), None)
        gift = next((a for a in plan.actions if a.kind in {"gift_asset", "gift_cash"}), None)
        x_kind = "lend" if corp and lend else "gift" if gift else "equity" if corp else None
        a, h = max(self.space.pledge, key=lambda q: q[0].market_value * q[1].share * (not any(s.kind == "sell" and s.asset_id == q[0].id for s in plan.actions)), default=(None, None))
        if x_kind is None or a is None:
            return None
        room = a.market_value * h.share * .8
        now = p["x"][x_kind]
        xs = [now * k for k in (0, .33, .67, 1, 1.5, 2, 3)]
        ys = [room * k for k in (0, .15, .3, .45, .6, .8, 1)]
        jobs, cells = [], []
        for x in xs:
            for y in ys:
                k = x / now if now else 0
                acts = []
                for b in plan.actions:
                    if b.kind == "borrow":
                        continue
                    if (x_kind == "lend" and b is lend) or (x_kind == "gift" and b.kind in {"gift_asset", "gift_cash"}):
                        if k == 0:
                            continue
                        b = b.model_copy(update={"fraction": float(np.clip(round(b.fraction * k, 4), .001, 1))} if b.kind == "gift_asset" else {"amount": int(b.amount * k)})
                    if x_kind == "equity" and b is corp:
                        b = b.model_copy(update={"shares": {q: max(int(v * k), 1_000_000) for q, v in b.shares.items()}})
                    acts.append(b)
                if y > 0:
                    acts.append(Action(kind="borrow", year=0, source=h.owner_id, asset_id=a.id, amount=int(y)))
                q = plan.model_copy(update={"actions": order(acts)})
                cells.append({"x": decisions(self.fam, q)[x_kind], "y": y, "bad": any(f.level == "reject" for f in check_plan(self.fam, q))})
                jobs.append(("j_score", q, 400, 1, True))
        for c, r in zip(cells, self.pool.map(jobs)):
            c |= {"hard": r["hard"] or (["RULE"] if c.pop("bad") else []), "approval": r["loan"]["approval"], **{k: r["m"][k] for k in ("short", "tax_saved", "wealth_gain", "cvar95", "insolvent")}}
            c.pop("bad", None)
            if not c["hard"] and c["approval"] is not None and c["approval"] < .5:
                c["hard"] = ["NO_LOAN"]  # 한도 안이라도 승인될 가능성이 절반이 안 되면 할 수 있는 거래로 보지 않는다
        return {"point": p["id"], "x": x_kind, "y": "borrow", "asset": a.name, "ltv": self.fam.assumptions.credit.ltv * a.market_value * h.share - h.loan - h.deposit,
                "now": [now, float(sum(b.amount for b in loans))], "cells": cells}

    def rolling(self, p: dict, at: int = 5) -> dict | None:
        """at년 뒤 가격을 보고 다시 정하는 정책. 연습 표본에서 고르고 처음 보는 표본에서 값을 잰다. 그때 알 수 있는 가격만 쓴다."""
        fam, plan = self.fam, p["plan"]
        gone = {a.asset_id for a in plan.actions if a.kind == "sell"}
        seen = [a for a in fam.assets if a.is_real_estate and a.id not in gone] or [a for a in fam.assets if a.is_real_estate]
        if fam.assumptions.horizon < at + 3 or not seen:
            return None
        watch = max(seen, key=lambda a: a.market_value)
        k = [a.id for a in fam.assets].index(watch.id)
        ratio = build_market(fam, 4000, self.req.seed + 2).index[k, at]
        lo, hi = (float(round(x, 3)) for x in np.percentile(ratio, [33, 67]))
        moves = [m for m in self.space.atoms if m[0].year == at and all(a.asset_id not in gone for a in m)]
        moves = sorted(moves, key=lambda m: m[0].kind != "sell")[:14]

        def policy(low, high, always=None) -> Plan:
            acts = [*plan.actions, *(always or [])]
            for m, op, r in ((low, "<=", lo), (high, ">=", hi)):
                acts += [a.model_copy(update={"trigger": Trigger(asset_id=watch.id, op=op, ratio=r, until=at)}) for a in m or []]
            return plan.model_copy(update={"actions": order(acts)})
        n = min(self.z["mid"], 2000)
        options = [None, *moves]
        size = len(options)
        fixed = self.pool.map([("j_score", policy(None, None, m), n, 6) for m in options])
        base = fixed[0]["m"]
        # 순자산과 위험을 해치지 않으면서 세금이 가장 적은 선택
        ok = lambda r: r["m"]["wealth"] >= base["wealth"] - 1e6 and r["m"]["short"] <= base["short"] + .005 and r["m"]["insolvent"] <= base["insolvent"] + .005
        best = lambda rs: min((i for i in range(len(rs)) if i == 0 or ok(rs[i])), key=lambda i: rs[i]["m"]["tax"])
        always = options[best(fixed)]  # 가격과 상관없이 미리 정해 둘 수 있는 가장 나은 추가 거래. 이것과 비교해야 기다리는 값만 남는다
        res = self.pool.map([("j_score", policy(m, None), n, 6) for m in options] + [("j_score", policy(None, m), n, 6) for m in options])
        i, j = best(res[:size]), best(res[size:])
        a, b = self.pool.map([("j_pair", policy(None, None, always), policy(options[i], options[j]), self.z["final"] // 2, 7)])[0]
        text = lambda m: "아무것도 더 하지 않음" if m is None else ", ".join(label(fam, x) for x in m if x.kind != "invest")
        same = i == 0 and j == 0
        return {"year": fam.assumptions.base_year + at, "watch": watch.name, "low": lo, "high": hi, "tried": 3 * size, "always": None if always is None else text(always),
                "if_low": text(options[i]), "if_middle": "처음 계획 그대로", "if_high": text(options[j]), "tax_cut": 0.0 if same else a[0], "tax_se": a[1], "wealth_gain": 0.0 if same else b[0], "wealth_se": b[1],
                "useful": bool(not same and a[0] > 2 * a[1] and b[0] > -2 * b[1]), "paths": self.z["final"] // 2}

    def _pack(self, picks, chosen, finals, duel, slices, rolling, clock) -> dict:
        fam, z = self.fam, self.z
        every = list(self.points.values())
        for p in every:
            for c in p["hard"]:
                self.rejected[c] = self.rejected.get(c, 0) + 1
        steps = lambda p: [{"year": fam.assumptions.base_year + a.year, "text": label(fam, a)} for a in p.actions if a.kind != "invest"] + [{"year": None, "text": x} for x in heir_sales(fam, p)]
        good = [p for p in picks if not p["hard"] and not p["review"]]
        on = nondominated(np.array([aims(p["m"]) for p in good])) if good else []
        front = {p["id"] for p, k in zip(good, on) if k}
        out = []
        for p in every:
            if p["m"] is None:
                continue
            row = {"id": p["id"], "origin": p["origin"], "x": p["x"], "m": p["m"], "hard": p["hard"], "review": p["review"], "checked": bool(p.get("checked"))}
            if p.get("checked"):
                plan = p["plan"].model_copy(update={"id": p["id"], "code": "FRT", "name": "현재 구조 유지" if p["id"] == "HOLD" else describe(fam, p["plan"])})
                row |= {"name": plan.name, "steps": steps(plan), "plan": plan.model_dump(mode="json"), "advice": p["advice"], "pareto": p["id"] in front, "detail": p["detail"],
                        **{k: p[k] for k in ("holdout", "stress", "crisis", "reverse", "models", "heat") if k in p}}
            out.append(row)
        compare = [{"method": name, "eps": e, **{g: ({"id": q["id"], **{k: q["holdout"]["m"][k] for k in ("tax", "worst", "wealth", "tax_saved", "wealth_gain", "short", "cvar99")},
                                            "se": q["holdout"]["se"], "hard": q["holdout"]["hard"]} if q else None) for g, q in d.items()}} for (name, e), d in duel.items()]
        base = next(p for p in picks if p["id"] == "HOLD")
        H = [h["volume"] for h in self.history]
        late = (H[-1] - H[max(0, len(H) - 4)]) / max(H[-1], 1e-9)
        A = fam.assumptions
        return {"goals": GOALS, "shortfall": self.req.shortfall, "hold": base["m"], "chosen": {g: p["id"] if p else None for g, p in chosen.items()}, "stops": {e: {g: p["id"] if p else None for g, p in d.items()} for e, d in self.stops.items()},
                "counts": {"made": len(every), "simulated": sum(p["m"] is not None for p in every), "feasible": sum(p["m"] is not None and not p["hard"] for p in every),
                           "review": sum(bool(p["review"]) and p["m"] is not None and not p["hard"] for p in every), "checked": sum(bool(p.get("checked")) for p in every)},
                "rejected": self.rejected, "points": out, "compare": compare, "slice": slices, "rolling": rolling, "limits": self.limits, "sales": self.sales, "gifts": self.gifts,
                "lenses": {"eps": self.lenses["eps"], "names": LENSES, "picks": {k: p["id"] if p else None for k, p in self.lenses["picks"].items()}},
                "search": {"label": "근사 최적해", "history": self.history, "late_gain": late, "converged": bool(late < .02), "seconds": {k: round(v, 1) for k, v in clock.items()},
                           "simulations": self.pool.count, "workers": self.pool.workers, "paths": {k: z[k] for k in ("low", "mid", "final")}, "seed": self.req.seed, "gap": None},
                "assumptions": {"credit": A.credit.model_dump(), "credit_assumed": self.assumed_credit, "kl": KL, "preserve": PRESERVE, "discount": A.discount_rate,
                                "regions": [{"asset": a.name, "region": a.region, "source": a.price.source or None, "vacancy": a.vacancy is not None} for a in fam.assets if a.is_real_estate]}}


def j_limit(w: World, n: int) -> list[dict]:
    """부동산마다 지금 더 빌릴 수 있는 돈. 담보 한도는 상한일 뿐이고 승인액은 감정가, 임대수입, 소득, 거절에 따라 달라진다."""
    mk = w.market(n, 2)
    s = Simulator(w.fam, mk, w.rb)
    s._reset(HOLD)
    s.t, out, c = 0, [], w.fam.assumptions.credit
    names = {m.id: m.name for m in w.fam.members} | {k.id: k.name for k in w.fam.corporations}
    for k, a in enumerate(w.fam.assets):
        for h in a.holdings if a.is_real_estate and a.kind != AssetKind.HOME else ():
            got = np.maximum(s._approved(k, s.e[h.owner_id]) - h.loan, 0)
            cap = max(a.market_value * h.share * c.ltv - h.loan - h.deposit, 0)
            out.append({"asset": a.name, "asset_id": a.id, "owner": names[h.owner_id], "cap": cap, "approved": spread(got), "p_none": float((got < 1e6).mean()), "rate": a.loan_rate,
                        "chance": [{"share": x, "p": float((got >= cap * x - 1).mean())} for x in (.25, .5, .75, 1.0)] if cap > 0 else []})
    return out


def j_sale(w: World, aid: str, n: int) -> list[dict]:
    """아무것도 하지 않다가 그해에 이 부동산 전부를 팔 때의 양도세. 소유자마다 계산해 더한다."""
    s = Simulator(w.fam, w.market(n, 2), w.rb)
    s._reset(HOLD)
    a, out = s.x[aid], []
    for t in range(s.T + 1):
        s.t, s.year_gain, s.pending = t, {}, {}
        tax = sum(s._cgt(a, i, s.units[a, i], s.mv(a), s.units[a, i] * s.mv(a) * s.sellc[a]) for i in range(s.nm) if s.units[a, i].any())
        out.append({"year": w.fam.assumptions.base_year + t, "price": float(s.mv(a).mean()), "tax": float(np.mean(tax))})
    return out


def j_old(w: World, seed: int, size: dict) -> tuple[list[Plan], float]:
    """기존 엔진의 조합 탐색. 비교 기준이자 새 탐색의 출발점이다."""
    t = time()
    return Optimizer(w.fam, w.rb, Settings(paths=200, seed=seed, **size)).search(), time() - t


def j_pair(w: World, a: Plan, b: Plan, n: int, salt: int):
    mk = w.market(n, salt)
    x, y = w.simulate(a, mk), w.simulate(b, mk)
    return pair_stats(x.tax_pv - y.tax_pv), pair_stats((y.settled - x.settled) * w.df)


def tidy(x):
    """JSON으로 보낼 수 있게 바꾸고 원 단위 아래는 버린다."""
    if isinstance(x, dict):
        return {k: tidy(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [tidy(v) for v in x]
    if isinstance(x, (float, np.floating)):
        return round(float(x)) if abs(x) >= 1e4 else float(f"{x:.6g}")
    return x.item() if isinstance(x, np.generic) else x


def optimize(req: FrontierRequest, progress: Callable[[str], None] = lambda s: None, workers: int | None = None) -> dict:
    return Frontier(req, progress, workers).result()
