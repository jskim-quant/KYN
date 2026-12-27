"""누진세 회귀 테스트. 2026-12-27 이전 엔진은 누적세액을 누진공제액처럼 빼서 고액 구간 세금을 과소계산했다."""
from datetime import date

import pytest

from app.engines.rules.capital_gains_tax import CGTInput, compute_cgt
from app.engines.rules.gift_tax import GiftTaxInput, compute_gift_tax
from app.succession import tax as v3
from app.succession.rulebook import RuleBook

D = date(2026, 12, 27)
P = RuleBook(D).params(D)


@pytest.mark.parametrize("base,expected", [(1, .1), (5, .9), (10, 2.4), (30, 10.4), (50, 20.4)])
def test_gift_tax_table(base, expected):
    r = compute_gift_tax(GiftTaxInput(gift_amount=base + .5, relation="자녀", as_of=D))
    assert r.tax_before_surcharge == pytest.approx(expected)
    assert r.tax_before_surcharge * 1e8 == pytest.approx(float(v3.estate_gift_tax(base * 1e8, P)))


@pytest.mark.parametrize("value,year", [(6, 2018), (12, 2016), (20, 2005), (60, 2005)])
def test_cgt_matches_v3_engine(value, year):
    r = compute_cgt(CGTInput(current_value=value, acquisition_cost=5, acquisition_date=date(year, 1, 1), asset_type="상업용부동산", as_of=D))
    ours = float(v3.capital_gains_tax((value - 5) * 1e8, r.holding_years, P, land_non_business=False))
    assert r.total_tax * 1e8 == pytest.approx(ours)


def test_long_term_deduction_between_table_steps():
    r = compute_cgt(CGTInput(current_value=10, acquisition_cost=5, acquisition_date=date(2018, 1, 1), asset_type="토지", as_of=D))
    assert r.holding_years == 8 and r.long_term_holding_deduction_rate == pytest.approx(.16)
