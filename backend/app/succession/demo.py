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
