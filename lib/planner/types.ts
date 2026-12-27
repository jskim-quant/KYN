import type { Family, Finding, Metrics, PlanRow, Transaction } from '@/lib/succession/types';

export interface Filing {
  gift_months: number; inheritance_months: number; inheritance_months_abroad: number; cgt_months: number; cgt_burdened_gift_months: number;
  share_cgt_months_after_half: number; acquisition_gift_months: number; acquisition_paid_days: number;
}
export interface Snapshot {
  base_year: number;
  balance_sheet: { members: Record<string, number | string>[]; corporations: Record<string, unknown>[]; consolidated: Record<string, number> };
  deaths: { id: string; name: string; spouse_id: string | null; estate: number; tax: number; tax_both: number; acquisition: number; liquid: number; gap: number; steps?: Record<string, number> | null }[];
  sales: { asset: string; owner: string; value: number; tax: number }[];
  projection?: Projection;
  warnings: string[];
}
/** 아무 거래도 하지 않을 때의 전망. flows의 숫자 배열은 ids 순서다. */
export interface Projection {
  paths: number; ids: string[]; p_shortfall: number;
  fan: { year: number; p5: number; p25: number; p50: number; p75: number; p95: number; mean: number }[];
  flows: { t: number; opening: number[]; closing: number[]; items: Record<string, number[]> }[];
}
/** 실행하기로 고른 전략. 계산 서버의 결과는 한 시간 뒤 사라지므로 필요한 것만 따로 남긴다. */
export interface Selection {
  plan: Pick<PlanRow, 'id' | 'name' | 'status' | 'steps'> & { findings: Finding[]; config?: PlanRow['config'] };
  metrics: Pick<Metrics, 'tax_pv' | 'tax_vs_hold' | 'wealth_vs_hold' | 'p_shortfall' | 'max_gap'>;
  transactions: Transaction[]; names: Record<string, string>; filing: Filing;
  family_key: string; scenario_id: string; engine_version: string; chosen_at: string;
  progress: Record<string, { done?: boolean; date?: string }>;
}
export interface Saved { family: Family | null; selection: Selection | null }
