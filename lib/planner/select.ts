import type { Analysis, PlanRow } from '@/lib/succession/types';
import type { Selection } from './types';

/** 고른 방법에서 오래 남길 것만 뽑는다. 계산 서버의 결과는 한 시간 뒤 사라진다. */
export function toSelection(r: Analysis, key: string, p: PlanRow, old: Selection | null): Selection {
  const m = p.metrics;
  return {
    plan: { id: p.id, name: p.name, status: p.status, steps: p.steps, findings: p.findings, config: p.config },
    metrics: { tax_pv: m.tax_pv, tax_vs_hold: m.tax_vs_hold, wealth_vs_hold: m.wealth_vs_hold, p_shortfall: m.p_shortfall, max_gap: m.max_gap },
    transactions: r.detail[p.id]?.transactions ?? [], names: r.names, filing: r.filing, family_key: key,
    scenario_id: r.meta.scenario_id, engine_version: r.meta.engine_version, chosen_at: new Date().toISOString(),
    progress: old?.plan.id === p.id && old.scenario_id === r.meta.scenario_id ? old.progress : {},
  };
}
