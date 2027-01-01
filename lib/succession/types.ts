export interface Member {
  id: string; name: string; birth_year: number; sex: 'M' | 'F'; spouse_id: string | null; parent_ids: string[];
  tax_residency: string; nationality: string; cash: number; net_income: number; taxable_income: number;
  living_expense: number; marriage_year: number | null;
}
export interface Holding {
  owner_id: string; share: number; acquisition_cost: number; acquisition_year: number; loan: number; deposit: number;
}
export type AssetKind = 'land' | 'commercial' | 'home' | 'financial' | 'business';
export interface PriceModel { kind: 'gbm' | 'jump' | 'mean_reverting'; mu: number; sigma: number; mu_se?: number; jump_intensity?: number; jump_mean?: number; jump_sd?: number; kappa?: number; value_se?: number; source?: string }
export interface Development { year: number; uplift: number; probability: number }
export interface Asset {
  detail?: string | null; official_price?: number | null; appraisal_value?: number | null; valuation_date?: string | null; price_source?: string; resident?: boolean; resided_years?: number; regulated_area?: boolean; cohabit_heir?: string | null; cohabit_since?: number | null;
  official_building?: number | null; land_tax?: 'aggregate' | 'separate' | 'farm' | 'other' | null; business_use?: boolean; development?: Development | null;
  id: string; name: string; kind: AssetKind; market_value: number; tax_value: number | null; holdings: Holding[];
  region?: string | null; vacancy?: RegionEstimate['vacancy']; forced_sale_discount?: number;
  annual_rent: number; annual_expense: number; annual_holding_tax: number | null; loan_rate: number;
  non_business_land: boolean; no_sale: boolean; no_transfer: boolean; recipients?: string[] | null; price: PriceModel; [k: string]: unknown;
}
export interface Assumptions { base_year: number; horizon: number; discount_rate: number; [k: string]: unknown }
export interface Shareholder { owner_id: string; share: number; acquisition_cost: number; acquisition_year: number }
export interface FamilyBusiness { founder_id: string; start_year: number; heir_id: string; heir_since: number; qualified: boolean }
export interface Corporation {
  succession?: FamilyBusiness | null;
  id: string; name: string; founded_year: number; shareholders: Shareholder[]; cash: number; paid_in: number;
  past_net_income: number[]; small_family: boolean; sme: boolean;
}
export interface Family {
  name: string; members: Member[]; assets: Asset[]; corporations?: Corporation[]; prior_gifts: { donor_id: string; donee_id: string; year: number; amount: number }[];
  family_loans: { lender_id: string; borrower_id: string; principal: number }[]; assumptions: Assumptions; synthetic: boolean;
}

export interface Metrics {
  wealth_mean: number; wealth_se: number; wealth: Record<'p5' | 'p25' | 'p50' | 'p75' | 'p95', number>;
  tax_pv: number; tax_pv_se: number; tax_nominal: number; tax_by_type: Record<string, number>; cost: number;
  es95: number; var95: number; max_gap: number; max_gap_p95: number; p_shortfall: number; p_forced_sale: number;
  wealth_vs_hold: number; wealth_vs_hold_se: number; tax_vs_hold: number; tax_vs_hold_se: number; p_better_than_hold: number;
}
export interface Finding { level: 'reject' | 'expert_review' | 'info'; code: string; message: string; law: string }
export interface PlanRow {
  id: string; code: string; name: string; status: 'beneficial' | 'not_beneficial' | 'benchmark' | 'rejected';
  needs_expert: boolean; findings: Finding[]; metrics: Metrics;
  steps: { year: number; text: string; trigger: string | null }[];
  config: { spouse_share: string; installment: boolean; bridge_loan: boolean; in_kind?: boolean; invest_weight?: number; dividend_payout?: number; sell_after?: { asset: string; name: string; years: number }[] }; plan?: Record<string, unknown>;
}
export interface Transaction {
  kind: string; year: number; from: string | null; to: string | null; asset: string | null; probability: number; rules: string[];
  fraction?: number; market_value?: number; tax_value?: number; debt?: number; cash?: number; gift_tax?: number; cgt?: number;
  acquisition_tax?: number; cost?: number; family_loan?: number; bank_loan?: number; income_tax?: number; benefit?: number; price?: number; qualified?: number;
}
/** 세금 한 건의 계산 과정. rows의 뜻은 lib/succession/steps.ts에 있다 */
export interface TaxStep { kind: 'gift' | 'cgt' | 'inheritance'; year: number; from: string; to: string | null; asset: string | null; rows: Record<string, number> }
export interface Detail {
  fan: { year: number; p5: number; p25: number; p50: number; p75: number; p95: number; mean: number }[];
  tax_by_year: { year: number; tax: number }[]; cash: { year: number; cash: number }[]; hist?: number[]; convergence?: { paths: number; mean: number; lo: number; hi: number }[];
  shortfall_by_year: { year: number; p: number }[];
  ownership_end: Record<string, Record<string, number>>; ownership_after: Record<string, Record<string, number>>; worth_after: Record<string, number> | null; steps?: TaxStep[]; transactions: Transaction[];
}
export interface RuleRow {
  rule_id: string; version: number; law: string; article: string; effective_from: string; effective_to: string | null;
  status: 'official_verified' | 'text_checked' | 'secondary_checked' | 'pending_review'; source_url: string | null; note: string;
}
export interface Analysis {
  meta: {
    engine_version: string; generated_at: string; scenario_id: string; rule_version: string; rules_as_of: string; law_mode: string;
    paths: number; evaluations: number; pruned: Record<string, number>; tax_tolerance: number; stage1_limit?: number; seed?: number; professional_review: string; synthetic: boolean;
  };
  family: Family;
  balance_sheet: { members: Record<string, number | string>[]; corporations: Record<string, number | string | Record<string, number>>[]; consolidated: Record<string, number> };
  names: Record<string, string>; benchmark_id: string;
  recommendations: { slot: string; title: string; plan_id: string | null; verdict: string }[];
  corporate?: CorporateDesign | null; model?: ModelView; frontier?: Frontier | null;
  plans: PlanRow[]; pareto: string[]; detail: Record<string, Detail>;
  reference_id?: string; robustness: { case: string; wealth_vs_hold: number; se: number; tax_vs_hold: number }[];
  sequence: { order: string[]; is_current: boolean; tax_pv: number; wealth: number }[];
  filing: import('@/lib/planner/types').Filing; rules: RuleRow[]; input_warnings: string[]; limitations: string[];
}
/** 확률적 다목적 최적화 결과. 금액은 모두 지금 돈 가치(세금, 순자산, 손실)이고 band만 그해 금액이다 */
export type Goal = 'tax' | 'robust' | 'growth';
type Q = Record<'p1' | 'p5' | 'p25' | 'p50' | 'p75' | 'p95' | 'p99', number>;
export type Spread = Q & { mean: number; sd: number };
export type Series = 'wealth' | 'liquid' | 'debt' | 'tax' | 'estate' | 'corp';
export interface PointMetrics {
  tax: number; wealth: number; worst: number; short: number; short_hi: number; forced: number; insolvent: number; gap: number; tax_saved: number; wealth_gain: number; p_better: number; kept?: number | null; balance?: number | null; deals?: number; wealth_p5: number; loss_sd: number;
  var95: number; cvar95: number; var99: number; cvar99: number; var995: number; cvar995: number; stress_loss?: number; stress_short?: number;
}
export interface Lever { gift: number; year: number | null; sale: number; equity: number; parent_share: number | null; lend: number; borrow: number; risky: number; payout: number }
export interface StressRow { key: string; name: string; group: 'historical' | 'hypothetical' | 'combined'; note: string; applies: boolean; loss?: number; tax?: number; tax_saved?: number; wealth_gain?: number; short?: number; forced?: number; insolvent?: number; gap?: number }
export interface FrontierPoint {
  id: string; origin: string; x: Lever; m: PointMetrics; hard: string[]; review: string[]; checked: boolean; name?: string; steps?: { year: number | null; text: string }[]; advice?: string[]; pareto?: boolean;
  detail?: {
    dist: Record<'wealth' | 'tax' | 'low_cash' | 'debt' | 'corp' | 'return', Spread>; hold_dist: Record<'wealth' | 'tax', Spread>; band: Record<Series, ({ year: number } & Q)[]>;
    joint: { names: string[]; corr: number[][]; bad_case: Record<string, { bad: number; usual: number }> };
    loan: { asked: number; approval: number | null; got: number; refinance_failed: number; peak: Spread; cover_low: Spread; p_cover_below_1: number };
    tax_by_type: Record<string, number>; se: Record<string, number>; short_by_year: { year: number; p: number }[];
  };
  holdout?: { m: PointMetrics; se: Record<string, number>; hard: string[]; paths: number; tax_gap: number; wealth_gap: number };
  stress?: StressRow[]; crisis?: Record<Series, number[]>; reverse?: { key: string; question: string; unit: string; status: 'found' | 'never' | 'already'; value: number | null }[];
  models?: { case: string; tax_saved: number; wealth_gain: number; se: number; short: number }[]; heat?: { estate: number; rate: number; tax_saved: number; wealth_gain: number; short: number }[];
}
type Picked = { id: string; tax: number; worst: number; wealth: number; tax_saved: number; wealth_gain: number; short: number; cvar99: number; se: Record<string, number>; hard: string[] } | null;
/** 부동산 하나를 파는 때만 바꾼 비교. 세금은 그해 금액, 순자산은 지금 돈 가치다 */
export interface SaleWay { key: string; tax: number; wealth: number; tax_saved: number; wealth_gain: number; short: number; forced: number; se: number; cgt: number; inheritance: number }
export interface SaleTimes { asset: string; name: string; value: number; tax_value: number; basis: number; since: number; idle_land?: boolean; paths: number; years: { year: number; price: number; tax: number }[]; ways: SaleWay[] }
export interface GiftWays {
  base: string; years: number; corp: string; new: boolean; holders: string[]; line: number;
  rows: { key: 'none' | 'person' | 'corp'; yearly: number; tax: number; wealth: number; short: number; gift: number; corporate: number; out: number; kept: number; se: number; ok: boolean }[];
}
export interface Frontier {
  sales?: SaleTimes[]; gifts?: GiftWays | null;
  lenses?: { eps: number; names: Record<string, string>; picks: Record<string, string | null> };
  goals: Record<Goal, string>; shortfall: number; hold: PointMetrics; chosen: Record<Goal, string | null>; stops: Record<string, Record<Goal, string | null>>;
  counts: Record<'made' | 'simulated' | 'feasible' | 'review' | 'checked', number>; rejected: Record<string, number>; points: FrontierPoint[];
  compare: ({ method: string; eps: number } & Record<Goal, Picked>)[];
  slice: { point: string; x: 'gift' | 'lend' | 'equity'; asset: string; ltv: number; now: [number, number]; cells: { x: number; y: number; hard: string[]; approval: number | null; short: number; tax_saved: number; wealth_gain: number; cvar95: number; insolvent: number }[] } | null;
  rolling: { year: number; watch: string; low: number; high: number; tried: number; always: string | null; if_low: string; if_middle: string; if_high: string; tax_cut: number; tax_se: number; wealth_gain: number; wealth_se: number; useful: boolean; paths: number } | null;
  limits: { asset: string; asset_id: string; owner: string; cap: number; approved: Spread; p_none: number; rate: number; chance: { share: number; p: number }[] }[];
  search: { label: string; history: { round: number; evaluated: number; feasible: number; volume: number }[]; late_gain: number; converged: boolean; seconds: Record<'search' | 'old' | 'total', number>; simulations: number; workers: number; paths: Record<'low' | 'mid' | 'final', number>; seed: number; gap: number | null };
  assumptions: { credit: { ltv: number; rti: number; dsr: number; stress_rate: number; haircut: number; refusal: number; renewal_refusal: number; term: number }; credit_assumed: boolean; kl: number; preserve: number; regions: { asset: string; region: string | null; source: string | null; vacancy: boolean }[] };
}
export interface RegionEstimate {
  region: string; kind: string; price: PriceModel; vacancy: { now: number; mean: number; sd: number; speed: number } | null; forced_sale_discount: number; url: string; source: string; worst: { year: number; change: number };
  basis: { name: string; value: number; low: number; high: number; source: string; confidence: '보통' | '낮음' | '가정' }[];
}
interface Fan { p5: number[]; p50: number[]; p95: number[]; samples: number[][] }
export interface MacroFactors { land_stock: number; land_rate: number; stock_rate: number; land_share?: number; stock_share?: number }
/** 같은 문제를 푼 최적화 기법 하나의 기록 */
export interface MethodRow {
  method: 'BEAM' | 'LP' | 'MIP' | 'ROBUST' | 'BAYES'; plan_id: string | null; evaluations: number; seconds: number;
  gap?: number; variables?: number; constraints?: number; binaries?: number; regret?: number; cases?: string[]; model_tax?: number | null;
}
export interface Calibration {
  source: { name: string; source: string; url: string | null; note: string | null }; years: [number, number]; n: number; mu: number; mu_se: number; mu_ci: [number, number];
  sigma_raw: number; sigma: number; sigma_ci: [number, number]; smoothing: number; best_model: string; clear_winner: boolean; within_year_sd?: number | null; dropped_years?: number[];
  models: { kind: PriceModel['kind']; aicc: number; params: { sigma: number; [k: string]: number } }[]; history: { year: number; change: number }[];
  backtest: { n: number; coverage: number; target: number; p_value: number; mae: number; mae_flat: number; log_score_gain: number; rows: [number, number, number, number][] } | null;
}
export interface MarketData {
  series: Record<string, Calibration>; macro: { years: [number, number]; n: number; corr: MacroFactors; lo: MacroFactors; hi: MacroFactors };
  rate: { now: number; last_year: number; n: number; ou: { kappa: number; theta: number; sigma: number; aicc: number }; cir: { kappa: number; theta: number; sigma: number; aicc: number; feller: boolean } };
}
interface Estimate { mean: number; se: number; gain: number | null }
export interface PrecisionSide {
  wealth: Estimate; tax: Estimate; quantiles: Record<'p5' | 'p25' | 'p50' | 'p75' | 'p95' | 'var95' | 'es95', { value: number; lo: number; hi: number }>;
  tax_dist: Record<'p5' | 'p50' | 'p95', number>; p_shortfall: number; p_forced_sale: number; max_gap: number; max_gap_p99: number; max_gap_worst: number;
}
interface Gains { antithetic: number; control: number; qmc: number }
export interface PrecisionResult {
  paths: number; seed: number; method: 'mc' | 'qmc'; seconds: number; same: boolean; w0: number; hold: PrecisionSide; plan: PrecisionSide; gains: { wealth: Gains; tax: Gains; difference?: Gains };
  difference: { wealth: Estimate; tax: Estimate; p_better: number } | null; convergence: { paths: number; mean: number; lo: number; hi: number }[]; sources: { source: string; width: number; removed: number }[];
}
export interface SplitResult {
  tranches: number; states: number; dp: { split: number; once: number }; policies: Record<'now' | 'never' | 'decade' | 'once' | 'split', { cost: number; se: number }>;
  plan: { year: number; price: number; share: number; left: number; mean_share: number; probability: number; if_price: { ratio: number; share: number }[] }[]; limits: string[];
}
/** 계산에 실제로 쓴 확률 모형과 탐색 기록 */
export interface ModelView {
  years: number[]; bins: number[]; correlation: number[][]; t_dof: number | null; mortality: string;
  assets: (Fan & { id: string; name: string; value: number; params: { kind: string; mu: number; sigma: number; mu_se?: number; jump_intensity?: number; jump_mean?: number; jump_sd?: number; kappa?: number; value_se?: number; source?: string }; development: Development | null })[];
  rate: Fan & { kappa: number; sigma: number; kind?: 'ou' | 'cir'; now?: number; mean?: number }; macro?: MacroFactors | null; methods?: MethodRow[];
  survival: { id: string; name: string; p: number[] }[];
  trace: { step: string; tried: number; passed: number; best_utility: number | null; best_tax: number | null }[];
  search_paths: number; risk_aversion: number; liquidity_aversion: number; min_benefit: number;
}
export interface CorporateRow {
  key: string; title: string; plan_id: string; count: number; asset: string | null; loan: number; annual_cost: number; deemed: number;
  status: 'rejected' | 'beneficial' | 'not_beneficial'; reason: string;
  corps: { name: string; loan: number; shareholders: { id: string; share: number }[] }[];
  metrics: Pick<Metrics, 'tax_vs_hold' | 'wealth_vs_hold' | 'p_shortfall'> | null;
}
export interface CorporateDesign {
  verdict: 'corporation' | 'similar' | 'personal' | 'unavailable'; reason?: string; best?: string; personal?: string; funding?: string;
  deemed_limit?: number; wealth_vs_personal?: number; tax_vs_personal?: number; close?: string[]; rows: CorporateRow[];
}
export interface StoppingResult {
  split?: SplitResult;
  cost_gift_now: number; cost_never_gift: number; cost_optimal: number; saving_vs_now: number; saving_vs_never: number;
  gift_now_is_optimal: boolean; lsmc_check: number; p_gift_exercised: number; expected_year: number | null;
  rule: { t: number; year: number; gift_if_ratio_from: number | null; gift_if_ratio_to: number | null; always: boolean; never: boolean; exercise_probability: number }[];
  limits: string[];
}
export interface CorpRow {
  id: string; name: string; sources: Record<string, number>; roe: number | null; irr_mean: number; irr_p5: number; irr_p95: number;
  npv: number; dscr_min: number | null; p_dscr_below_1: number | null; p_insolvent: number; p_loss: number; tax_pv: number;
  family_wealth_end: number; next_generation_end: number; ltv0: number; wacc: number | null; warnings: string[];
}
export interface CorpResult {
  structures: CorpRow[]; best_corporate: string; best_personal: string; corporate_advantage: number; corporate_is_better: boolean;
  breakeven_growth: number | null; note: string;
}
