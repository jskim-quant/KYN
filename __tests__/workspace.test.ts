import { describe, expect, it } from 'vitest';
import { readFileSync } from 'fs';
import { checklist } from '@/lib/planner/checklist';
import { draft } from '@/lib/planner/draft';
import type { Selection } from '@/lib/planner/types';
import { DemoStore, samePlan, stateOf } from '@/lib/planner/workspace';
import type { Family, RuleRow } from '@/lib/succession/types';

const sel = (kind = 'related_sale', extra = {}): Selection => ({
  plan: { id: 'P1', name: '계획', status: 'beneficial', steps: [{ year: 2027, text: '매매', trigger: null }], findings: [{ level: 'expert_review', code: 'X', message: '세무사 확인이 필요하다', law: '' }], config: { spouse_share: 'none', installment: true, bridge_loan: false } },
  metrics: { tax_pv: 1e9, tax_vs_hold: -1e8, wealth_vs_hold: 1e8, p_shortfall: 0.1, max_gap: 0 },
  transactions: [{ kind, year: 2027, from: 'A', to: 'B', asset: 'L', probability: 1, rules: ['r1', 'r2'], market_value: 5e8, cgt: 1e7, acquisition_tax: 1e7, bank_loan: 1e8, ...extra }],
  names: { A: '갑', B: '을', L: '토지' }, filing: { gift_months: 3, inheritance_months: 6, inheritance_months_abroad: 9, cgt_months: 2, cgt_burdened_gift_months: 3, share_cgt_months_after_half: 2, acquisition_gift_months: 3, acquisition_paid_days: 60 },
  family_key: 'k', scenario_id: 's', engine_version: 'v', chosen_at: '2026-12-27T00:00:00Z', progress: {},
});
const rule = (id: string, status: RuleRow['status']): RuleRow => ({ rule_id: id, version: 1, law: '소득세법', article: id, effective_from: '2026-01-01', effective_to: null, status, source_url: null, note: '' });

describe('점검표', () => {
  it('거래마다 볼 것, 계산기가 모르는 것, 원문 대조가 안 된 법을 넣는다', () => {
    const keys = checklist(sel(), [rule('r1', 'secondary_checked'), rule('r2', 'text_checked'), rule('r3', 'pending_review')]).map((c) => c.key);
    expect(keys).toEqual(expect.arrayContaining(['finding:X', 'deal:value', 'deal:related_sale', 'money:source', 'money:loan', 'rule:r1', 'law:abuse', 'assume:split']));
    expect(keys).not.toContain('rule:r2'); expect(keys).not.toContain('rule:r3'); expect(new Set(keys).size).toBe(keys.length);
  });
  it('완료 표시만 바뀐 계획은 같은 계획이다', () => {
    expect(samePlan(sel(), { ...sel(), progress: { a: { done: true } }, chosen_at: 'x' })).toBe(true);
    expect(samePlan(sel(), sel('gift_asset'))).toBe(false);
  });
});

describe('예시 검토', () => {
  it('예시에서도 가족은 승인할 수 없고 점검을 마쳐야 승인된다', async () => {
    const d = new DemoStore(), list = checklist(sel());
    const v = await d.save('예시', { selection: sel(), checklist: list, meta: { engine: 'v', scenario: 's', base_year: 2027 } });
    await d.add(v, 'request');
    await expect(d.add(v, 'approve')).rejects.toThrow(/전문가나 검토자만/);
    d.who = 'pro'; await expect(d.add(v, 'approve')).rejects.toThrow(/개 있어요/);
    for (const c of list) await d.add(v, 'check_ok', c.key);
    await d.add(v, 'approve'); expect(stateOf(await d.events())).toBe('approved');
  });
});

describe('말로 조건 바꾸기', () => {
  const f = { members: [{ id: 'a', name: '홍길동' }, { id: 'b', name: '홍길순' }], assets: [{ id: '1', name: '상가', kind: 'commercial' }, { id: '2', name: '상가2', kind: 'commercial' }, { id: '3', name: '예금', kind: 'financial' }], assumptions: { horizon: 20 } } as unknown as Family;
  it('알아들은 것만 바꾼다', () => {
    const d = draft('상가2는 팔지 말고, 상가는 홍길순에게만 주고, 30년 뒤까지 봐줘', f)!;
    expect(d.family.assets[1]).toMatchObject({ no_sale: true }); expect(d.family.assets[0].no_sale).toBeUndefined();
    expect(d.family.assets[0].recipients).toEqual(['b']); expect(d.family.assumptions.horizon).toBe(30); expect(d.changes.length).toBe(3);
    expect(draft('부동산은 팔지 마', f)!.family.assets.map((a) => !!a.no_sale)).toEqual([true, true, false]);
  });
  it('질문은 조건으로 읽지 않는다', () => {
    for (const q of ['증여 공제 한도 알려줘', '연부연납은 몇 년까지 돼?', '10년 안에 증여하면 합산돼?', '상가 팔면 세금 얼마야?', '홍길동에게 3억 증여하면 세금 얼마?']) expect(draft(q, f), q).toBeNull();
  });
});

it('공유 화면과 검토 화면은 외부 주소로 계획을 보내지 않는다', () => {
  for (const x of ['components/planner/Review.tsx', 'components/planner/Ask.tsx', 'app/share/[token]/page.tsx']) expect(readFileSync(x, 'utf8')).not.toMatch(/fetch\(|sendBeacon|openai|anthropic/i);
});
