import { expect, it } from 'vitest';
import { tasks } from '@/lib/planner/tasks';
import type { Selection } from '@/lib/planner/types';
import { bestSale, giftAnswer } from '@/lib/succession/yearly';
import type { GiftWays, SaleTimes } from '@/lib/succession/types';

const way = (key: string, wealth: number, se = 1e7) => ({ key, wealth, se, tax: 0, tax_saved: 0, wealth_gain: 0, short: 0, forced: 0, cgt: 0, inheritance: 0 });
const sale = (...ways: ReturnType<typeof way>[]) => ({ ways } as unknown as SaleTimes);
it('가장 많이 남는 때를 지금 파는 것과 견줘 말하고, 오차 안이면 비슷하다고 한다', () => {
  const a = bestSale(sale(way('keep', 39e8), way('now', 41.4e8), way('after0', 45.4e8)));
  expect(a).toEqual({ key: 'after0', text: '물려받고 6개월 안에 팔는 것이 가장 많이 남아요. 지금 팔는 것보다 평균 4억원 더 남아요.'.replaceAll('팔는', '파는') });
  expect(bestSale(sale(way('now', 41e8), way('after0', 41.01e8))).text).toMatch(/거의 같다고/);
  expect(bestSale(sale(way('keep', 30e8), way('now', 41e8))).text).toMatch(/^지금 파는 것이 가장 많이 남아요\. 계획 없이 갖고 있는 것보다/);
});
const row = (key: string, yearly: number, wealth: number, kept = wealth, ok = true) => ({ key, yearly, wealth, kept, ok, se: 1e7, tax: 0, short: 0, gift: 0, corporate: 0, out: 0 });
const gifts = (...rows: ReturnType<typeof row>[]) => ({ rows } as unknown as GiftWays);
it('꺼내 쓸 때와 법인에 둘 때의 답을 나누고, 못 하는 것은 권하지 않는다', () => {
  const t = giftAnswer(gifts(row('none', 0, 41e8), row('person', 2e8, 42e8), row('corp', 2e8, 39e8, 44e8)));
  expect(t).toMatch(/개인에게 해마다 2억원씩/); expect(t).toMatch(/법인에 해마다 2억원씩 주는 쪽이 2억원 더/);
  expect(giftAnswer(gifts(row('none', 0, 41e8), row('person', 2e8, 41.05e8), row('corp', 2e8, 39e8, 40e8)))).toMatch(/뚜렷하게 늘지 않아요/);
  expect(giftAnswer(gifts(row('none', 0, 41e8), row('person', 2e8, 50e8, 50e8, false)))).toMatch(/현금이 모자라/);
});
it('물려받은 뒤 파는 일은 정해진 해가 아니라 조건부로 둔다', () => {
  const s = { plan: { steps: [] }, names: { L: '토지' }, filing: {}, progress: {}, transactions: [{ kind: 'heir_sell', year: 2037, from: null, to: null, asset: 'L', probability: 1, rules: [], market_value: 1e9 }] } as unknown as Selection;
  expect(tasks(s)[0]).toMatchObject({ conditional: true, title: '물려받은 뒤 토지 매각' });
});
