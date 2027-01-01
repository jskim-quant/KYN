"""현실에서 할 수 있는 거래만 추천하는지: 남에게는 통째로만 팔고, 가족에게 팔 때는 사는 사람의 돈을 따진다."""
import pytest

from app.succession.demo import EOK, demo_corporate_family, demo_family
from app.succession.model import Action, Family, Plan
from app.succession.optimize import whole_sale
from app.succession.service import AnalyzeRequest, analyze
from app.succession.substance import check_plan

from test_simulate import flat, sim

sell = lambda who, asset, f=1.0, y=0: Action(kind="sell", year=y, source=who, asset_id=asset, fraction=f)
codes = lambda fam, *acts: {f.code for f in check_plan(fam, Plan(id="x", name="x", actions=list(acts))) if f.level == "reject"}


def test_partial_sale_to_stranger_is_rejected():
    fam = demo_family()
    assert "PARTIAL_SALE" in codes(fam, sell("GF", "LAND", .15))
    assert "PARTIAL_SALE" not in codes(fam, sell("GF", "LAND"))


def test_co_owners_must_sell_together():
    fam = demo_family()
    assert "PARTIAL_SALE" in codes(fam, sell("GF", "BLDG"))
    assert "PARTIAL_SALE" not in codes(fam, *whole_sale(next(a for a in fam.assets if a.id == "BLDG")))


def test_sale_after_gift_needs_the_donee():
    fam = demo_family()
    gift = Action(kind="gift_asset", year=0, source="GF", target="P1", asset_id="LAND", fraction=.2)
    assert "PARTIAL_SALE" in codes(fam, gift, sell("GF", "LAND", y=5))
    assert "PARTIAL_SALE" not in codes(fam, gift, sell("GF", "LAND", y=5), sell("P1", "LAND", y=5))


@pytest.mark.parametrize("fam", [demo_family(), demo_corporate_family()])
def test_no_recommended_plan_sells_a_slice(fam):
    r = analyze(AnalyzeRequest(family=fam, paths=300, depth="quick"))
    estate = {a.id for a in fam.assets if a.is_real_estate}
    for p in r["plans"]:
        if p["status"] == "rejected" or p["id"] not in r["detail"]:
            continue
        sold = {}
        for t in r["detail"][p["id"]]["transactions"]:
            if t["kind"] == "sell" and t["asset"] in estate:
                sold[t["asset"], t["year"]] = sold.get((t["asset"], t["year"]), 0) + t["fraction"]
        early = {k: v for k, v in sold.items() if k[1] == fam.assumptions.base_year}
        assert all(v > .99 for v in early.values()), (p["name"], early)
    assert not any("절반" in p["name"] or "일부 매각" in p["name"] for p in r["plans"])


def test_family_sale_funding_by_hand():
    """토지 6억(20%): 취득세 4.6% 2,760만원, 담보 한도 40%인 2.4억 대출, 나머지는 현금과 아버지에게 진 빚."""
    r = sim(Family.model_validate(flat()), 4).run(Plan(id="x", name="x", actions=[
        Action(kind="related_sale", year=0, source="GF", target="P1", asset_id="LAND", fraction=.2, vendor_loan=True, bank_loan=6 * EOK)]))
    t = next(x for x in r.log if x["kind"] == "related_sale")
    assert t["price"] == pytest.approx(6 * EOK)
    assert t["bank_loan"] == pytest.approx(2.4 * EOK)
    assert t["acquisition_tax"] == pytest.approx(6 * EOK * .046)
    assert t["cash"] + t["family_loan"] == pytest.approx(t["price"])
    assert t["cash"] == pytest.approx(2.4 * EOK + .6 * EOK - 6 * EOK * .046)
