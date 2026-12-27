import type { Asset, AssetKind, Family, Holding, Member } from './types';

const EOK = 1e8;
export const KIND: Record<string, AssetKind> = {
  토지: 'land', 농지: 'land', 임야: 'land', 상업용부동산: 'commercial', 오피스텔: 'commercial', 주거용부동산: 'home',
  금융자산: 'financial', 예금채권: 'financial',
};

export interface MemberRow { id: string; name: string; relation: string; age: number | null; annual_income?: number | null; cash_hold?: number | null; total_debt?: number | null }
export interface AssetRow {
  id: string; name: string; asset_type: string; owner_member_id: string | null; current_value: number; acquisition_cost?: number | null;
  acquisition_date?: string | null; annual_yield_pct?: number | null; annual_tax?: number | null; loan_amount?: number | null;
  loan_rate_pct?: number | null; expected_growth_pct?: number | null;
}

/** 기존 KYN 데이터를 승계 엔진 입력으로 바꾼다. 원본에 없는 값은 가정으로 채우고 전부 notes에 남긴다. */
export function fromSupabase(rows: MemberRow[], assets: AssetRow[], baseYear: number): { family: Family; notes: string[] } {
  const notes: string[] = [];
  const of = (r: string) => rows.filter((m) => m.relation === r);
  const [self] = of('본인');
  const [spouse] = of('배우자');
  const parents = of('부모').slice(0, 2);
  const grands = of('조부모').slice(0, 2);
  const kids = of('자녀');
  const grandkids = of('손자녀');
  const used = [self, spouse, ...parents, ...grands, ...kids, ...grandkids].filter(Boolean) as MemberRow[];
  const left = rows.filter((m) => !used.includes(m));
  if (left.length) notes.push(`가족관계를 정할 수 없어 뺀 구성원: ${left.map((m) => m.name).join(', ')}`);
  notes.push('성별 정보가 없어 모두 여성으로 넣었습니다. 기대여명이 달라지니 직접 고쳐 주세요.');
  if (parents.length === 2 || grands.length === 2) notes.push('부모·조부모가 두 명이면 서로 배우자로 보았습니다.');
  if (grandkids.length && kids.length > 1) notes.push(`손자녀는 모두 ${kids[0].name}의 자녀로 넣었습니다.`);
  notes.push('생활비와 종합소득 과세표준이 없어 0원으로 넣었습니다.');

  const ids = (xs: (MemberRow | undefined)[]) => xs.filter((x): x is MemberRow => !!x).map((x) => x.id);
  const spouseOf = new Map<string, string>();
  const couple = (a?: MemberRow, b?: MemberRow) => { if (a && b) { spouseOf.set(a.id, b.id); spouseOf.set(b.id, a.id); } };
  couple(self, spouse); couple(parents[0], parents[1]); couple(grands[0], grands[1]);
  const parentsOf = (m: MemberRow) =>
    m === self ? ids(parents) : m === parents[0] ? ids(grands) : kids.includes(m) ? ids([self, spouse])
      : grandkids.includes(m) ? ids([kids[0]]) : [];

  const members: Member[] = used.map((m) => ({
    id: m.id, name: m.name, birth_year: baseYear - (m.age ?? 40), sex: 'F', spouse_id: spouseOf.get(m.id) ?? null,
    parent_ids: parentsOf(m), tax_residency: 'KR', nationality: 'KR', cash: Math.round((m.cash_hold ?? 0) * EOK),
    net_income: Math.round((m.annual_income ?? 0) * EOK), taxable_income: 0, living_expense: 0, marriage_year: null,
  }));
  const debtors = used.filter((m) => (m.total_debt ?? 0) > 0);
  if (debtors.length) notes.push(`담보가 없는 기타 부채는 옮기지 않았습니다: ${debtors.map((m) => m.name).join(', ')}`);

  const out: Asset[] = [];
  const known = new Set(members.map((m) => m.id));
  for (const a of assets) {
    const kind = KIND[a.asset_type];
    if (!kind || !a.owner_member_id || !known.has(a.owner_member_id) || !(a.current_value > 0)) {
      notes.push(`${a.name}: ${!kind ? `지원하지 않는 자산 유형(${a.asset_type})` : '소유자나 가격이 없음'} — 분석에서 뺐습니다.`);
      continue;
    }
    const mv = Math.round(a.current_value * EOK);
    const h: Holding = {
      owner_id: a.owner_member_id, share: 1, acquisition_cost: Math.round((a.acquisition_cost || a.current_value) * EOK),
      acquisition_year: a.acquisition_date ? Number(a.acquisition_date.slice(0, 4)) : baseYear - 5,
      loan: Math.round((a.loan_amount ?? 0) * EOK), deposit: 0,
    };
    if (!a.acquisition_cost) notes.push(`${a.name}: 취득가가 없어 현재 시가로 넣었습니다. 양도세가 0에 가깝게 나옵니다.`);
    const income = Math.round(mv * (a.annual_yield_pct ?? 0) / 100);
    out.push({
      id: a.id, name: a.name, kind, market_value: mv, tax_value: null, holdings: [h],
      annual_rent: kind === 'financial' ? 0 : income, annual_expense: 0,
      annual_holding_tax: a.annual_tax ? Math.round(a.annual_tax * EOK) : null, loan_rate: (a.loan_rate_pct || 4.5) / 100,
      income_yield: kind === 'financial' ? (a.annual_yield_pct ?? 0) / 100 : 0,
      non_business_land: kind === 'land', no_sale: kind === 'home', no_transfer: false,
      price: { kind: 'gbm', mu: (a.expected_growth_pct ?? 2) / 100, sigma: kind === 'financial' ? 0.12 : 0.1 },
    });
    if (kind === 'land') notes.push(`${a.name}: 비사업용 토지로 넣었습니다. 사업용이면 해제하세요.`);
  }
  return {
    notes,
    family: {
      name: '우리 가족', members, assets: out, corporations: [], prior_gifts: [], family_loans: [], synthetic: false,
      assumptions: { base_year: baseYear, horizon: 20, discount_rate: 0.03 },
    },
  };
}
