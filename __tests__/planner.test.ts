import { describe, expect, it } from 'vitest';
import type { Asset, Family, Member } from '@/lib/succession/types';
import { familyKey, generations, issues, netWorth, relationTo, removeParty } from '@/lib/planner/family';
import { assetRow, memberRow, planYear, reconcile } from '@/lib/planner/store';
import { daysAfter, dues, josa, monthsAfterHalfEnd, monthsAfterMonthEnd, tasks } from '@/lib/planner/tasks';
import type { Selection } from '@/lib/planner/types';

const E = 1e8;
const person = (id: string, x: Partial<Member> = {}): Member => ({ id, name: id, birth_year: 1970, sex: 'M', spouse_id: null, parent_ids: [], tax_residency: 'KR', nationality: 'KR',
  cash: E, net_income: 0, taxable_income: 0, living_expense: 0, marriage_year: null, ...x });
const land = (x: Partial<Asset> = {}): Asset => ({ id: 'L', name: '토지', kind: 'land', market_value: 10 * E, tax_value: null, annual_rent: 0, annual_expense: 0, annual_holding_tax: null, loan_rate: 0.04,
  non_business_land: false, no_sale: false, no_transfer: false, price: { kind: 'gbm', mu: 0.03, sigma: 0.1 },
  holdings: [{ owner_id: 'G', share: 1, acquisition_cost: 3 * E, acquisition_year: 2000, loan: 2 * E, deposit: 0 }], ...x });
const fam = (x: Partial<Family> = {}): Family => ({ name: 't', synthetic: true, members: [person('G', { spouse_id: 'H', birth_year: 1945 }), person('H', { spouse_id: 'G' }), person('P', { parent_ids: ['G', 'H'], spouse_id: 'Q' }), person('Q', { spouse_id: 'P', sex: 'F' }),
  person('U', { parent_ids: ['G', 'H'] }), person('C', { parent_ids: ['P', 'Q'] })], assets: [land()], corporations: [], prior_gifts: [], family_loans: [],
  assumptions: { base_year: 2027, horizon: 20, discount_rate: 0.04, mortality: 'life_table' }, ...x } as unknown as Family);
const filing = { gift_months: 3, inheritance_months: 6, inheritance_months_abroad: 9, cgt_months: 2, cgt_burdened_gift_months: 3, share_cgt_months_after_half: 2, acquisition_gift_months: 3, acquisition_paid_days: 60 } as Selection['filing'];

describe('가족 그래프', () => {
  it('자녀 없는 형제를 부모 바로 아랫줄에 둔다', () => {
    expect(generations(fam().members).map((r) => r.map((m) => m.id))).toEqual([['G', 'H'], ['P', 'Q', 'U'], ['C']]);
  });
  it('본인 기준 관계 이름을 찾는다', () => {
    const m = fam().members; const by = (id: string) => m.find((x) => x.id === id)!;
    expect(['H', 'P', 'C', 'Q'].map((id) => relationTo(by('G'), by(id), m))).toEqual(['배우자', '자녀', '손자녀', '며느리']);
    expect(relationTo(by('C'), by('G'), m)).toBe('조부모');
  });
  it('법인을 거친 순자산을 지분대로 나눈다', () => {
    const f = fam({ corporations: [{ id: 'X', name: 'X', founded_year: 2020, cash: 10 * E, paid_in: E, past_net_income: [0, 0, 0], small_family: true, sme: true,
      shareholders: [{ owner_id: 'P', share: 0.6, acquisition_cost: 0, acquisition_year: 2020 }, { owner_id: 'C', share: 0.4, acquisition_cost: 0, acquisition_year: 2020 }] }], family_loans: [{ lender_id: 'G', borrower_id: 'X', principal: 5 * E }] } as Partial<Family>);
    const w = netWorth(f);
    expect(w.G).toBeCloseTo((1 + 10 - 2 + 5) * E); expect(w.P).toBeCloseTo((1 + 3) * E); expect(w.C).toBeCloseTo((1 + 2) * E);
  });
  it('이름만 바꾸면 결과를 버리지 않고, 금액을 바꾸면 버린다', () => {
    const f = fam();
    expect(familyKey({ ...f, assets: [land({ name: '밭' })] })).toBe(familyKey(f));
    expect(familyKey({ ...f, assets: [land({ market_value: 11 * E })] })).not.toBe(familyKey(f));
  });
  it('자산을 가진 사람은 지우지 않고, 지울 때 연결도 정리한다', () => {
    expect(typeof removeParty(fam(), 'G')).toBe('string');
    const out = removeParty(fam({ assets: [land({ recipients: ['P', 'C'] })] }), 'P') as Family;
    expect(out.members.find((m) => m.id === 'C')!.parent_ids).toEqual(['Q']);
    expect(out.assets[0].recipients).toEqual(['C']);
  });
  it('지분 합계가 틀리면 계산을 막는다', () => {
    expect(issues(fam()).some((x) => x.level === 'block')).toBe(false);
    expect(issues(fam({ assets: [land({ holdings: [{ ...land().holdings[0], share: 0.9 }] })] })).some((x) => x.level === 'block')).toBe(true);
  });
});

describe('기존 표와 맞추기', () => {
  const rows = (f: Family) => f.members.map((m) => ({ id: m.id, relation: '기타', ...memberRow(f, m, 2027) }));
  const arows = (f: Family) => f.assets.map((a) => ({ id: a.id, asset_type: '토지', ...assetRow(f, a) }));
  it('바뀐 것이 없으면 저장본을 그대로 쓴다', () => {
    const f = fam({ assets: [land({ market_value: 1_234_567_890, recipients: ['C'] })] });
    const out = reconcile(f, rows(f) as never, arows(f) as never, 2027);
    expect(out.family).toEqual(f); expect(out.notes).toEqual([]);
  });
  it('예전 화면에서 고친 가격만 얹는다', () => {
    const f = fam({ assets: [land({ recipients: ['C'] })] });
    const out = reconcile(f, rows(f) as never, [{ ...arows(f)[0], current_value: 12 }] as never, 2027).family.assets[0];
    expect(out.market_value).toBe(12 * E); expect(out.recipients).toEqual(['C']); expect(out.holdings[0].loan).toBe(2 * E);
  });
  it('4분기에는 이듬해를 첫해로 잡는다', () => {
    expect(planYear(new Date(2026, 8, 30))).toBe(2026); expect(planYear(new Date(2026, 9, 1))).toBe(2027);
  });
});

describe('할 일과 기한', () => {
  it('말일과 반기 말, 취득일부터 센다', () => {
    expect(monthsAfterMonthEnd('2027-03-15', 2)).toBe('2027-05-31');
    expect(monthsAfterMonthEnd('2027-11-30', 3)).toBe('2028-02-29');
    expect(monthsAfterHalfEnd('2027-03-15', 2)).toBe('2027-08-31');
    expect(monthsAfterHalfEnd('2027-09-01', 2)).toBe('2028-02-29');
    expect(daysAfter('2027-01-31', 60)).toBe('2027-04-01');
  });
  it('부담부증여 양도세는 준 사람이 3개월 안에 신고한다', () => {
    const d = dues({ kind: 'burdened_gift', year: 2027, from: 'G', to: 'C', asset: 'L', probability: 1, rules: [], gift_tax: E, cgt: E, acquisition_tax: E }, { G: '조부', C: '손자', L: '토지' }, filing, '2027-03-15');
    expect(d.map((x) => [x.who, x.date])).toEqual([['손자', '2027-06-30'], ['조부', '2027-06-30'], ['손자', '2027-06-30']]);
  });
  it('여러 해로 나뉜 조건부 거래를 하나로 묶는다', () => {
    const t = (year: number, probability: number) => ({ kind: 'sell', year, from: 'G', to: null, asset: 'L', probability, rules: [], cgt: E, fraction: 0.35 });
    const out = tasks({ plan: { id: 'x', name: 'x', status: 'beneficial', findings: [], steps: [{ trigger: '가격이 오르면' }] }, transactions: [t(2027, 0.3), t(2028, 0.2)], names: { G: '조부', L: '토지' }, filing, progress: {} } as unknown as Selection);
    expect(out).toHaveLength(1); expect(out[0].probability).toBeCloseTo(0.5); expect(out[0].title).toBe('조부 토지 매각 (공동소유자와 함께)');
  });
  it('받침에 맞는 조사를 붙인다', () => { expect([josa('조부', '이/가'), josa('아들', '이/가'), josa('손자1', '이/가')]).toEqual(['조부가', '아들이', '손자1이']); });
});
