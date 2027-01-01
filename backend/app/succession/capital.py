"""증자, 현물출자, 감자, 합병.

법인의 전체 주식을 항상 1단위로 두고, 새 주식은 '증자 전 전체 주식 대비 비율'로 센 뒤 다시 1로 맞춘다.
주주 e의 증자 전 지분 u, 새 주식 n, 새 주식 합계 M, 발행가 p, 증자 전 평가액 V일 때
    증자 후 1주 가액  A = (V + p*M) / (1 + M)            (상증세법 시행령 제29조 제2항)
    e의 이익          (A - p) * (n - u*M)
이 식은 균등배정분을 초과한 주식의 이익(저가발행)이면서, e가 실제로 얻은 가치 (u+n)A - uV - np 와 항등이다.
부호가 뒤집히면 고가발행이다. 이익의 합은 항상 0이라 준 사람과 받은 사람이 정확히 대응한다.

법인이 주주로서 이익을 주거나 받는 경우(법인세 부당행위계산, 특정법인 증여의제)는 계산하지 않고 표시만 한다.
"""
from __future__ import annotations

import numpy as np

from . import tax
from .model import Action


class CapitalMixin:
    # ── 공통 ────────────────────────────────────────────────
    def _may_hold(self, holder: int, a: int) -> np.ndarray:
        """법인이 자기 주식이나 자기를 소유한 법인의 주식을 갖는 거래는 막는다 (상법 제342조의2)."""
        if a < self.nk or holder < self.nm:
            return np.ones(self.N, bool)
        c = self.nm + a - self.nk
        return ~self._owns(c, holder) if c != holder else np.zeros(self.N, bool)

    def _flag(self, reason: str, mask: np.ndarray):
        if mask.any():
            self.unsupported[reason] = self.unsupported.get(reason, np.zeros(self.N, bool)) | mask

    def _capital_gifts(self, amt: np.ndarray, taxed: np.ndarray) -> np.ndarray:
        """amt[r, d] = d가 r에게 넘긴 이익. 과세되는 이익을 증여로 신고하고 주주별 (이익, 세금)을 돌려준다."""
        self._flag("법인 주주가 증자·감자·합병 이익을 주거나 받는다",
                   (amt[self.nm:].sum((0, 1)) + amt[:, self.nm:].sum((0, 1))) > 1e6)
        gain, paid = np.zeros((self.E, self.N)), np.zeros((self.E, self.N))
        for r in range(self.nm):
            for d in range(self.nm):
                g = amt[r, d] * taxed[r]
                if d == r or not (g > 1).any():
                    continue
                t = self._gift_tax(d, r, g, self.t, True)
                self._pay_tax(r, "gift", t, "gift")
                gain[r] += g
                paid[r] += t
        return gain, paid

    def _pairs(self, transfer: np.ndarray) -> np.ndarray:
        """주주별 순이익(합계 0)을 준 사람 비율대로 나눈 [받은 사람, 준 사람] 행렬."""
        give, get = np.maximum(-transfer, 0), np.maximum(transfer, 0)
        total = give.sum(0)
        w = np.divide(give, total, out=np.zeros_like(give), where=total > 1)
        return get[:, None] * w[None]

    def _rescale(self, q: int, units: np.ndarray, basis_total: np.ndarray, acq: np.ndarray, ok: np.ndarray):
        """새 주식 수(units)를 합계 1로 맞춘다. basis_total은 주주별 취득가액 총액."""
        total = np.where(ok, units.sum(0), 1)
        has = units > 1e-12
        per = np.divide(basis_total, units, out=np.zeros_like(units), where=has) * total
        fresh = ok & (self.units[q] <= 1e-12) & has
        self.gift_t[q] = np.where(fresh, -99, self.gift_t[q])
        self.cbasis[q] = np.where(ok, np.where(self.t - self.gift_t[q] < self._carry_years(q), self.cbasis[q] * total, per), self.cbasis[q])
        self.cacq[q] = np.where(ok & (self.t - self.gift_t[q] >= self._carry_years(q)), acq, self.cacq[q])
        self.basis[q] = np.where(ok, per, self.basis[q])
        self.acq[q] = np.where(ok, acq, self.acq[q])
        self.units[q] = np.where(ok, np.where(has, units / total, 0), self.units[q])

    def _deemed_dividend(self, e: int, amount: np.ndarray, exempt_rate: np.ndarray | float = 0.0) -> np.ndarray:
        """의제배당에 대한 추가 세액. 개인은 올해 다른 금융소득 위에 쌓아서 계산한다."""
        amount = np.maximum(amount, 0)
        if not amount.any():
            return amount
        if e >= self.nm:
            t = self._corp_more(e, amount * (1 - exempt_rate))
            self._pay_tax(e, "corporate", t)
            return t
        f = lambda x: tax.financial_income_tax(x, self.ti_y[e], self.p)
        t = f(self.fin_y[e] + amount) - f(self.fin_y[e])
        self.fin_y[e] += amount
        self._pay_tax(e, "income", t)
        return t

    # ── 증자·현물출자 ───────────────────────────────────────
    def _issue(self, c: int, paid: np.ndarray, ratio: float, ok: np.ndarray) -> dict:
        """paid[주주] 만큼 납입받고 신주를 발행한다. 현금·자산 이동은 호출한 쪽에서 끝낸다."""
        q = self.eq(c)
        V = self._pre_issue[0]
        price = np.where(V > 1, V, np.maximum(self.paid_in[c], 1)) * ratio  # 평가액이 0 이하면 액면 발행
        new = paid / price
        M = new.sum(0)
        after = (V + paid.sum(0)) / (1 + M)
        old = self.units[q].copy()
        transfer = (after - price) * (new - old * M) * ok
        transfer = np.where((V <= 0) & (after <= 0), 0, transfer)
        units = old + new
        acq = np.divide(old * self.acq[q] + new * self.t, units, out=np.zeros_like(units), where=units > 1e-12)
        gain, gtax = self._capital_gifts(self._pairs(transfer), np.ones((self.E, self.N), bool))
        self._rescale(q, units, old * self.basis[q] + paid + gain, acq, ok)
        self.paid_in[c] += paid.sum(0)
        self._pay_tax(c, "registration", paid.sum(0) * self.p["capital_registration"]["rate"])
        self._spend(c, self.a.capital_change_cost * ok)
        return {"transfer": transfer, "gift_tax": gtax, "price": price, "after": after}

    def _do_capital_increase(self, act: Action, s: int, mask):
        c = self.e[act.target]
        paid = np.zeros((self.E, self.N))
        ok = mask & self._running(c)
        for k, v in act.shares.items():
            e = self.e[k]
            ok = ok & self.alive[e] & (self.cash[e] >= v) & self._may_hold(e, self.eq(c))
            paid[e] = v
        paid = paid * ok
        self._pre_issue = (self._share_value(c),)
        self.cash -= paid
        self.cash[c] += paid.sum(0)
        out = self._issue(c, paid, act.price_ratio, ok)
        for k in act.shares:
            e = self.e[k]
            self._record("capital_increase", e, c, self.eq(c), ok, market_value=paid[e], cash=paid[e], price=out["price"],
                         fraction=self.units[self.eq(c), e], benefit=out["transfer"][e], gift_tax=out["gift_tax"][e])
        return ok

    def _do_contribute(self, act: Action, s: int, mask):
        """현물출자. 출자자는 시가로 양도한 것으로 과세된다(지주회사 전환 과세이연은 적용하지 않는다)."""
        a, c = self.x[act.asset_id], self.e[act.target]
        ok = mask & self._running(c) & (self.units[a, s] > 1e-12) & self._may_hold(c, a) & self._may_hold(s, self.eq(c))
        q, loan, dep = self._slice(a, s, act.fraction, ok)
        value = q * self.tv(a)
        net = value - loan - dep
        acq = self._acq_tax(a, 0 * value, value, self.mv(a), True)
        ok = ok & (net > 0) & (self.cash[c] >= acq + self.a.capital_change_cost)
        q, loan, dep, value, net, acq = (v * ok for v in (q, loan, dep, value, net, acq))
        self._pre_issue = (self._share_value(c),)
        t = self._cgt(a, s, q, self.tv(a))
        paid = np.zeros((self.E, self.N))
        paid[s] = net
        self._move(a, s, c, q, self.tv(a).copy(), self.t)
        self._shift_debt(a, s, c, loan, dep)
        out = self._issue(c, paid, act.price_ratio, ok)
        self._pay_tax(s, "corporate" if s >= self.nm else "cgt", t)
        self._pay_tax(s, "securities", self._securities_tax(a, value))
        self._pay_tax(c, "acquisition", acq)
        self._record("contribute", s, c, a, ok, market_value=q * self.mv(a), tax_value=value, debt=loan + dep, fraction=q, cgt=t,
                     acquisition_tax=acq, benefit=out["transfer"][s], gift_tax=out["gift_tax"].sum(0))
        return ok

    # ── 감자 ────────────────────────────────────────────────
    def _do_capital_reduction(self, act: Action, s: int, mask):
        c, r = self.e[act.target], self.p["capital_reduction"]
        q = self.eq(c)
        old = self.units[q].copy()
        cut = np.zeros_like(old)
        if s == c:
            cut[:] = old * act.fraction
        else:
            cut[s] = old[s] * act.fraction
        V = self._share_value(c)
        price = V * act.price_ratio
        Q = cut.sum(0)
        ok = mask & self._running(c) & (Q > 1e-12) & (Q < 1 - 1e-9) & (
            self.cash[c] - self.a.cash_reserve >= Q * price + self.a.capital_change_cost)
        cut, Q = cut * ok, Q * ok
        units = old - cut
        after = units / (1 - Q)
        amt = np.maximum(V - price, 0) * after[:, None] * cut[None]      # (평가액-대가) x 감자 후 지분율 x 상대방의 감자주식
        amt[np.arange(self.E), np.arange(self.E)] = 0
        taxed = (amt.sum(1) >= r["amount"]) | (V - price >= V * r["ratio"])
        pay, cost = cut * price, cut * self.basis[q]
        basis_left = units * self.basis[q]
        self.cash += pay
        self.cash[c] -= pay.sum(0)
        gain, gtax = self._capital_gifts(amt, taxed)
        self._rescale(q, units, basis_left + gain, self.acq[q].copy(), ok)
        self.paid_in[c] *= 1 - Q
        self._spend(c, self.a.capital_change_cost * ok)
        for e in range(self.E):
            if cut[e].any() and e != c:
                t = self._deemed_dividend(e, pay[e] - cost[e])  # 감자 의제배당은 법인 주주도 익금불산입이 안 된다
                self._record("capital_reduction", e, c, q, ok & (cut[e] > 0), market_value=cut[e] * V, cash=pay[e], price=price,
                             fraction=cut[e], benefit=amt[e].sum(0) - amt[:, e].sum(0), income_tax=t, gift_tax=gtax.sum(0))
        return ok

    # ── 합병 ────────────────────────────────────────────────
    def _do_merge(self, act: Action, b: int, mask):
        """b를 a에 흡수합병한다. 신주는 b의 외부 주주에게만 준다."""
        a, rm, rg = self.e[act.target], self.p["merger"], self.p["merger_gift"]
        qa, qb = self.eq(a), self.eq(b)
        VA, VB = self._share_value(a), self._share_value(b)
        ua, ub = self.units[qa].copy(), self.units[qb].copy()
        whole = ub[a] > 1 - 1e-9                                         # 완전자회사 흡수: 신주 발행 없음
        ok = mask & self._running(a) & self._running(b) & (((VA > 1) & (VB > 1)) | whole)
        for c in range(self.nm, self.E):                                 # 합병으로 순환출자가 생기면 실행하지 않는다
            if c not in (a, b):
                ok = ok & ~((self.units[self.eq(c), b] > 0) & self._owns(c, a)) & ~((ub[c] > 0) & self._owns(a, c))
        aged = (self.t - self.corp_t[a] >= rm["min_years"]) & (self.t - self.corp_t[b] >= rm["min_years"])
        qual = (aged & act.qualified) | whole
        x = np.where(ok, np.divide(VB, VA, out=np.zeros(self.N), where=VA > 1) * act.price_ratio, 0)
        ext_a, ext_b = ua.copy(), ub.copy()
        ext_a[b], ext_b[a] = 0, 0                                        # 서로 가진 주식은 소각된다
        got = ext_b * x
        units = ext_a + got
        per = np.divide(VA * (1 - ua[b]) + VB * (1 - ub[a]), units.sum(0), out=np.zeros(self.N), where=units.sum(0) > 1e-12)
        side_a, side_b = ext_a * (per - VA) * ok, (got * per - ext_b * VB) * ok
        over_b = act.price_ratio > 1
        win, lose = (side_b, -side_a) if over_b else (side_a, -side_b)
        win, lose = np.maximum(win, 0), np.maximum(lose, 0)
        total = lose.sum(0)
        amt = win[:, None] * np.divide(lose, total, out=np.zeros_like(lose), where=total > 1)[None]
        amt[np.arange(self.E), np.arange(self.E)] = 0                    # 자기 증여분은 뺀다. VERIFY: 양쪽 주주 구성이 같을 때 서로의 이익을 상계하는지(현재는 상계하지 않음)
        worth = (got if over_b else ext_a) * per
        holding = ub if over_b else ua
        taxed = (amt.sum(1) >= np.minimum(worth * rg["ratio"], rg["amount"])) & (holding >= rg["min_holding"])
        old_basis, new_acq = ext_b * self.basis[qb], np.divide(
            ext_a * self.acq[qa] + got * self.acq[qb], units, out=np.zeros_like(units), where=units > 1e-12)
        value_b = got * per

        # 피합병법인 단계 과세
        gains = {k: np.maximum(self.units[k, b] * ((self.tv(k) if k < self.nk else self._share_value(self.nm + k - self.nk)) - self.basis[k, b]), 0)
                 for k in range(self.A) if self.units[k, b].any() and k != qa}
        z = np.zeros(self.N)
        ctax = self._corp_tax(b, np.maximum(sum(gains.values(), z) - self.nol[b], 0))
        ctax = ctax + sum((g for k, g in gains.items() if k < self.nk and self.nbl[k]), z) * self.p["non_business_land"]["corporate_surcharge"] * 1.1
        ctax = ctax * ok * ~qual
        land = sum((self.units[k, b] * self.tv(k) for k in range(self.nk) if self.re[k]), z) * ok
        rate = self.p["merger_acquisition"]
        acq = land * np.where(qual, rate["qualified"], rate["general"])
        # 비적격이면 취득일이 새로 시작하고 장부가액이 시가로 올라간다
        for k in range(self.A):
            if k in (qa, qb) or not self.units[k, b].any():
                continue
            v = self.tv(k) if k < self.nk else self._share_value(self.nm + k - self.nk)
            self._shift_debt(k, b, a, self.loan[k, b] * ok, self.dep[k, b] * ok)
            self._move(k, b, a, self.units[k, b] * ok, np.where(qual, self.basis[k, b], v), np.where(qual, self.acq[k, b], self.t))
        self.cash[a] += self.cash[b] * ok
        self.cash[b] *= ~ok
        self.due[a] += self.due[b] * ok
        self.due[b] *= ~ok
        for i in range(self.E):                                          # 승계한 차입금의 이자율. 둘 다 있으면 낮은 쪽(증여의제에 보수적)
            if (self.il[i, b] * ok).any():
                self.ilr[i, a] = min(self.ilr[i, a], self.ilr[i, b]) if self.il[i, a].any() else self.ilr[i, b]
        self.il[:, a] += self.il[:, b] * ok
        self.il[:, b] *= ~ok
        self.il[a] += self.il[b] * ok
        self.il[b] *= ~ok
        self.il[a, a] = 0
        self.earn[a] += self.earn[b] * ok
        self.paid_in[a] += self.paid_in[b] * ok
        gain, gtax = self._capital_gifts(amt, taxed)
        self._rescale(qa, units, ext_a * self.basis[qa] + np.where(qual, old_basis, value_b) + gain, new_acq, ok)
        self.units[qa, b] *= ~ok
        self.units[qb] *= ~ok
        self.alive[b] &= ~ok
        self._pay_tax(a, "corporate", ctax)
        self._pay_tax(a, "acquisition", acq)
        self._pay_tax(a, "registration", self.paid_in[b] * ok * self.p["capital_registration"]["rate"])
        self._spend(a, self.a.merger_cost * ok)
        income = np.zeros(self.N)
        for e in range(self.E):
            d = (value_b[e] - old_basis[e]) * ok * ~qual
            if (d > 1).any():
                income = income + self._deemed_dividend(e, d, tax.dividend_exclusion(ub[e], self.p))
        self._record("merge", b, a, qb, ok, market_value=VB, tax_value=VB, price=x, benefit=amt.sum((0, 1)), gift_tax=gtax.sum(0),
                     cgt=ctax, acquisition_tax=acq, income_tax=income, qualified=qual.astype(float))
        return ok
