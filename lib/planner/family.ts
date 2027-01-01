import type { Asset, Family, Member } from '@/lib/succession/types';

/** 계산 결과에 영향을 주는 입력이 바뀌었는지 비교하는 짧은 열쇠 (보안용 해시가 아니다). */
export function familyKey(f: Family): string {
  const text = JSON.stringify(f, (k, v) => (k === 'name' ? undefined : v && typeof v === 'object' && !Array.isArray(v)
    ? Object.keys(v).sort().reduce<Record<string, unknown>>((o, q) => { o[q] = (v as Record<string, unknown>)[q]; return o; }, {}) : v));
  let h = 5381;
  for (let i = 0; i < text.length; i++) h = ((h * 33) ^ text.charCodeAt(i)) >>> 0;
  return h.toString(36) + text.length.toString(36);
}

/** 가장 아랫세대를 0으로 두고 위로 센 세대. 배우자는 같은 줄에 둔다. */
export function levels(members: Member[]): Record<string, number> {
  const depth = (id: string, seen: string[]): number => {
    if (seen.includes(id)) return 0;
    const kids = members.filter((m) => m.parent_ids.includes(id));
    return kids.length ? 1 + Math.max(...kids.map((k) => depth(k.id, [...seen, id]))) : 0;
  };
  const own: Record<string, number> = {};
  members.forEach((m) => { own[m.id] = depth(m.id, []); });
  // 자녀가 없는 형제도 부모 바로 아랫줄에 놓는다
  for (let pass = 0; pass < members.length; pass++) {
    members.forEach((m) => {
      const up = m.parent_ids.filter((p) => p in own).map((p) => own[p] - 1);
      if (up.length) own[m.id] = Math.max(own[m.id], Math.min(...up));
      if (m.spouse_id && m.spouse_id in own) own[m.id] = own[m.spouse_id] = Math.max(own[m.id], own[m.spouse_id]);
    });
  }
  return own;
}

/** 1세대가 맨 위가 되도록 묶는다. */
export function generations(members: Member[]): Member[][] {
  const lv = levels(members);
  const top = Math.max(0, ...members.map((m) => lv[m.id]));
  const rows: Member[][] = [];
  for (let g = top; g >= 0; g--) {
    const row = members.filter((m) => lv[m.id] === g);
    const out: Member[] = [];
    row.forEach((m) => { if (!out.includes(m)) { out.push(m); const s = row.find((x) => x.id === m.spouse_id); if (s && !out.includes(s)) out.push(s); } });
    if (out.length) rows.push(out);
  }
  return rows;
}

/** 저장된 관계 이름(본인 기준). */
export function relationTo(root: Member, m: Member, all: Member[]): string {
  if (m.id === root.id) return '본인';
  if (m.id === root.spouse_id) return '배우자';
  const by = (id: string | null | undefined) => all.find((x) => x.id === id);
  const childOf = (p: string) => m.parent_ids.includes(p);
  if (childOf(root.id) || (root.spouse_id && childOf(root.spouse_id))) return '자녀';
  if (root.parent_ids.includes(m.id)) return '부모';
  if (root.parent_ids.some((p) => by(p)?.parent_ids.includes(m.id))) return '조부모';
  const kids = all.filter((x) => x.parent_ids.includes(root.id));
  if (kids.some((k) => childOf(k.id))) return '손자녀';
  const spouse = by(m.spouse_id);
  if (spouse && kids.includes(spouse)) return m.sex === 'F' ? '며느리' : '사위';
  return '기타';
}

/** 개인별 순자산. 법인 지분은 법인 순자산에 지분율을 곱한다. */
export function netWorth(f: Family): Record<string, number> {
  const corps = f.corporations ?? [];
  const w: Record<string, number> = {};
  [...f.members, ...corps].forEach((p) => { w[p.id] = p.cash; });
  f.assets.forEach((a) => a.holdings.forEach((h) => { if (h.owner_id in w) w[h.owner_id] += a.market_value * h.share - h.loan - h.deposit; }));
  f.family_loans.forEach((l) => { if (l.lender_id in w) w[l.lender_id] += l.principal; if (l.borrower_id in w) w[l.borrower_id] -= l.principal; });
  const left = [...corps];
  while (left.length) {
    const i = left.findIndex((c) => !left.some((d) => d !== c && d.shareholders.some((h) => h.owner_id === c.id)));
    const c = left.splice(i < 0 ? 0 : i, 1)[0];
    const nav = Math.max(0, w[c.id]);
    c.shareholders.forEach((h) => { if (h.owner_id in w) w[h.owner_id] += nav * h.share; });
  }
  return w;
}

export interface Issue { level: 'block' | 'check'; text: string; at: 'people' | 'assets' | 'corps' }

/** 계산을 막는 입력과, 채우면 결과가 정확해지는 입력. */
export function issues(f: Family): Issue[] {
  const out: Issue[] = [];
  const add = (level: Issue['level'], at: Issue['at'], text: string) => out.push({ level, at, text });
  if (!f.members.length) add('block', 'people', '가족 구성원을 추가해 주세요.');
  else if (!f.members.some((m) => f.members.some((x) => x.parent_ids.includes(m.id)))) add('block', 'people', '부모와 자녀 관계가 없어요. 물려줄 사람과 받을 사람을 이어 주세요.');
  if (!f.assets.length && !(f.corporations ?? []).length) add('block', 'assets', '자산을 하나 이상 추가해 주세요.');
  const whole = (xs: { share: number }[]) => Math.abs(xs.reduce((s, h) => s + h.share, 0) - 1) < 1e-9;
  f.assets.forEach((a) => {
    if (!whole(a.holdings)) add('block', 'assets', `${a.name}: 지분 합계가 100%가 아니에요.`);
    if (a.kind !== 'financial' && a.tax_value == null) add('check', 'assets', `${a.name}: 세법상 평가액이 없어 시장가격으로 계산해요.`);
    if (a.holdings.some((h) => !h.acquisition_cost) && a.kind !== 'financial') add('check', 'assets', `${a.name}: 취득가가 0원이에요. 양도세가 크게 나와요.`);
  });
  (f.corporations ?? []).forEach((c) => {
    if (!whole(c.shareholders)) add('block', 'corps', `${c.name}: 주주 지분 합계가 100%가 아니에요.`);
    if (!c.past_net_income.some(Boolean)) add('check', 'corps', `${c.name}: 최근 순손익이 없어 주식 평가가 낮아질 수 있어요.`);
  });
  f.members.forEach((m) => {
    if (!m.name.trim()) add('block', 'people', '이름이 빈 구성원이 있어요. 이름을 넣어 주세요.');
    if (m.net_income > 0 && !m.living_expense) add('check', 'people', `${m.name}: 생활비가 0원이에요. 현금이 실제보다 많이 쌓여요.`);
    if (m.net_income > 0 && !m.taxable_income) add('check', 'people', `${m.name}: 종합소득 과세표준이 0원이에요. 소득세가 적게 나와요.`);
    if (m.tax_residency !== 'KR') add('check', 'people', `${m.name}: 해외 거주자예요. 외국 세금은 계산하지 않아요.`);
  });
  return out;
}

/** 구성원·법인과 그에 딸린 기록을 지운다. 자산이나 주식을 가지고 있으면 이유를 돌려준다. */
export function removeParty(f: Family, id: string): Family | string {
  const corps = f.corporations ?? [];
  if (f.assets.some((a) => a.holdings.some((h) => h.owner_id === id)) || corps.some((c) => c.shareholders.some((h) => h.owner_id === id))) {
    return '이 사람이나 법인이 가진 자산과 주식을 먼저 옮기거나 지워 주세요.';
  }
  return {
    ...f,
    members: f.members.filter((m) => m.id !== id).map((m) => ({ ...m, spouse_id: m.spouse_id === id ? null : m.spouse_id, parent_ids: m.parent_ids.filter((p) => p !== id) })),
    corporations: corps.filter((c) => c.id !== id).map((c) => (c.succession && [c.succession.founder_id, c.succession.heir_id].includes(id) ? { ...c, succession: null } : c)),
    assets: f.assets.map((a) => ({ ...a, ...(Array.isArray(a.recipients) ? { recipients: a.recipients.filter((r) => r !== id) } : {}), ...(a.cohabit_heir === id ? { cohabit_heir: null, cohabit_since: null } : {}) })),
    prior_gifts: f.prior_gifts.filter((g) => g.donor_id !== id && g.donee_id !== id),
    family_loans: f.family_loans.filter((l) => l.lender_id !== id && l.borrower_id !== id),
  };
}

export const heirsFirst = (a: Asset, f: Family) => {
  const owners = a.holdings.map((h) => h.owner_id);
  const lv = levels(f.members);
  return f.members.filter((m) => !owners.includes(m.id) || owners.length > 1).sort((x, y) => lv[y.id] - lv[x.id]);
};

/** 공장 1: 자녀1만 받기, 팔지 않기 */
export function ruleText(a: Asset, f: Family): string {
  if (a.no_transfer) return '그대로 두기';
  const live = a.kind === 'home' && a.resident !== false;
  const names = Array.isArray(a.recipients) ? a.recipients.map((id) => f.members.find((m) => m.id === id)?.name).filter(Boolean) : null;
  const who = names ? (names.length ? `${names.join('·')}만 받기` : '가족에게 넘기지 않기') : '누구나 받기';
  return `${who}${live ? '' : a.no_sale ? ', 팔지 않기' : ', 팔아도 됨'}`;
}
