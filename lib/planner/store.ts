import type { SupabaseClient } from '@supabase/supabase-js';
import type { Asset, Family } from '@/lib/succession/types';
import { fromSupabase, KIND, type AssetRow, type MemberRow } from '@/lib/succession/from-supabase';
import { levels, relationTo } from './family';
import type { Saved, Selection } from './types';

const EOK = 1e8;
const r2 = (won: number) => Math.round(won / 1e6) / 100; // 기존 표는 억원 단위 소수 둘째 자리
export const planYear = (d = new Date()) => d.getFullYear() + (d.getMonth() >= 9 ? 1 : 0);
const MEMBER_COLS = 'id, name, relation, age, annual_income, cash_hold, total_debt';
const ASSET_COLS = 'id, name, asset_type, owner_member_id, current_value, acquisition_cost, acquisition_date, annual_yield_pct, annual_tax, loan_amount, loan_rate_pct, expected_growth_pct';
const TYPE: Record<string, string> = { land: '토지', commercial: '상업용부동산', home: '주거용부동산', financial: '금융자산' };

export const memberRow = (f: Family, m: Family['members'][number], year: number) => ({
  name: m.name, age: year - m.birth_year, annual_income: r2(m.net_income), cash_hold: r2(m.cash),
});
/** 기존 자산 표에 남길 값. 표는 소유자 한 명만 담으므로 지분이 가장 큰 구성원을 적는다. */
export function assetRow(f: Family, a: Asset) {
  const people = a.holdings.filter((h) => f.members.some((m) => m.id === h.owner_id)).sort((x, y) => y.share - x.share);
  const sum = (k: 'loan' | 'acquisition_cost') => a.holdings.reduce((s, h) => s + h[k], 0);
  const yieldPct = a.kind === 'financial' ? Number(a.income_yield ?? 0) * 100 : (a.annual_rent / a.market_value) * 100;
  return {
    name: a.name, owner_member_id: people[0]?.owner_id ?? null, current_value: r2(a.market_value), acquisition_cost: r2(sum('acquisition_cost')),
    acquisition_date: `${a.holdings[0].acquisition_year}-01-01`, annual_yield_pct: Math.round(yieldPct * 100) / 100, annual_tax: r2(a.annual_holding_tax ?? 0),
    loan_amount: r2(sum('loan')), loan_rate_pct: Math.round(a.loan_rate * 1e4) / 100, expected_growth_pct: Math.round(a.price.mu * 1e4) / 100,
  };
}
const near = (a: unknown, b: unknown) => (typeof b === 'number' ? Math.abs(Number(a ?? 0) - b) < 0.0051 : (a ?? null) === (b ?? null));

/** 저장본에 기존 표의 최신 값을 얹는다. 다른 화면에서 고친 값과 새로 넣은 사람·자산이 빠지지 않게 한다. */
export function reconcile(saved: Family, rows: MemberRow[], assets: AssetRow[], year: number): { family: Family; notes: string[] } {
  const seed = fromSupabase(rows, assets, year);
  const notes: string[] = [];
  const members = saved.members.map((m) => {
    const row = rows.find((x) => x.id === m.id);
    if (!row) return m;
    const mine = memberRow(saved, m, year);
    const next = { ...m };
    if (!near(row.name, mine.name)) next.name = row.name;
    if (row.age != null && row.age !== mine.age) next.birth_year = year - row.age;
    if (!near(row.annual_income, mine.annual_income)) next.net_income = Math.round((row.annual_income ?? 0) * EOK);
    if (!near(row.cash_hold, mine.cash_hold)) next.cash = Math.round((row.cash_hold ?? 0) * EOK);
    return next;
  });
  const known = members.map((m) => m.id);
  seed.family.members.filter((m) => !known.includes(m.id)).forEach((m) => { members.push(m); notes.push(`새로 등록된 구성원을 불러왔어요: ${m.name}`); });
  const ids = members.map((m) => m.id);
  members.forEach((m) => { if (m.spouse_id && !ids.includes(m.spouse_id)) m.spouse_id = null; m.parent_ids = m.parent_ids.filter((p) => ids.includes(p)); });

  const list = saved.assets.map((a) => {
    const row = assets.find((x) => x.id === a.id);
    if (!row) return a;
    const mine = assetRow(saved, a);
    const next: Asset = { ...a, price: { ...a.price } };
    if (row.name !== mine.name) next.name = row.name;
    if (!near(row.current_value, mine.current_value) && row.current_value > 0) {
      next.market_value = Math.round(row.current_value * EOK);
      if (a.tax_value) notes.push(`${a.name}: 시장가격이 바뀌었어요. 세법상 평가액도 확인해 주세요.`);
    }
    if (!near(row.expected_growth_pct, mine.expected_growth_pct)) next.price.mu = (row.expected_growth_pct ?? 0) / 100;
    if (a.holdings.length === 1 && !near(row.loan_amount, mine.loan_amount)) next.holdings = [{ ...a.holdings[0], loan: Math.round((row.loan_amount ?? 0) * EOK) }];
    return next;
  });
  const have = list.map((a) => a.id);
  seed.family.assets.filter((a) => !have.includes(a.id) && a.holdings.every((h) => ids.includes(h.owner_id)))
    .forEach((a) => { list.push(a); notes.push(`새로 등록된 자산을 불러왔어요: ${a.name}`); });
  return { family: { ...saved, members, assets: list }, notes };
}

const noTable = (e: { code?: string } | null) => !!e && ['42P01', 'PGRST205', 'PGRST202'].includes(e.code ?? '');
const deviceKey = (fid: string) => `kyn_planner_${fid}`;
function device(fid: string): Saved | null {
  try { return JSON.parse(localStorage.getItem(deviceKey(fid)) ?? 'null'); } catch { return null; }
}

export const forgetDevice = (fid: string) => { try { localStorage.removeItem(deviceKey(fid)); } catch { /* 저장소를 못 쓰는 브라우저 */ } };

export interface Loaded { familyId: string; familyName: string; family: Family; selection: Selection | null; notes: string[]; where: 'account' | 'device' }

export async function loadPlanner(db: SupabaseClient): Promise<Loaded | null> {
  const { data: profile } = await db.from('profiles').select('family_id').single();
  const fid = profile?.family_id as string | undefined;
  if (!fid) return null;
  const year = planYear();
  const [fam, rows, assets, gifts, picks, state] = await Promise.all([
    db.from('families').select('name').eq('id', fid).single(),
    db.from('family_members').select(MEMBER_COLS).eq('family_id', fid),
    db.from('assets').select(ASSET_COLS).eq('family_id', fid),
    db.from('past_gifts').select('from_member_id, to_member_id, amount, gift_date').eq('family_id', fid),
    db.from('transfer_plans').select('asset_id, to_member_id, notes').eq('family_id', fid),
    db.from('planner_state').select('family, selection').eq('family_id', fid).maybeSingle(),
  ]);
  if (rows.error || assets.error) throw new Error('저장된 가족·자산을 불러오지 못했어요. 잠시 후 새로고침해 주세요.');
  if (state.error && !noTable(state.error)) throw new Error('저장된 계획을 불러오지 못했어요. 잠시 후 새로고침해 주세요.');
  const where = state.error ? 'device' as const : 'account' as const;
  const saved = (state.data as Saved | null) ?? device(fid);
  const name = fam.data?.name ?? '우리 가족';
  if (saved?.family) {
    const x = reconcile(saved.family, rows.data as MemberRow[], assets.data as AssetRow[], year);
    return { familyId: fid, familyName: name, family: x.family, selection: saved.selection, notes: x.notes, where };
  }
  const seed = fromSupabase(rows.data as MemberRow[], assets.data as AssetRow[], year);
  const ids = seed.family.members.map((m) => m.id);
  seed.family.prior_gifts = (gifts.data ?? []).filter((g) => ids.includes(g.from_member_id) && ids.includes(g.to_member_id))
    .map((g) => ({ donor_id: g.from_member_id, donee_id: g.to_member_id, year: Number(String(g.gift_date).slice(0, 4)), amount: Math.round(Number(g.amount) * EOK) }));
  seed.family.assets.forEach((a) => {
    const to = (picks.data ?? []).filter((p) => p.asset_id === a.id && ids.includes(p.to_member_id) && String(p.notes ?? '').includes('수증자')).map((p) => p.to_member_id as string);
    if (to.length) a.recipients = Array.from(new Set(to));
  });
  return { familyId: fid, familyName: name, family: { ...seed.family, name }, selection: null, notes: seed.notes, where };
}

/** 계획 저장. 전용 표가 아직 없으면 이 기기에만 남긴다. */
export async function saveState(db: SupabaseClient, fid: string, x: Saved): Promise<'account' | 'device'> {
  const { error } = await db.from('planner_state').upsert({ family_id: fid, family: x.family, selection: x.selection, updated_at: new Date().toISOString() });
  if (!error) { try { localStorage.removeItem(deviceKey(fid)); } catch { /* 저장소를 못 쓰는 브라우저 */ } return 'account'; }
  if (!noTable(error)) throw new Error('저장하지 못했어요. 연결을 확인하고 다시 저장해 주세요.');
  try { localStorage.setItem(deviceKey(fid), JSON.stringify(x)); } catch { throw new Error('이 브라우저에 저장할 수 없어요.'); }
  return 'device';
}

/** 구성원·자산 표에도 같은 값을 남긴다. 화면에서 지운 항목만 지운다. */
export async function saveTables(db: SupabaseClient, fid: string, f: Family, before: Family): Promise<void> {
  const year = planYear();
  const root = f.members.find((m) => before.members[0] && m.id === before.members[0].id) ?? f.members[0];
  const [{ data: rows, error: e1 }, { data: arows, error: e2 }] = await Promise.all([
    db.from('family_members').select('id, relation').eq('family_id', fid), db.from('assets').select('id, asset_type').eq('family_id', fid)]);
  if (e1 || e2) throw new Error('저장하지 못했어요. 연결을 확인하고 다시 저장해 주세요.');
  const self = f.members.find((m) => (rows ?? []).some((r) => r.id === m.id && r.relation === '본인')) ?? root;
  const lv = levels(f.members);
  const jobs: PromiseLike<{ error: unknown }>[] = [];
  for (const m of f.members) {
    const row = memberRow(f, m, year);
    const { error } = (rows ?? []).some((r) => r.id === m.id)
      ? await db.from('family_members').update({ ...row, updated_at: new Date().toISOString() }).eq('id', m.id)
      : await db.from('family_members').insert({ id: m.id, family_id: fid, ...row, relation: self ? relationTo(self, m, f.members) : '기타', generation: self ? lv[m.id] - lv[self.id] : 0 });
    if (error) throw new Error(`${m.name} 정보를 저장하지 못했어요.`);
  }
  for (const a of f.assets) {
    const old = (arows ?? []).find((r) => r.id === a.id);
    const row = assetRow(f, a);
    if (!old && !row.owner_member_id) continue; // 법인이 가진 자산은 계획에만 저장한다
    const type = old && KIND[old.asset_type] === a.kind ? {} : { asset_type: TYPE[a.kind] ?? '기타' };
    jobs.push(old ? db.from('assets').update({ ...row, ...type, updated_at: new Date().toISOString() }).eq('id', a.id)
      : db.from('assets').insert({ id: a.id, family_id: fid, ...row, ...type }));
  }
  const goneA = before.assets.filter((a) => !f.assets.some((x) => x.id === a.id)).map((a) => a.id);
  const goneM = before.members.filter((m) => !f.members.some((x) => x.id === m.id)).map((m) => m.id);
  if (goneA.length) jobs.push(db.from('assets').delete().in('id', goneA));
  if ((await Promise.all(jobs)).some((r) => r.error)) throw new Error('자산 일부를 저장하지 못했어요. 다시 저장해 주세요.');
  if (goneM.length && (await db.from('family_members').delete().in('id', goneM)).error) throw new Error('구성원을 지우지 못했어요. 다시 저장해 주세요.');
}
