import { describe, expect, it } from 'vitest';
import { ruleText } from '@/lib/planner/family';
import { taxLines, topRate } from '@/lib/succession/steps';
import type { Asset, Family } from '@/lib/succession/types';

describe('세금 계산 과정', () => {
  it('세율 구간 경계', () => {
    expect([0, 1e8, 1e8 + 1, 5e8, 3e9, 3e9 + 1].map(topRate)).toEqual([0, 0.1, 0.2, 0.2, 0.4, 0.5]);
  });
  it('0인 공제는 적지 않고 공제는 빼는 값으로 보인다', () => {
    const x = taxLines('inheritance', { estate: 2e9, prior: 0, personal: 5e8, spouse: 5e8, financial: 0, business: 0, cohabit: 0, deduction: 1e9, base: 1e9, gross: 2.4e8, credit: 0, tax: 2.328e8 });
    expect(x.some((l) => l.label === '가업상속공제')).toBe(false);
    expect(x.find((l) => l.label === '배우자공제')?.value).toBe('-5억원');
  });
});
describe('받을 사람 요약', () => {
  const f = { members: [{ id: 'a', name: '자녀1' }] } as unknown as Family;
  it('조건을 말로 보여 준다', () => {
    expect(ruleText({ kind: 'land', recipients: ['a'], no_sale: true } as Asset, f)).toBe('자녀1만 받기, 팔지 않기');
    expect(ruleText({ kind: 'land', recipients: null } as Asset, f)).toBe('누구나 받기, 팔아도 됨');
    expect(ruleText({ kind: 'home', recipients: null } as Asset, f)).toBe('누구나 받기');
    expect(ruleText({ kind: 'land', no_transfer: true } as Asset, f)).toBe('그대로 두기');
  });
});
