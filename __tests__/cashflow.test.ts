import { describe, expect, it } from 'vitest';
import { monthly, yearly } from '@/lib/planner/cashflow';
import type { Projection } from '@/lib/planner/types';

const p: Projection = { paths: 1, ids: ['a', 'b'], p_shortfall: 0, fan: [], flows: [
  { t: 1, opening: [100, 50], closing: [220, 26], items: { salary: [240, 0], holding_tax: [-60, 0], income_tax: [-60, 0], living: [0, -24] } }] };

describe('현금흐름', () => {
  it('가족 전체와 한 사람의 합계가 맞는다', () => {
    expect(yearly(p, null)[0]).toMatchObject({ opening: 150, closing: 246, net: 96 });
    expect(yearly(p, 'b')[0]).toMatchObject({ opening: 50, closing: 26, net: -24 });
  });
  it('월별을 모두 더하면 첫해와 같다', () => {
    const first = yearly(p, 'a')[0], m = monthly(first);
    expect(m).toHaveLength(12);
    expect(m[11].closing).toBeCloseTo(first.closing);
    expect(m[6].items.holding_tax).toBe(-30);
    expect(m[4].items.income_tax).toBe(-60);
    expect(m[0].items.holding_tax).toBeCloseTo(0);
  });
});
