import type { Analysis, Frontier, FrontierPoint, Goal } from './types';
import { GOAL } from './tone';

export const GOALS: [Goal, string, string][] = [
  ['tax', '세금 줄이기', '평생 낼 세금이 가장 적은 방법'],
  ['robust', '위험에 대비하기', '예측이 틀려도 남는 자산이 가장 많은 방법'],
  ['growth', '자산 키우기', '평균으로 남는 자산이 가장 많은 방법'],
];
/** 고를 수 있는 허용 확률. 서버가 미리 계산해 둔 값만 쓴다 */
export const stops = (f: Frontier) => Object.keys(f.stops).map(Number).sort((a, b) => a - b);
export const chosen = (f: Frontier, goal: Goal, eps: number): string | null => f.stops[Object.keys(f.stops).find((k) => Number(k) === eps) ?? '']?.[goal] ?? null;
/** 지금 구조 말고 다른 방법이 나오는 가장 좁은 허용 확률. 처음 값에서 나오면 그대로 쓴다 */
export function firstStop(f: Frontier, goal: Goal): number | null {
  const real = (e: number) => { const id = chosen(f, goal, e); return id !== null && id !== 'HOLD'; };
  if (real(f.shortfall)) return f.shortfall;
  return stops(f).find((e) => e > f.shortfall && real(e)) ?? null;
}
/** 서버의 제약과 같은 판정: 확률의 95% 상한이 허용값 안에 있어야 한다 */
export const allowed = (p: FrontierPoint, eps: number) => !p.hard.length && !p.review.length && (eps >= 1 || p.m.short_hi <= eps);
export const why = (p: FrontierPoint, eps: number): string | null => (p.hard.length ? (REASON[p.hard[0]] ?? '거래 규칙에 맞지 않아요') : p.review.length ? '전문가 확인이 먼저예요' : allowed(p, eps) ? null : '돈이 모자랄 확률이 커요');
export const REASON: Record<string, string> = {
  TAX_FUNDING_GAP: '세금 낼 현금이 모자라요', LOAN_NOT_REPAID: '빌린 돈을 못 갚아요', INSOLVENT: '팔아도 빚이 남아요', UNFUNDED: '거래할 돈이나 지분이 모자라요', ASSET_LOSS: '운이 나쁘면 자산이 너무 줄어요', NO_BENEFIT: '그대로 둘 때보다 남는 자산이 적어요',
  TOO_MANY: '챙겨야 할 거래가 8건을 넘어요',
  NO_LOAN: '은행이 그만큼 빌려줄 가능성이 절반도 안 돼요',
  PARTIAL_SALE: '남에게 지분만 파는 거래예요', RECIPIENT: '받을 사람으로 정하지 않았어요', PROTECTED_SALE: '팔지 않기로 한 자산이에요', PROTECTED_TRANSFER: '옮기지 않기로 한 자산이에요', CIRCULAR: '되돌아오는 거래예요', RULE: '거래 규칙에 맞지 않아요', UNSUPPORTED_TAX: '계산할 수 없는 세금이 생겨요',
};

/** 추천 목록. 새 엔진의 답을 앞에 두고, 기존 엔진에서 온 목적별 답을 뒤에 붙인다 */
export function goals(r: Analysis): { plan_id: string; title: string }[] {
  const f = r.frontier, out: { plan_id: string; title: string }[] = [];
  if (f) GOALS.forEach(([g, title]) => { const e = firstStop(f, g), id = e === null ? null : chosen(f, g, e); if (id) out.push({ plan_id: id, title }); });
  const old = f ? ['family_corporation', 'personal_only', 'conditional'] : null;
  r.recommendations.forEach((x) => { if (x.plan_id && (!old || old.includes(x.slot))) out.push({ plan_id: x.plan_id, title: GOAL[x.title] ?? x.title }); });
  return out;
}
