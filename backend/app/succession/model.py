"""Family Workspace 입력 모델. 금액은 모두 원 단위 정수다."""
from __future__ import annotations

from datetime import date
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
    value_se: float = Field(0.0, ge=0, le=0.5, description="지금 가격을 얼마나 잘못 알고 있을 수 있는지(평가 오차, 로그 표준편차)")
    source: str = Field("", max_length=100, description="상승률과 변동성을 추정한 자료")


class Vacancy(Strict):
    """공실률. 지금 값에서 장기 평균으로 돌아가며 흔들린다. 임대수입은 (1 - 공실률)에 비례한다."""
    now: float = Field(ge=0, lt=1)
    mean: float = Field(ge=0, lt=1)
    sd: float = Field(ge=0, le=.3, description="한 해 변동(%p)")
    speed: float = Field(.2, ge=0, le=1)


class AssetKind(str, Enum):
    LAND = "land"
    COMMERCIAL = "commercial"
    HOME = "home"
    FINANCIAL = "financial"
    BUSINESS = "business"


REAL_ESTATE = {AssetKind.LAND, AssetKind.COMMERCIAL, AssetKind.HOME}


class Holding(Strict):
    owner_id: str
    share: float = Field(gt=0, le=1)
    acquisition_cost: int = Field(ge=0, description="해당 지분의 취득가액")
    acquisition_year: int = Field(ge=1900, le=2100)
    loan: int = Field(0, ge=0)
    deposit: int = Field(0, ge=0, description="임대보증금")


class Development(Strict):
    """개발계획. 완료되면 가격이 한 번 오른다는 사용자 가정이며 전망이 아니다."""
    year: int = Field(ge=2000, le=2100, description="완료 예상 연도")
    uplift: float = Field(ge=-.9, le=10, description="완료 때 가격 변화율")
    probability: float = Field(.5, ge=0, le=1, description="예정한 해에 완료될 확률")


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
    region: Optional[str] = Field(None, max_length=10, description="시도. 지역 통계를 찾는 데 쓴다")
    vacancy: Optional[Vacancy] = None
    no_sale: bool = False
    no_transfer: bool = False
    min_hold_until: Optional[int] = None
    resident: bool = Field(True, description="소유자가 사는 집인지. 주택에만 쓴다. 사는 집은 처분 후보에서 뺀다")
    resided_years: int = Field(0, ge=0, le=100, description="지금까지 거주한 햇수. 주택에만 쓴다")
    cohabit_heir: Optional[str] = Field(None, description="이 집에서 부모와 함께 살아 온 무주택 자녀. 동거주택 상속공제")
    cohabit_since: Optional[int] = Field(None, ge=1900, le=2100, description="1세대 1주택으로 함께 살기 시작한 해. 자녀가 미성년이던 기간은 뺀다")
    official_building: Optional[int] = Field(None, gt=0, description="상가·공장 건물의 시가표준액. 토지는 official_price에 적는다")
    land_tax: Optional[Literal["aggregate", "separate", "farm", "other"]] = Field(None, description="재산세 토지 구분. 비우면 상가 부속토지는 별도합산, 비사업용 토지는 종합합산")
    business_use: bool = Field(False, description="법인이 가업에 직접 쓰는 부동산. 가업상속공제의 사업용 자산")
    detail: Optional[str] = Field(None, max_length=30, description="오피스, 채권, 보험 같은 세부 분류. 세금 계산은 kind를 따른다")
    official_price: Optional[int] = Field(None, gt=0, description="공시가격. 기록용이며 세법상 평가액으로 자동 전환하지 않는다")
    appraisal_value: Optional[int] = Field(None, gt=0, description="감정평가액. 기록용")
    valuation_date: Optional[date] = Field(None, description="시장가격을 확인한 날")
    price_source: str = Field("", max_length=100, description="시장가격의 출처")
    development: Optional[Development] = None
    recipients: Optional[list[str]] = Field(None, description="생전에 넘겨받을 수 있는 구성원. None이면 제한 없음, 빈 목록이면 가족에게 넘기지 않음")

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

    @property
    def lived_in(self) -> bool:
        return self.kind == AssetKind.HOME and self.resident

    @property
    def land_class(self) -> str:
        return self.land_tax or ("aggregate" if self.kind == AssetKind.LAND and self.non_business_land else "separate")


class Shareholder(Strict):
    owner_id: str = Field(description="구성원 또는 다른 법인")
    share: float = Field(gt=0, le=1)
    acquisition_cost: int = Field(ge=0)
    acquisition_year: int = Field(ge=1900, le=2100)


class FamilyBusiness(Strict):
    """가업상속공제를 따져 볼 법인. 요건을 갖췄다는 사실은 사용자가 확인한 값이다."""
    founder_id: str = Field(description="경영해 온 부모")
    start_year: int = Field(ge=1900, le=2100, description="계속 경영을 시작한 해")
    heir_id: str = Field(description="가업에 종사하고 주식을 물려받을 상속인")
    heir_since: int = Field(ge=1900, le=2100, description="상속인이 가업에 종사하기 시작한 해")
    qualified: bool = Field(False, description="대상 업종이고 전문기술 심사를 통과할 수 있다고 보는지")


class Corporation(Strict):
    """이미 있는 가족법인. 부동산·사업·금융자산은 assets에서 소유자를 법인 id로 등록한다."""
    id: str = Field(pattern=r"^[A-Za-z0-9_]{1,24}$")
    name: str
    founded_year: int = Field(ge=1900, le=2100)
    shareholders: list[Shareholder] = Field(min_length=1, max_length=12)
    cash: int = Field(0, ge=0)
    paid_in: int = Field(10_000_000, gt=0, description="납입자본금")
    past_net_income: list[int] = Field([0, 0, 0], min_length=3, max_length=3, description="최근 3년 순손익 (직전 연도부터)")
    small_family: bool = Field(True, description="성실신고확인대상 소규모법인(부동산임대·투자 위주)이면 200억원 이하 20%")
    succession: Optional[FamilyBusiness] = None
    sme: bool = Field(True, description="중소기업이면 최대주주 20% 할증을 적용하지 않는다")

    @model_validator(mode="after")
    def _shares(self):
        if abs(sum(h.share for h in self.shareholders) - 1) > 1e-9:
            raise ValueError(f"{self.name}: 지분 합계가 100%가 아니다")
        if len({h.owner_id for h in self.shareholders}) != len(self.shareholders):
            raise ValueError(f"{self.name}: 같은 주주가 두 번 등록됐다")
        return self


class PriorGift(Strict):
    donor_id: str
    donee_id: str
    year: int
    amount: int = Field(gt=0)


class FamilyLoan(Strict):
    lender_id: str
    borrower_id: str
    principal: int = Field(gt=0)


class MacroFactors(Strict):
    """자산이 땅값·주가·금리 요인을 거쳐 함께 움직인다고 보는 모형. 요인끼리의 상관은 자료에서, 몫은 가정에서 온다."""
    land_stock: float = Field(ge=-1, le=1)
    land_rate: float = Field(ge=-1, le=1)
    stock_rate: float = Field(ge=-1, le=1)
    land_share: float = Field(.6, ge=0, le=1, description="부동산 변동 중 땅값 요인이 설명하는 비율")
    stock_share: float = Field(.7, ge=0, le=1, description="금융자산·사업 변동 중 주가 요인이 설명하는 비율")

    @model_validator(mode="after")
    def _psd(self):
        a, b, c = self.land_stock, self.land_rate, self.stock_rate
        if 1 + 2 * a * b * c - a * a - b * b - c * c < -1e-9:
            raise ValueError("요인 상관이 서로 모순된다(양의 준정부호가 아니다)")
        return self


class Credit(Strict):
    """은행 심사. 담보 한도는 빌릴 수 있는 돈의 상한일 뿐이고, 임대수입과 소득으로 이자를 감당해야 승인된다."""
    ltv: float = Field(.6, ge=0, le=.8, description="감정가 대비 최대 대출")
    rti: float = Field(1.5, ge=1, le=5, description="임대수입 / 이자의 최소 배율")
    dsr: float = Field(.4, gt=0, le=1, description="소득 대비 연 원리금 상환의 최대 비율")
    stress_rate: float = Field(.015, ge=0, le=.1, description="심사 때 더하는 금리")
    haircut: float = Field(.10, ge=0, le=.5, description="감정가가 시장가격보다 낮게 나오는 평균 폭")
    haircut_sd: float = Field(.05, ge=0, le=.3)
    refusal: float = Field(.10, ge=0, le=1, description="조건을 갖췄는데도 거절될 확률. 자료가 없어 보수적으로 정한 가정")
    renewal_refusal: float = Field(.03, ge=0, le=1, description="만기 때 연장이 거절될 확률. 가정")
    term: int = Field(3, ge=1, le=30, description="만기. 만기마다 다시 심사하고 한도를 넘는 돈은 갚아야 한다")


class Assumptions(Strict):
    base_year: int = 2027
    horizon: int = Field(20, ge=1, le=40)
    discount_rate: float = Field(0.03, ge=0, le=0.2)
    cash_yield: float = Field(0.02, ge=0, le=0.2)
    inflation: float = Field(0.02, ge=0, le=0.2)
    rate_kappa: float = Field(0.3, ge=0, le=5)
    rate_sigma: float = Field(0.008, ge=0, le=0.1)
    rate_model: Literal["ou", "cir"] = Field("ou", description="ou는 금리 변화, cir은 0 아래로 내려가지 않는 금리 수준을 모형화한다. cir의 rate_sigma는 dr = k(θ-r)dt + σ√r dW의 σ")
    rate_now: float = Field(0.03, ge=0, le=0.3, description="cir의 지금 금리")
    rate_mean: float = Field(0.03, gt=0, le=0.3, description="cir의 장기 평균 금리")
    macro: Optional[MacroFactors] = None
    credit: Optional[Credit] = Field(None, description="None이면 담보 한도까지 모두 빌릴 수 있다고 본다")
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
    capital_change_cost: int = Field(3_000_000, ge=0, description="증자·감자 1회 비용 (평가·등기·자문)")
    merger_cost: int = Field(30_000_000, ge=0, description="합병 1회 비용 (평가·공고·등기·자문)")
    family_loan_rate: float = Field(0.046, ge=0, le=0.3)
    bridge_ltv: float = Field(0.4, ge=0, le=0.8)
    partial_sale_discount: float = Field(0.10, ge=0, le=0.6, description="부동산 지분·일부만 제3자에게 팔 때의 할인")
    cash_reserve: int = Field(20_000_000, ge=0)
    settle_at_horizon: bool = True


def equity(corp_id: str) -> str:
    """법인 지분을 가리키는 자산 id."""
    return f"{corp_id}_EQ"


class Family(Strict):
    name: str
    members: list[Member] = Field(min_length=1, max_length=12)
    assets: list[Asset] = Field(max_length=15)
    corporations: list[Corporation] = Field([], max_length=6)
    prior_gifts: list[PriorGift] = Field([], max_length=60)
    family_loans: list[FamilyLoan] = Field([], max_length=20)
    assumptions: Assumptions = Assumptions()
    synthetic: bool = False

    @model_validator(mode="after")
    def _refs(self):
        ids = [m.id for m in self.members]
        if len(set(ids)) != len(ids):
            raise ValueError("구성원 id가 중복됐다")
        cids = [c.id for c in self.corporations]
        aids = [a.id for a in self.assets]
        every = ids + cids + aids + [equity(c) for c in cids]
        if len(set(every)) != len(every) or {"PF", "FC", "FC_EQ"} & set(ids + aids + cids):
            raise ValueError("구성원·법인·자산 id가 겹치거나 예약어(PF, FC)를 썼다")
        known, corps = set(ids), set(cids)
        refs = [m.spouse_id for m in self.members if m.spouse_id]
        refs += [p for m in self.members for p in m.parent_ids]
        refs += [x for g in self.prior_gifts for x in (g.donor_id, g.donee_id)]
        refs += [x for l in self.family_loans for x in (l.lender_id,)]
        refs += list(self.assumptions.fixed_death_year)
        refs += [x for c in self.corporations if c.succession for x in (c.succession.founder_id, c.succession.heir_id)]
        refs += [a.cohabit_heir for a in self.assets if a.cohabit_heir]
        if set(refs) - known:
            raise ValueError(f"등록되지 않은 구성원 참조: {sorted(set(refs) - known)}")
        refs = [h.owner_id for a in self.assets for h in a.holdings] + [l.borrower_id for l in self.family_loans]
        refs += [h.owner_id for c in self.corporations for h in c.shareholders]
        refs += [r for a in self.assets for r in a.recipients or []]
        if set(refs) - known - corps:
            raise ValueError(f"등록되지 않은 구성원·법인 참조: {sorted(set(refs) - known - corps)}")
        for a in self.assets:
            if a.kind == AssetKind.BUSINESS and (len(a.holdings) > 1 or a.holdings[0].owner_id not in corps):
                raise ValueError(f"{a.name}: 사업은 법인 한 곳이 전부 소유해야 한다")
        self.corp_order()
        by = {m.id: m for m in self.members}
        for m in self.members:
            if m.spouse_id and by[m.spouse_id].spouse_id != m.id:
                raise ValueError(f"{m.name}: 배우자 관계가 서로 일치하지 않는다")
            if m.id in self.ancestors(m.id):
                raise ValueError(f"{m.name}: 가족관계가 순환한다")
        return self

    def corp_order(self) -> list[Corporation]:
        """자회사부터 모회사 순서. 상호·순환출자는 거부한다."""
        left, out = list(self.corporations), []
        while left:
            ready = [c for c in left if not any(h.owner_id == c.id for d in left for h in d.shareholders)]
            if not ready:
                raise ValueError("법인끼리 서로 소유하는 순환출자다")
            out += ready
            left = [c for c in left if c not in ready]
        return out

    def corp_nav(self) -> dict[str, float]:
        """현재 시가 기준 법인별 순자산 (자회사 지분 포함)."""
        nav: dict[str, float] = {}
        for c in self.corp_order():
            own = sum(a.market_value * h.share - h.loan - h.deposit
                      for a in self.assets for h in a.holdings if h.owner_id == c.id)
            sub = sum(nav[d.id] * h.share for d in self.corporations if d.id in nav for h in d.shareholders if h.owner_id == c.id)
            nav[c.id] = max(own + sub + c.cash - sum(l.principal for l in self.family_loans if l.borrower_id == c.id), 0.0)
        return nav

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
                     "found_corp", "corp_gift", "invest", "borrow", "repay", "capital_increase", "contribute", "capital_reduction", "merge"]


class Trigger(Strict):
    """그 시점에 관측 가능한 값만 쓰는 조건부 실행 규칙."""
    asset_id: str
    op: Literal["<=", ">="]
    ratio: float = Field(gt=0, description="현재가격 / 기준연도 가격")
    until: int = Field(ge=0, description="이 연차까지 조건을 확인한다")


class Action(Strict):
    """법인 거래의 당사자
      found_corp        target=새 법인 id (없으면 FC), shares=출자자별 납입금
      capital_increase  target=법인, source=대표 청약자, shares=청약자별 납입금, price_ratio=발행가/평가액
      contribute        source의 자산을 target 법인에 현물출자하고 신주를 받는다. price_ratio는 위와 같다
      capital_reduction target=법인, source=주식을 소각할 주주(법인 자신이면 전 주주 균등), price_ratio=대가/평가액
      corp_gift         source가 target 법인에 돈을 준다. 법인은 법인세를, 이익이 큰 주주는 증여세를 낸다
      merge             source=소멸법인, target=존속법인, price_ratio=실제 합병비율/공정비율
      repay             source가 asset_id에 걸린 은행 대출을 갚는다. amount가 0이면 예비비를 남기고 낼 수 있는 만큼
    법인 지분은 자산 id '법인id_EQ'로 가리킨다."""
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
    bank_loan: int = Field(0, ge=0, description="가족매매 매수자가 산 부동산을 담보로 은행에서 빌리는 최대 금액. 담보 한도와 필요한 만큼만 빌린다")
    loan_rate: Optional[float] = Field(None, ge=0, le=.3, description="가족 대여 이자율. None이면 기본 가정")
    other_asset_id: Optional[str] = None
    shares: dict[str, int] = Field({}, description="설립·증자 때 출자자별 납입금. 출자자는 구성원이나 법인")
    qualified: bool = Field(True, description="합병이 적격합병 요건을 갖춘다고 가정하는지. 1년 미만 법인은 자동으로 비적격")
    repeat: int = Field(1, ge=1, le=40, description="year부터 해마다 몇 번 되풀이하는지. 현금 증여, 법인 증여, 투자에만 쓴다")
    trigger: Optional[Trigger] = None


class Plan(Strict):
    id: str
    name: str
    code: str = ""
    actions: list[Action] = []
    spouse_share: Literal["legal", "none", "deduction_max"] = "legal"
    installment: bool = True
    bridge_loan: bool = False
    in_kind: bool = Field(False, description="요건이 되면 상속세를 부동산으로 낸다(물납)")
    dividend_payout: float = Field(0.0, ge=0, le=1)
    invest_weight: float = Field(1.0, ge=0, le=1, description="투자금 중 위험자산 비중. 나머지는 예금 금리로 굴린다")
    sell_after: dict[str, int] = Field({}, description="부모 세대가 모두 사망해 물려받은 부동산을 몇 년 뒤에 파는지. 0이면 상속 뒤 6개월 안에 판다")
    note: str = ""
