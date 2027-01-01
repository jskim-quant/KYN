"""현황의 전망: 현금흐름표가 맞아떨어지는지, 개발계획이 가격에만 들어가는지."""
from datetime import date

import numpy as np
import pytest

from app.succession.demo import EOK, demo_corporate_family, demo_family
from app.succession.model import Family
from app.succession.rulebook import RuleBook
from app.succession.service import input_warnings, projection
from app.succession.simulate import build_market

RB = RuleBook(date(2026, 12, 27))


@pytest.mark.parametrize("fam", [demo_family(), demo_corporate_family()])
def test_cash_flow_statement_balances(fam):
    p = projection(fam, RB, 200)
    assert len(p["flows"]) >= 20 and len(p["fan"]) == len(p["flows"]) + 1
    last = None
    for f in p["flows"]:
        total = np.array(f["opening"]) + sum(np.array(v) for v in f["items"].values())
        assert np.allclose(total, f["closing"], atol=5)
        assert last is None or np.allclose(last, f["opening"], atol=5)
        last = f["closing"]


def test_first_year_items_match_inputs():
    fam = demo_family()
    p = projection(fam, RB, 200)
    i, first = p["ids"].index("P1"), p["flows"][0]["items"]
    assert first["salary"][i] == pytest.approx(72_000_000 * 1.02, rel=.02)
    assert first["living"][i] == pytest.approx(-54_000_000 * 1.02, rel=.02)
    gf = p["ids"].index("GF")
    assert first["rent"][gf] == pytest.approx((95_000_000 - 12_000_000) / 2 * 1.02)
    # 거래가 없는 첫해에 자산 매매·상속으로 옮긴 돈은 가족 전체로는 거의 없다 (급매가 난 경우만)
    assert abs(sum(first["moved"])) < .2 * EOK


def test_development_moves_only_that_asset_from_that_year():
    d = demo_family().model_dump(mode="json")
    a = next(x for x in d["assets"] if x["id"] == "LAND")
    a["development"] = {"year": d["assumptions"]["base_year"] + 5, "uplift": .5, "probability": 1}
    base, dev = build_market(demo_family(), 100, 3), build_market(Family.model_validate(d), 100, 3)
    assert np.allclose(base.index[0, :5], dev.index[0, :5])
    assert np.allclose(base.index[0, 5:] * 1.5, dev.index[0, 5:])
    assert np.allclose(base.index[1:], dev.index[1:])


def test_appraisal_is_never_used_as_tax_value():
    d = demo_family().model_dump(mode="json")
    a = next(x for x in d["assets"] if x["id"] == "LAND")
    a.update(tax_value=None, appraisal_value=20 * EOK, official_price=15 * EOK)
    fam = Family.model_validate(d)
    assert next(x for x in fam.assets if x.id == "LAND").tax_value is None
    assert any("쓰지 않았다" in w for w in input_warnings(fam))
