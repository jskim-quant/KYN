import { won } from './tone';
import type { GiftWays, SaleTimes } from './types';

export const WAY: Record<string, string> = {
  keep: '계획 없이 갖고 있기', now: '지금 팔기', now5: '5년 뒤 팔기', now10: '10년 뒤 팔기', after0: '물려받고 6개월 안에 팔기', after1: '물려받고 1년 뒤 팔기', after3: '물려받고 3년 뒤 팔기',
};

/** 마지막 순자산이 가장 많은 때. 지금 파는 것과의 차이가 계산 오차보다 작으면 비슷하다고 말한다 */
export function bestSale(x: SaleTimes): { key: string; text: string } {
  const best = x.ways.reduce((a, b) => (b.wealth > a.wealth ? b : a));
  const now = x.ways.find((w) => w.key === 'now');
  const vs = best.key !== 'now' ? now : x.ways.filter((w) => w !== best).reduce((a, b) => (b.wealth > a.wealth ? b : a));
  const gap = vs ? best.wealth - vs.wealth : 0, name = (WAY[best.key] ?? best.key).replace(/팔기$/, '파');
  const lead = best.key === 'keep' ? '팔 계획 없이 갖고 있는 것이 가장 많이 남아요.' : `${name}는 것이 가장 많이 남아요.`;
  if (!vs) return { key: best.key, text: lead };
  const other = vs.key === 'keep' ? '계획 없이 갖고 있는 것' : `${(WAY[vs.key] ?? vs.key).replace(/팔기$/, '파')}는 것`;
  return { key: best.key, text: gap > 2 * Math.hypot(best.se, vs.se) ? `${lead} ${other}보다 평균 ${won(gap)} 더 남아요.` : `${lead} 다만 ${other}과 차이가 작아서 거의 같다고 봐야 해요.` };
}

/** 줄 수 있는 경우만 놓고, 꺼낼 때와 법인에 둘 때의 답을 나눠 말한다 */
export function giftAnswer(x: GiftWays): string {
  const ok = x.rows.filter((r) => r.ok), none = x.rows.find((r) => r.key === 'none');
  const top = (key: string, by: 'wealth' | 'kept') => ok.filter((r) => r.key === key).sort((a, b) => b[by] - a[by])[0];
  const p = top('person', 'wealth'), c = top('corp', 'wealth'), k = top('corp', 'kept');
  if (!none || (!p && !c)) return '해마다 줄 현금이 모자라서 지금은 할 수 없어요.';
  const real = (r: typeof p, v: number) => !!r && v > Math.max(2 * r.se, 1e7);
  const out: string[] = [];
  const gp = p ? p.wealth - none.wealth : -Infinity, gc = c ? c.wealth - none.wealth : -Infinity;
  if (!real(p, gp) && !real(c, gc)) out.push('나중에 법인 돈을 개인이 꺼내 쓸 거라면, 해마다 넘겨도 순자산이 뚜렷하게 늘지 않아요.');
  else out.push(gp >= gc ? `나중에 꺼내 쓸 돈이면 개인에게 해마다 ${won(p!.yearly)}씩 주는 쪽이 나아요.` : `나중에 꺼내 쓰더라도 법인에 해마다 ${won(c!.yearly)}씩 주는 쪽이 나아요.`);
  if (k && real(k, k.kept - Math.max(none.wealth, p?.wealth ?? 0))) out.push(`꺼내지 않고 법인 안에서 계속 굴릴 돈이면 법인에 해마다 ${won(k.yearly)}씩 주는 쪽이 ${won(k.kept - Math.max(none.wealth, p?.wealth ?? 0))} 더 남아요.`);
  return out.join(' ');
}
