"""Family Workspace 입력 모델. 금액은 모두 원 단위 정수다."""
from __future__ import annotations

from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Member(Strict):
    id: str
    name: str
    birth_year: int = Field(ge=1900, le=2100)
    sex: Literal["M", "F"]
    spouse_id: Optional[str] = None
    parent_ids: list[str] = []
    tax_residency: str = "KR"
    nationality: str = "KR"
    cash: int = Field(0, ge=0)
    net_income: int = Field(0, ge=0, description="세후 연 현금소득")
    taxable_income: int = Field(0, ge=0, description="임대·금융소득을 뺀 종합소득 과세표준")
    living_expense: int = Field(0, ge=0)
    marriage_year: Optional[int] = None


class PriceModel(Strict):
    kind: Literal["gbm", "jump", "mean_reverting"] = "gbm"
    mu: float = Field(0.03, ge=-0.5, le=0.5, description="실제확률측도 연 기대성장률(산술)")
    sigma: float = Field(0.10, ge=0, le=1.0)
    mu_se: float = Field(0.0, ge=0, le=0.2, description="기대성장률 추정오차(모수 불확실성)")
    jump_intensity: float = Field(0.0, ge=0, le=5)
    jump_mean: float = Field(0.0, ge=-2, le=2)
    jump_sd: float = Field(0.0, ge=0, le=2)
    kappa: float = Field(0.2, ge=0, le=5)


class AssetKind(str, Enum):
    LAND = "land"
    COMMERCIAL = "commercial"
    HOME = "home"
    FINANCIAL = "financial"


REAL_ESTATE = {AssetKind.LAND, AssetKind.COMMERCIAL, AssetKind.HOME}


class Holding(Strict):
    owner_id: str
    share: float = Field(gt=0, le=1)
    acquisition_cost: int = Field(ge=0, description="해당 지분의 취득가액")
    acquisition_year: int = Field(ge=1900, le=2100)
    loan: int = Field(0, ge=0)
    deposit: int = Field(0, ge=0, description="임대보증금")


class Asset(Strict):
    id: str
    name: str
    kind: AssetKind
    market_value: int = Field(gt=0)
    tax_value: Optional[int] = Field(None, gt=0, description="세법상 평가액. 없으면 시가로 계산하고 표시한다")
    holdings: list[Holding] = Field(min_length=1)
    annual_rent: int = Field(0, ge=0)
    annual_expense: int = Field(0, ge=0)
    annual_holding_tax: Optional[int] = Field(None, ge=0, description="None이면 미입력으로 표시한다")
    loan_rate: float = Field(0.045, ge=0, le=0.3)
    selling_cost: float = Field(0.01, ge=0, le=0.2)
    forced_sale_discount: float = Field(0.15, ge=0, le=0.7)
    non_business_land: bool = False
    regulated_area: bool = False
    income_yield: float = Field(0.0, ge=0, le=0.3, description="금융자산 배당·이자 수익률")
    price: PriceModel = PriceModel()
    no_sale: bool = False
    no_transfer: bool = False
    min_hold_until: Optional[int] = None

    @model_validator(mode="after")
    def _shares(self):
        total = sum(h.share for h in self.holdings)
        if abs(total - 1) > 1e-9:
            raise ValueError(f"{self.name}: 지분 합계가 100%가 아니다 ({total:.4f})")
        if len({h.owner_id for h in self.holdings}) != len(self.holdings):
            raise ValueError(f"{self.name}: 같은 소유자가 두 번 등록됐다")
        return self

    @property
    def is_real_estate(self) -> bool:
        return self.kind in REAL_ESTATE


class PriorGift(Strict):
    donor_id: str
    donee_id: str
    year: int
    amount: int = Field(gt=0)


class FamilyLoan(Strict):
    lender_id: str
    borrower_id: str
    principal: int = Field(gt=0)


class Assumptions(Strict):
    base_year: int = 2027
    horizon: int = Field(20, ge=1, le=40)
    discount_rate: float = Field(0.03, ge=0, le=0.2)
    cash_yield: float = Field(0.02, ge=0, le=0.2)
    inflation: float = Field(0.02, ge=0, le=0.2)
    rate_kappa: float = Field(0.3, ge=0, le=5)
    rate_sigma: float = Field(0.008, ge=0, le=0.1)
    correlation: Optional[list[list[float]]] = None
    t_dof: Optional[float] = Field(None, gt=2, description="Student-t copula 자유도")
    mortality: Literal["life_table", "fixed", "stress"] = "life_table"
    fixed_death_year: dict[str, int] = {}
    stress_multiplier: float = Field(2.0, ge=1, le=10)
    portfolio_mu: float = Field(0.055, ge=-0.2, le=0.3)
    portfolio_sigma: float = Field(0.12, ge=0, le=1)
    portfolio_yield: float = Field(0.025, ge=0, le=0.3)
    corp_setup_cost: int = Field(5_000_000, ge=0)
    corp_annual_cost: int = Field(12_000_000, ge=0)
    family_loan_rate: float = Field(0.046, ge=0, le=0.3)
    bridge_ltv: float = Field(0.4, ge=0, le=0.8)
    partial_sale_discount: float = Field(0.10, ge=0, le=0.6, description="부동산 지분·일부만 제3자에게 팔 때의 할인")
    cash_reserve: int = Field(20_000_000, ge=0)
    settle_at_horizon: bool = True


class Family(Strict):
    name: str
    members: list[Member] = Field(min_length=1, max_length=12)
    assets: list[Asset] = Field(max_length=15)
    prior_gifts: list[PriorGift] = Field([], max_length=60)
    family_loans: list[FamilyLoan] = Field([], max_length=20)
    assumptions: Assumptions = Assumptions()
    synthetic: bool = False

    @model_validator(mode="after")
    def _refs(self):
        ids = [m.id for m in self.members]
        if len(set(ids)) != len(ids):
            raise ValueError("구성원 id가 중복됐다")
        known = set(ids)
        refs = [m.spouse_id for m in self.members if m.spouse_id]
        refs += [p for m in self.members for p in m.parent_ids]
        refs += [h.owner_id for a in self.assets for h in a.holdings]
        refs += [x for g in self.prior_gifts for x in (g.donor_id, g.donee_id)]
        refs += [x for l in self.family_loans for x in (l.lender_id, l.borrower_id)]
        refs += list(self.assumptions.fixed_death_year)
        if set(refs) - known:
            raise ValueError(f"등록되지 않은 구성원 참조: {sorted(set(refs) - known)}")
        by = {m.id: m for m in self.members}
        for m in self.members:
            if m.spouse_id and by[m.spouse_id].spouse_id != m.id:
                raise ValueError(f"{m.name}: 배우자 관계가 서로 일치하지 않는다")
            if m.id in self.ancestors(m.id):
                raise ValueError(f"{m.name}: 가족관계가 순환한다")
        return self

    def ancestors(self, mid: str) -> dict[str, int]:
        by, out, frontier, depth = {m.id: m for m in self.members}, {}, [mid], 0
        while frontier and depth < 10:
            depth += 1
            frontier = [p for x in frontier for p in by[x].parent_ids]
            for p in frontier:
                out.setdefault(p, depth)
        return out

    def relation(self, donor: str, donee: str) -> tuple[str, int]:
        """(공제 분류, 세대 차이). 세대 차이는 증여자가 수증자의 직계존속일 때만 양수다."""
        by = {m.id: m for m in self.members}
        if by[donor].spouse_id == donee:
            return "spouse", 0
        up = self.ancestors(donee)
        if donor in up:
            return "lineal_ascendant", up[donor]
        if by[donor].spouse_id in up:
            return "lineal_ascendant", up[by[donor].spouse_id]
        if donee in self.ancestors(donor):
            return "lineal_descendant", 0
        return "other_relative", 0

    def generation(self, mid: str) -> int:
        """0이 가장 어린 세대. 배우자는 같은 세대로 본다."""
        memo: dict[str, int] = {}

        def depth(x: str) -> int:
            if x not in memo:
                kids = [m.id for m in self.members if x in m.parent_ids]
                memo[x] = 1 + max((depth(k) for k in kids), default=-1)
            return memo[x]

        me = next(m for m in self.members if m.id == mid)
        return max(depth(mid), depth(me.spouse_id) if me.spouse_id else 0)


ActionKind = Literal["gift_asset", "gift_cash", "sell", "related_sale", "exchange", "family_loan",
                     "found_corp", "invest", "borrow"]


class Trigger(Strict):
    """그 시점에 관측 가능한 값만 쓰는 조건부 실행 규칙."""
    asset_id: str
    op: Literal["<=", ">="]
    ratio: float = Field(gt=0, description="현재가격 / 기준연도 가격")
    until: int = Field(ge=0, description="이 연차까지 조건을 확인한다")


class Action(Strict):
    kind: ActionKind
    year: int = Field(ge=0, le=40, description="기준연도로부터의 연차")
    source: str
    target: Optional[str] = None
    asset_id: Optional[str] = None
    fraction: float = Field(1.0, gt=0, le=1, description="source가 가진 몫 중 이전 비율")
    amount: int = Field(0, ge=0)
    assume_debt: bool = False
    donor_pays_tax: bool = False
    price_ratio: float = Field(1.0, gt=0, le=2)
    vendor_loan: bool = False
    loan_rate: Optional[float] = Field(None, ge=0, le=.3, description="가족 대여 이자율. None이면 기본 가정")
    other_asset_id: Optional[str] = None
    shares: dict[str, int] = Field({}, description="법인 설립 시 구성원별 출자금")
    trigger: Optional[Trigger] = None


class Plan(Strict):
    id: str
    name: str
    code: str = ""
    actions: list[Action] = []
    spouse_share: Literal["legal", "none", "deduction_max"] = "legal"
    installment: bool = True
    bridge_loan: bool = False
    dividend_payout: float = Field(0.0, ge=0, le=1)
    note: str = ""
