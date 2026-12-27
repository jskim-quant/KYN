import { pct } from './format';
import { planName, plainCase, soft, won } from './tone';
import type { Analysis, PlanRow } from './types';

/** 목적별로 고른 방법. 서버가 정한 순서를 그대로 쓰고, 같은 방법이면 이름을 합친다. */
export function lensOptions(r: Analysis): { plan_id: string; title: string }[] {
  const l = r.frontier?.lenses;
  if (!l) return [];
  const out: { plan_id: string; title: string }[] = [];
  Object.entries(l.names).forEach(([k, title]) => {
    const id = l.picks[k] === 'HOLD' ? r.benchmark_id : l.picks[k];
    if (!id || !r.plans.some((p) => p.id === id && p.status !== 'rejected')) return;
    const old = out.find((x) => x.plan_id === id);
    if (old) old.title += `, ${title}`; else out.push({ plan_id: id, title });
  });
  return out;
}

export interface Brief {
  feasible: { level: 'ready' | 'check' | 'hard'; text: string; reasons: string[] };
  cash: { year: number; amount: number; loan: number; low: number | null; text: string };
  fail: string[]; assume: string[]; laws: { law: string; article: string; checked: string; url: string | null }[]; alternatives: { id: string; name: string; title: string; tax: number; wealth: number; short: number }[];
}
const CHECKED: Record<string, string> = { official_verified: '전문가 검토', text_checked: '원문 대조', secondary_checked: '2차 자료', pending_review: '미확인' };

/** 방법 하나를 고르기 전에 볼 것. 모두 분석 결과에 있는 값이고 여기서 새로 만드는 숫자는 해마다 더한 합계뿐이다. */
export function brief(r: Analysis, plan: PlanRow): Brief {
  const pt = r.frontier?.points.find((p) => p.id === plan.id), m = plan.metrics, deals = (r.detail[plan.id]?.transactions ?? []).filter((t) => t.probability > 0.005);
  const years: Record<number, number> = {};
  deals.forEach((t) => { years[t.year] = (years[t.year] ?? 0) + t.probability * ((t.gift_tax ?? 0) + (t.cgt ?? 0) + (t.acquisition_tax ?? 0) + (t.income_tax ?? 0) + (t.cost ?? 0)); });
  const [year, amount] = Object.entries(years).sort((a, b) => b[1] - a[1])[0] ?? [0, 0];
  const loan = pt?.detail?.loan, low = pt?.detail?.dist.low_cash.p5 ?? null, asked = loan?.asked ?? 0;
  const expert = plan.findings.filter((f) => f.level === 'expert_review');

  const reasons = [
    ...(asked > 1e6 && loan?.approval != null ? [`은행 대출 ${won(asked)}이 필요하고, 원하는 만큼 승인될 확률은 ${pct(loan.approval)}예요.`] : []),
    ...expert.map((f) => soft(f.message)),
    ...(plan.steps.some((x) => x.trigger) ? ['정해 둔 가격 조건이 맞아야 움직여요.'] : []),
    ...(deals.length > 1 ? [`챙길 거래가 ${new Set(deals.map((t) => `${t.kind}${t.from}${t.to}${t.asset}`)).size}건이에요.`] : []),
  ];
  const level = asked > 1e6 && (loan?.approval ?? 1) < 0.7 ? 'hard' : expert.length || asked > 1e6 ? 'check' : 'ready';
  const worst = (pt?.stress ?? []).filter((x) => x.applies).sort((a, b) => (b.loss ?? 0) - (a.loss ?? 0))[0];
  const cases = pt?.models?.length ? pt.models.map((x) => ({ case: x.case, wealth: x.wealth_gain, tax: -x.tax_saved })) : [];
  const used = new Set(deals.flatMap((t) => t.rules));
  const big = [...r.family.assets].sort((a, b) => b.market_value - a.market_value).slice(0, 3);
  const a = r.family.assumptions;
  return {
    feasible: { level, text: { ready: '바로 준비할 수 있어요', check: '확인부터 하세요', hard: '대출이 걸림돌이 될 수 있어요' }[level], reasons },
    cash: { year: Number(year), amount: Number(amount), loan: asked, low, text: Number(amount) > 1e6 ? `${year}년에 세금과 비용 ${won(Number(amount))}` : '거래할 때 낼 세금은 거의 없어요' },
    fail: [
      `미래 100가지 중 ${Math.round((1 - m.p_better_than_hold) * 100)}가지에서는 그대로 두는 편이 나았어요.`,
      `돈이 모자라 대출이나 급매가 필요할 확률은 ${pct(m.p_shortfall)}예요.`,
      ...cases.filter((x) => x.tax > 0 || x.wealth < 0).map((x) => `${plainCase(x.case)}: ${x.tax > 0 ? `세금이 ${won(x.tax)} 늘어요` : `순자산이 ${won(-x.wealth)} 줄어요`}.`),
      ...(worst ? [`${worst.name}이 오면 순자산이 ${won(worst.loss ?? 0)} 줄어요.`] : []),
    ],
    assume: [
      ...big.map((x) => `${x.name} 가격이 해마다 평균 ${(x.price.mu * 100).toFixed(1)}% 올라요.`),
      `${a.horizon}년을 보고, 할인율은 ${(a.discount_rate * 100).toFixed(1)}%예요.`,
      r.meta.law_mode === 'promulgated' ? '공포된 개정까지 반영하고, 그 뒤 세법은 그대로라고 봤어요.' : '지금 세법이 끝까지 이어진다고 봤어요.',
      '모두 한국 세법으로 과세돼요. 해외 재산과 외국 세금은 넣지 않았어요.',
    ],
    laws: r.rules.filter((x) => used.has(x.rule_id)).filter((x, i, xs) => xs.findIndex((y) => y.rule_id === x.rule_id) === i).map((x) => ({ law: x.law, article: x.article, checked: CHECKED[x.status], url: x.source_url })),
    alternatives: lensOptions(r).filter((x) => x.plan_id !== plan.id).slice(0, 3).map((x) => {
      const q = r.plans.find((y) => y.id === x.plan_id)!;
      return { id: q.id, name: planName(q, r.detail, r.names, r.benchmark_id), title: x.title, tax: q.metrics.tax_pv, wealth: q.metrics.wealth_mean, short: q.metrics.p_shortfall };
    }),
  };
}
