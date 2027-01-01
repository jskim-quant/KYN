import type { Analysis, Transaction } from './types';

/** 세금 종류별 차이를 큰 것부터 쌓는다. 처음과 끝은 합계다. lo에서 hi로 움직인다. */
export function waterfall(hold: Record<string, number>, plan: Record<string, number>): { key: string; lo: number; hi: number; value: number }[] {
  const sum = (x: Record<string, number>) => Object.values(x).reduce((a, b) => a + b, 0);
  const d = Array.from(new Set([...Object.keys(hold), ...Object.keys(plan)])).map((k) => ({ key: k, value: (plan[k] ?? 0) - (hold[k] ?? 0) })).filter((x) => Math.abs(x.value) >= 1e6).sort((a, b) => a.value - b.value);
  // 늘어나는 것부터 쌓으면 막대가 0 아래로 내려가지 않는다
  let at = sum(hold);
  const mid = [...d.filter((x) => x.value > 0).reverse(), ...d.filter((x) => x.value < 0)].map((x) => { const lo = at; at += x.value; return { ...x, lo, hi: at }; });
  return [{ key: 'hold', lo: 0, hi: sum(hold), value: sum(hold) }, ...mid, { key: 'plan', lo: 0, hi: sum(plan), value: sum(plan) }];
}

export const FLOW = ['매매', '증여', '빌려주기·출자', '세금'];
const GROUP: Record<string, number> = { related_sale: 0, sell: 0, exchange: 0, gift_asset: 1, burdened_gift: 1, gift_cash: 1, corp_gift: 1, family_loan: 2, contribution: 2, capital_increase: 2, contribute: 2, borrow: 2, repay: 2 };
export interface Flow { from: string; to: string; group: number; value: number }
/** 거래를 사람 사이의 흐름으로 묶는다. 실행 확률을 곱한 평균 금액이다. */
export function flows(tx: Transaction[], names: Record<string, string>): Flow[] {
  const out: Flow[] = [];
  const add = (from: string, to: string, group: number, value: number) => { if (value < 1e6 || from === to) return; const x = out.find((q) => q.from === from && q.to === to && q.group === group); if (x) x.value += value; else out.push({ from, to, group, value }); };
  for (const t of tx) {
    if (!(t.kind in GROUP) || t.probability <= 0.005) continue;
    const a = t.from ? names[t.from] ?? t.from : '외부', b = t.to ? names[t.to] ?? t.to : t.kind === 'sell' ? '외부 매수자' : '외부', v = (t.market_value ?? t.cash ?? 0) * t.probability;
    if (t.kind === 'borrow') add('은행', a, 2, v); else if (t.kind === 'repay') add(a, '은행', 2, v); else add(a, b, GROUP[t.kind], v);
    add(a, '세금', 3, (t.cgt ?? 0) * t.probability);
    if (t.to) add(b, '세금', 3, ((t.gift_tax ?? 0) + (t.acquisition_tax ?? 0)) * t.probability);
  }
  return out.sort((x, y) => x.group - y.group || y.value - x.value);
}

/** 지금과 마지막 해의 자산 구성. 법인이 가진 부동산은 법인 순자산에 들어 있어 따로 더하지 않는다. */
export function allocation(r: Analysis, id: string): { name: string; parts: { value: number }[] }[] {
  const pt = (x: string) => r.frontier?.points.find((p) => p.id === (x === r.benchmark_id ? 'HOLD' : x))?.detail?.band;
  const mine = pt(id), hold = pt(r.benchmark_id);
  if (!mine || !hold) return [];
  const row = (name: string, b: NonNullable<typeof mine>, i: number) => ({ name, parts: [b.estate, b.liquid, b.corp].map((x) => ({ value: Math.max(x[i].p50, 0) })) });
  const n = mine.estate.length - 1, y = mine.estate[n].year;
  return [row(`${hold.estate[0].year}년`, hold, 0), row(`${y}년, 그대로 두면`, hold, n), ...(id === r.benchmark_id ? [] : [row(`${y}년, 이 방법`, mine, n)])];
}
