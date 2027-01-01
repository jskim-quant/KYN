from datetime import date

import numpy as np
import pytest

from app.succession import tax
from app.succession.rulebook import RuleBook

E8 = 1e8
RB = RuleBook(date(2026, 12, 27))
P26 = RB.params(date(2026, 12, 31))
P28 = RB.params(date(2028, 6, 30))


@pytest.mark.parametrize("base,expected", [
    (0, 0), (1, .1), (1.5, .2), (5, .9), (5.1, .93), (10, 2.4), (30, 10.4), (50, 20.4)])
def test_estate_gift_brackets_at_boundaries(base, expected):
    assert tax.estate_gift_tax(base * E8, P26) == pytest.approx(expected * E8)


@pytest.mark.parametrize("base,ded,rate", [
    (4e8, 25_940_000, .40), (8e8, 35_940_000, .42), (12e8, 65_940_000, .45)])
def test_income_tax_matches_published_quick_deduction(base, ded, rate):
    assert tax.income_tax(base, P26) == pytest.approx((base * rate - ded) * 1.1)


def test_non_business_land_reform_matches_published_example():
    """20년 보유, 차익 10억: 2027년까지 약 3.59억, 2028년부터 약 6.41억 (외부 공개 사례)."""
    before = tax.capital_gains_tax(10 * E8, 20, P26, land_non_business=True)
    after = tax.capital_gains_tax(10 * E8, 20, P28, land_non_business=True)
    assert before == pytest.approx(3.59 * E8, rel=.003)
    assert after == pytest.approx(6.41 * E8, rel=.003)


def test_law_boundary_and_modes():
    on = lambda rb, d: rb.params(d)["non_business_land"]["surcharge"]
    assert on(RB, date(2027, 12, 31)) == .10
    assert on(RB, date(2028, 1, 1)) == .20
    assert on(RuleBook(date(2026, 12, 27), "current"), date(2030, 1, 1)) == .10
    hyp = RuleBook(date(2026, 12, 27), "hypothetical", {"inh_gift_brackets": {"rate": [.1, .2, .3, .4, .4]}})
    assert tax.estate_gift_tax(50 * E8, hyp.params(date(2027, 1, 1))) == pytest.approx(18.4 * E8)


def test_long_term_deduction_is_two_percent_per_year():
    g = 10 * E8
    t9 = tax.capital_gains_tax(g, 9, P26, land_non_business=False)
    assert t9 == pytest.approx(tax.income_tax(g * .82 - 2.5e6, P26))
    t2 = tax.capital_gains_tax(g, 2.9, P26, land_non_business=False)
    assert t2 == pytest.approx(tax.income_tax(g - 2.5e6, P26))


def test_corporate_tax_published_example():
    assert tax.corporate_tax(10 * E8, P26, small_family=False) == pytest.approx(1.98 * E8)
    assert tax.corporate_tax(1 * E8, P26, small_family=True) == pytest.approx(.22 * E8)


def test_low_price_example():
    """시가 10억을 5억에 양수: 이익 = 5억 - min(3억, 3억) = 2억."""
    assert tax.deemed_low_price_gift(10 * E8, 5 * E8, P26) == pytest.approx(2 * E8)
    assert tax.deemed_low_price_gift(5 * E8, 3 * E8, P26) == pytest.approx(.5 * E8)
    assert tax.deemed_low_price_gift(10 * E8, 7.1 * E8, P26) == 0
    assert bool(tax.is_unfair_price(10 * E8, 9.5 * E8, P26))
    assert not bool(tax.is_unfair_price(10 * E8, 9.6 * E8, P26))


def _inh(**kw):
    base = dict(net_estate=0., prior_all=0., prior_heirs=0., prior_base=0., prior_tax=0.,
                spouse_alive=False, spouse_received=0., spouse_legal=0., spouse_prior_base=0.,
                n_children=1, minor_years=0, n_elderly=0, has_descendant=True, fin_assets=0., p=P26)
    base.update(kw)
    p = base.pop("p")
    return {k: float(v[0]) for k, v in
            tax.inheritance_tax(**{k: np.array([v]) for k, v in base.items()}, p=p).items()}


def test_spouse_deduction_published_example():
    """상속재산 40억, 배우자+자녀 1명, 배우자가 전부 상속해도 한도는 24억."""
    r = _inh(net_estate=40 * E8, spouse_alive=True, spouse_received=40 * E8, spouse_legal=.6)
    assert r["spouse_deduction"] == pytest.approx(24 * E8)
    assert r["tax_base"] == pytest.approx(11 * E8)


def test_spouse_minimum_and_sole_spouse():
    r = _inh(net_estate=10 * E8, spouse_alive=True, spouse_legal=.6)
    assert r["tax"] == 0
    r = _inh(net_estate=20 * E8, spouse_alive=True, spouse_received=20 * E8, spouse_legal=1.,
             has_descendant=False, n_children=0)
    assert r["base_deduction"] == pytest.approx(2 * E8)


def test_deduction_cap_shrinks_with_prior_gifts():
    """사전증여가 공제 종합한도를 깎는다: 상속재산 2억 + 사전증여 과세표준 9.5억."""
    r = _inh(net_estate=2 * E8, prior_all=10 * E8, prior_heirs=10 * E8, prior_base=9.5 * E8, prior_tax=2.25 * E8)
    assert r["deduction_cap"] == pytest.approx(2.5 * E8)
    assert r["tax_base"] == pytest.approx(9.5 * E8)
    assert r["tax"] == pytest.approx(0, abs=1)


def test_no_rule_claims_official_verification_without_reviewer():
    for r in RB.rules:
        if r.validation_status == "official_verified":
            assert r.reviewer and r.source_url and "law.go.kr" in r.source_url
