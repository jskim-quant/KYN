"""합성 가족 사례. 실제 인물·자산과 무관하고, 상승률은 전망이 아니라 비교용 입력값이다."""
from __future__ import annotations

from .model import Family

EOK = 100_000_000
GROWTH = {"conservative": 0.03, "base": 0.05, "aggressive": 0.08}


def demo_family(growth: str = "base", building_loan: int = 5 * EOK) -> Family:
    g = GROWTH[growth]
    return Family.model_validate({
        "name": "합성 가족 (데모)", "synthetic": True,
        "members": [
            {"id": "GF", "name": "조부", "birth_year": 1945, "sex": "M", "spouse_id": "GM",
             "cash": int(1.5 * EOK), "net_income": 12_000_000, "living_expense": 24_000_000},
            {"id": "GM", "name": "조모", "birth_year": 1949, "sex": "F", "spouse_id": "GF",
             "cash": int(.5 * EOK), "net_income": 6_000_000, "living_expense": 18_000_000},
            {"id": "P1", "name": "부", "birth_year": 1972, "sex": "M", "spouse_id": "P2", "parent_ids": ["GF", "GM"],
             "cash": int(.6 * EOK), "net_income": 72_000_000, "taxable_income": 70_000_000,
             "living_expense": 54_000_000},
            {"id": "P2", "name": "모", "birth_year": 1974, "sex": "F", "spouse_id": "P1",
             "cash": int(.2 * EOK), "net_income": 36_000_000, "taxable_income": 28_000_000,
             "living_expense": 24_000_000},
            {"id": "C1", "name": "손자1", "birth_year": 2000, "sex": "M", "parent_ids": ["P1", "P2"],
             "cash": int(.1 * EOK), "net_income": 33_000_000, "taxable_income": 24_000_000,
             "living_expense": 24_000_000},
            {"id": "C2", "name": "손자2", "birth_year": 2004, "sex": "F", "parent_ids": ["P1", "P2"],
             "cash": int(.1 * EOK), "net_income": 12_000_000, "living_expense": 12_000_000},
        ],
        "assets": [
            {"id": "LAND", "name": "토지", "kind": "land", "market_value": 30 * EOK, "tax_value": 30 * EOK,
             "non_business_land": True, "annual_holding_tax": 9_000_000, "forced_sale_discount": .20,
             "holdings": [{"owner_id": "GF", "share": 1, "acquisition_cost": 6 * EOK, "acquisition_year": 1998}],
             "price": {"kind": "jump", "mu": g, "sigma": .10, "mu_se": .01, "jump_intensity": .05,
                       "jump_mean": -.10, "jump_sd": .15}},
            {"id": "BLDG", "name": "상가건물", "kind": "commercial", "market_value": 25 * EOK, "tax_value": 25 * EOK,
             "annual_rent": 95_000_000, "annual_expense": 12_000_000, "annual_holding_tax": 7_000_000,
             "holdings": [
                 {"owner_id": "GF", "share": .5, "acquisition_cost": 5 * EOK, "acquisition_year": 2005,
                  "loan": building_loan // 2, "deposit": EOK // 2},
                 {"owner_id": "GM", "share": .5, "acquisition_cost": 5 * EOK, "acquisition_year": 2005,
                  "loan": building_loan - building_loan // 2, "deposit": EOK // 2}],
             "price": {"kind": "gbm", "mu": max(g - .01, .02), "sigma": .09, "mu_se": .008}},
        ],
    })


def demo_corporate_family() -> Family:
    """법인 두 개를 가진 합성 가족. 제조회사와 부동산 임대회사의 증자·합병·지주회사 전환을 시험한다."""
    return Family.model_validate({
        "name": "합성 기업가 가족 (데모)", "synthetic": True,
        "members": [
            {"id": "F", "name": "부", "birth_year": 1956, "sex": "M", "spouse_id": "M", "cash": 8 * EOK,
             "net_income": 60_000_000, "taxable_income": 60_000_000, "living_expense": 48_000_000},
            {"id": "M", "name": "모", "birth_year": 1959, "sex": "F", "spouse_id": "F", "cash": 3 * EOK,
             "net_income": 24_000_000, "taxable_income": 18_000_000, "living_expense": 24_000_000},
            {"id": "K1", "name": "자녀1", "birth_year": 1986, "sex": "M", "parent_ids": ["F", "M"], "cash": 3 * EOK,
             "net_income": 70_000_000, "taxable_income": 65_000_000, "living_expense": 45_000_000},
            {"id": "K2", "name": "자녀2", "birth_year": 1989, "sex": "F", "parent_ids": ["F", "M"], "cash": 2 * EOK,
             "net_income": 55_000_000, "taxable_income": 48_000_000, "living_expense": 40_000_000},
        ],
        "corporations": [
            {"id": "OP", "name": "합성정밀", "founded_year": 2004, "cash": 6 * EOK, "paid_in": 100_000_000,
             "past_net_income": [int(3.2 * EOK), 3 * EOK, int(2.8 * EOK)], "small_family": False,
             "shareholders": [{"owner_id": "F", "share": .8, "acquisition_cost": 80_000_000, "acquisition_year": 2004},
                              {"owner_id": "K1", "share": .2, "acquisition_cost": 20_000_000, "acquisition_year": 2004}]},
            {"id": "RE", "name": "합성빌딩", "founded_year": 2012, "cash": 2 * EOK, "paid_in": 100_000_000,
             "past_net_income": [60_000_000, 58_000_000, 55_000_000],
             "shareholders": [{"owner_id": "F", "share": .5, "acquisition_cost": 50_000_000, "acquisition_year": 2012},
                              {"owner_id": "K1", "share": .25, "acquisition_cost": 25_000_000, "acquisition_year": 2012},
                              {"owner_id": "K2", "share": .25, "acquisition_cost": 25_000_000, "acquisition_year": 2012}]},
        ],
        "assets": [
            {"id": "BIZ", "name": "정밀부품 사업", "kind": "business", "market_value": 35 * EOK, "tax_value": 22 * EOK,
             "annual_rent": 4 * EOK, "holdings": [{"owner_id": "OP", "share": 1, "acquisition_cost": 22 * EOK, "acquisition_year": 2004}],
             "price": {"kind": "gbm", "mu": .02, "sigma": .20, "mu_se": .01}},
            {"id": "BLD", "name": "임대빌딩", "kind": "commercial", "market_value": 40 * EOK, "tax_value": 40 * EOK,
             "annual_rent": 180_000_000, "annual_expense": 20_000_000, "annual_holding_tax": 15_000_000, "loan_rate": .045,
             "holdings": [{"owner_id": "RE", "share": 1, "acquisition_cost": 22 * EOK, "acquisition_year": 2012,
                           "loan": 12 * EOK, "deposit": 2 * EOK}],
             "price": {"kind": "gbm", "mu": .035, "sigma": .09, "mu_se": .008}},
            {"id": "SHOP", "name": "상가점포", "kind": "commercial", "market_value": 12 * EOK, "tax_value": 12 * EOK,
             "annual_rent": 48_000_000, "annual_expense": 6_000_000, "annual_holding_tax": 3_500_000,
             "holdings": [{"owner_id": "F", "share": 1, "acquisition_cost": 5 * EOK, "acquisition_year": 2008}],
             "price": {"kind": "gbm", "mu": .03, "sigma": .09, "mu_se": .008}},
        ],
    })
