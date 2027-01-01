"""화면에 보여 주는 확률·최적화 요약이 실제 계산과 같은지."""
import numpy as np
import pytest

from app.succession import explain
from app.succession.demo import demo_family
from app.succession.model import Plan
from app.succession.optimize import Optimizer, Settings
from app.succession.service import AnalyzeRequest, analyze


@pytest.fixture(scope="module")
def out():
    return analyze(AnalyzeRequest(family=demo_family(), paths=600, depth="quick"))


def test_histogram_is_a_distribution_and_matches_mean(out):
    b = np.array(out["model"]["bins"])
    for p in out["plans"]:
        if p["status"] != "rejected":
            h = np.array(out["detail"][p["id"]]["hist"])
            assert h.sum() == pytest.approx(1)
            assert (h * (b[1:] + b[:-1]) / 2).sum() == pytest.approx(p["metrics"]["wealth_mean"], rel=.05)


def test_convergence_ends_at_reported_mean_and_error(out):
    p = next(p for p in out["plans"] if p["status"] == "beneficial")
    c = out["detail"][p["id"]]["convergence"][-1]
    assert c["paths"] == 600
    assert c["mean"] == pytest.approx(p["metrics"]["wealth_vs_hold"])
    assert (c["hi"] - c["lo"]) / 3.92 == pytest.approx(p["metrics"]["wealth_vs_hold_se"], rel=.02)


def test_market_view_uses_the_same_paths(out):
    m = out["model"]
    assert [a["id"] for a in m["assets"]] == ["LAND", "BLDG", "PF"]
    assert len(m["correlation"]) == 4 and len(m["assets"][0]["samples"]) == explain.SAMPLES
    assert all(a["p5"][0] == a["p50"][0] == 1 for a in m["assets"])
    for x in m["survival"]:
        assert x["p"][0] == 1 and all(a >= b for a, b in zip(x["p"], x["p"][1:]))
    assert m["trace"][0]["tried"] > m["trace"][0]["passed"] > 0


def test_refinement_never_returns_something_worse():
    o = Optimizer(demo_family(), settings=Settings(paths=400, search_paths=200, beam=4, depth=2, pool=10))
    small = o._simulate(Plan(id="B", name="B"), o.search_mk)
    o.base = {}
    from app.succession.optimize import generate_atoms, order
    found = [x for a in generate_atoms(o.fam) if (x := o._score(Plan(id="s", name="s", actions=order(a)), small))]
    start = max(found, key=lambda x: x["utility"])
    end = o.refine(start, small, lambda x: x["utility"], budget=16)
    assert end["utility"] >= start["utility"] and end["funded"]


def test_selling_investments_is_not_a_shortage():
    """금융자산이 넉넉한 가족은 상속세를 투자금에서 내므로 부족으로 세지 않는다."""
    from app.succession.model import Family
    d = demo_family(building_loan=0).model_dump(mode="json")
    d["assets"].append({"id": "FUND", "name": "펀드", "kind": "financial", "market_value": 60_0000_0000,
                        "holdings": [{"owner_id": "GF", "share": 1, "acquisition_cost": 60_0000_0000, "acquisition_year": 2020}]})
    o = Optimizer(Family.model_validate(d), settings=Settings(paths=400, search_paths=200))
    r = o._simulate(Plan(id="B", name="B"), o.mk)
    base = Optimizer(demo_family(), settings=Settings(paths=400, search_paths=200))
    b = base._simulate(Plan(id="B", name="B"), base.mk)
    assert r.shortfall.mean() < b.shortfall.mean() / 3 and r.forced_sale.mean() < b.forced_sale.mean() / 3
