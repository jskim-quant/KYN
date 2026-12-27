'use client';
import type { Asset, Family, Holding, Member } from '@/lib/succession/types';
import { EOK, eok } from '@/lib/succession/format';
import s from './succession.module.css';

function Num({ label, value, onChange, scale = 1, step = 1, optional = false }: {
  label: string; value: number | null; onChange: (v: number | null) => void; scale?: number; step?: number; optional?: boolean;
}) {
  return (
    <label className={s.field}>{label}
      <input type="number" step={step} defaultValue={value == null ? '' : +(value / scale).toFixed(6)} key={`${label}${value}`}
        placeholder={optional ? '미입력' : undefined}
        onBlur={(e) => {
          const t = e.target.value.trim();
          const v = t === '' ? (optional ? null : 0) : Number(t) * scale;
          if (v !== value) onChange(v == null ? null : scale >= 1e6 ? Math.round(v) : v);
        }} />
    </label>
  );
}
const Check = ({ label, on, set }: { label: string; on: boolean; set: (v: boolean) => void }) => (
  <label className={s.check}><input type="checkbox" checked={on} onChange={(e) => set(e.target.checked)} />{label}</label>
);
const KINDS = { land: '토지', commercial: '상가·건물', home: '주택(실거주)', financial: '금융자산' };
const newId = (p: string) => `${p}_${Date.now().toString(36)}`;

export default function FamilyEditor({ family, onChange }: { family: Family; onChange: (f: Family) => void }) {
  const { members, assets } = family;
  const setM = (i: number, p: Partial<Member>) => onChange({ ...family, members: members.map((m, k) => (k === i ? { ...m, ...p } : m)) });
  const setA = (i: number, p: Partial<Asset>) => onChange({ ...family, assets: assets.map((a, k) => (k === i ? { ...a, ...p } : a)) });
  const setH = (i: number, j: number, p: Partial<Holding>) =>
    setA(i, { holdings: assets[i].holdings.map((h, k) => (k === j ? { ...h, ...p } : h)) });
  const setAss = (p: Record<string, unknown>) => onChange({ ...family, assumptions: { ...family.assumptions, ...p } });
  const name = (id: string) => members.find((m) => m.id === id)?.name ?? '?';

  function setSpouse(i: number, id: string | null) {
    const me = members[i].id;
    onChange({ ...family, members: members.map((m) => {
      if (m.id === me) return { ...m, spouse_id: id };
      if (m.id === id) return { ...m, spouse_id: me };
      return m.spouse_id === me || (id && m.spouse_id === id) ? { ...m, spouse_id: null } : m;
    }) });
  }
  function removeMember(i: number) {
    const id = members[i].id;
    if (assets.some((a) => a.holdings.some((h) => h.owner_id === id))) {
      window.alert('이 구성원이 가진 자산을 먼저 옮기거나 지워 주세요.');
      return;
    }
    onChange({
      ...family,
      members: members.filter((m) => m.id !== id).map((m) => ({ ...m, spouse_id: m.spouse_id === id ? null : m.spouse_id, parent_ids: m.parent_ids.filter((p) => p !== id) })),
      prior_gifts: family.prior_gifts.filter((g) => g.donor_id !== id && g.donee_id !== id),
      family_loans: family.family_loans.filter((l) => l.lender_id !== id && l.borrower_id !== id),
    });
  }

  return (
    <>
      <section className={s.section}>
        <h2>가족</h2>
        <p className={s.note}>금액 단위는 억원입니다. 세법상 거주지는 국적과 따로 적습니다.</p>
        {members.map((m, i) => (
          <details key={m.id} className={s.item}>
            <summary><b>{m.name}</b><span className={s.note}>{m.birth_year}년생 · 현금 {eok(m.cash, 2)} · 거주지 {m.tax_residency}</span></summary>
            <div>
              <div className={s.grid}>
                <label className={s.field}>이름 또는 가명<input value={m.name} onChange={(e) => setM(i, { name: e.target.value })} /></label>
                <Num label="출생연도" value={m.birth_year} onChange={(v) => setM(i, { birth_year: v ?? 1970 })} />
                <label className={s.field}>성별 (기대여명)
                  <select value={m.sex} onChange={(e) => setM(i, { sex: e.target.value as 'M' | 'F' })}><option value="M">남성</option><option value="F">여성</option></select></label>
                <label className={s.field}>세법상 거주지
                  <select value={m.tax_residency} onChange={(e) => setM(i, { tax_residency: e.target.value })}>
                    <option value="KR">한국</option><option value="DE">독일</option><option value="US">미국</option><option value="OTHER">기타 해외</option></select></label>
                <label className={s.field}>배우자
                  <select value={m.spouse_id ?? ''} onChange={(e) => setSpouse(i, e.target.value || null)}>
                    <option value="">없음</option>{members.filter((x) => x.id !== m.id).map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
                {[0, 1].map((k) => (
                  <label key={k} className={s.field}>부모 {k + 1}
                    <select value={m.parent_ids[k] ?? ''} onChange={(e) => {
                      const p = [m.parent_ids[0], m.parent_ids[1]]; p[k] = e.target.value;
                      setM(i, { parent_ids: Array.from(new Set(p.filter(Boolean))) });
                    }}><option value="">없음</option>{members.filter((x) => x.id !== m.id).map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
                ))}
                <Num label="현금" value={m.cash} scale={EOK} step={0.1} onChange={(v) => setM(i, { cash: v ?? 0 })} />
                <Num label="세후 연소득" value={m.net_income} scale={EOK} step={0.01} onChange={(v) => setM(i, { net_income: v ?? 0 })} />
                <Num label="종합소득 과세표준" value={m.taxable_income} scale={EOK} step={0.01} onChange={(v) => setM(i, { taxable_income: v ?? 0 })} />
                <Num label="연 생활비" value={m.living_expense} scale={EOK} step={0.01} onChange={(v) => setM(i, { living_expense: v ?? 0 })} />
                <Num label="혼인(예정) 연도" value={m.marriage_year} optional onChange={(v) => setM(i, { marriage_year: v })} />
              </div>
              <button type="button" className={`${s.plain} ${s.small}`} style={{ marginTop: 12 }} onClick={() => removeMember(i)}>구성원 삭제</button>
            </div>
          </details>
        ))}
        <button type="button" className={s.plain} style={{ marginTop: 12 }} disabled={members.length >= 12} onClick={() => onChange({ ...family, members: [...members, {
          id: newId('m'), name: '새 구성원', birth_year: 1990, sex: 'F', spouse_id: null, parent_ids: [], tax_residency: 'KR', nationality: 'KR',
          cash: 0, net_income: 0, taxable_income: 0, living_expense: 0, marriage_year: null }] })}>구성원 추가</button>
      </section>

      <section className={s.section}>
        <h2>자산과 부채</h2>
        <p className={s.note}>시장가격과 세법상 평가액은 다를 수 있어 따로 받습니다. 상승률은 전망이 아니라 비교용 가정입니다.</p>
        {assets.map((a, i) => (
          <details key={a.id} className={s.item}>
            <summary><b>{a.name}</b><span className={s.note}>{KINDS[a.kind]} · {eok(a.market_value)} · {a.holdings.map((h) => `${name(h.owner_id)} ${(h.share * 100).toFixed(0)}%`).join(', ')}</span></summary>
            <div>
              <div className={s.grid}>
                <label className={s.field}>이름<input value={a.name} onChange={(e) => setA(i, { name: e.target.value })} /></label>
                <label className={s.field}>유형<select value={a.kind} onChange={(e) => setA(i, { kind: e.target.value as Asset['kind'] })}>{Object.entries(KINDS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
                <Num label="시장가격" value={a.market_value} scale={EOK} step={0.5} onChange={(v) => setA(i, { market_value: v || a.market_value })} />
                <Num label="세법상 평가액" value={a.tax_value} scale={EOK} step={0.5} optional onChange={(v) => setA(i, { tax_value: v || null })} />
                <Num label="연 임대수입" value={a.annual_rent} scale={EOK} step={0.01} onChange={(v) => setA(i, { annual_rent: v ?? 0 })} />
                <Num label="연 유지비" value={a.annual_expense} scale={EOK} step={0.01} onChange={(v) => setA(i, { annual_expense: v ?? 0 })} />
                <Num label="연 보유세" value={a.annual_holding_tax} scale={EOK} step={0.01} optional onChange={(v) => setA(i, { annual_holding_tax: v })} />
                <Num label="대출금리 (%)" value={a.loan_rate} scale={0.01} step={0.1} onChange={(v) => setA(i, { loan_rate: v ?? 0 })} />
                <Num label="연 상승률 (%)" value={a.price.mu} scale={0.01} step={0.5} onChange={(v) => setA(i, { price: { ...a.price, mu: v ?? 0 } })} />
                <Num label="연 변동성 (%)" value={a.price.sigma} scale={0.01} step={1} onChange={(v) => setA(i, { price: { ...a.price, sigma: v ?? 0 } })} />
              </div>
              <div className={s.bar} style={{ marginTop: 8 }}>
                {a.kind === 'land' && <Check label="비사업용 토지" on={a.non_business_land} set={(v) => setA(i, { non_business_land: v })} />}
                <Check label="매각 금지" on={a.no_sale} set={(v) => setA(i, { no_sale: v })} />
                <Check label="모든 이전 금지" on={a.no_transfer} set={(v) => setA(i, { no_transfer: v })} />
              </div>
              {a.holdings.map((h, j) => (
                <div key={`${h.owner_id}${j}`} style={{ marginTop: 16 }}>
                  <h3>{name(h.owner_id)} 지분</h3>
                  <div className={s.grid}>
                    <label className={s.field}>소유자<select value={h.owner_id} onChange={(e) => setH(i, j, { owner_id: e.target.value })}>{members.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></label>
                    <Num label="지분 (%)" value={h.share} scale={0.01} step={5} onChange={(v) => setH(i, j, { share: v ?? 0 })} />
                    <Num label="취득가 (지분)" value={h.acquisition_cost} scale={EOK} step={0.5} onChange={(v) => setH(i, j, { acquisition_cost: v ?? 0 })} />
                    <Num label="취득연도" value={h.acquisition_year} onChange={(v) => setH(i, j, { acquisition_year: v ?? 2010 })} />
                    <Num label="대출" value={h.loan} scale={EOK} step={0.5} onChange={(v) => setH(i, j, { loan: v ?? 0 })} />
                    <Num label="임대보증금" value={h.deposit} scale={EOK} step={0.1} onChange={(v) => setH(i, j, { deposit: v ?? 0 })} />
                  </div>
                </div>
              ))}
              <div className={s.bar}>
                <button type="button" className={`${s.plain} ${s.small}`} disabled={a.holdings.length >= members.length} onClick={() => {
                  const free = members.find((m) => !a.holdings.some((h) => h.owner_id === m.id));
                  if (free) setA(i, { holdings: [...a.holdings, { owner_id: free.id, share: 0.1, acquisition_cost: 0, acquisition_year: 2010, loan: 0, deposit: 0 }] });
                }}>공동소유자 추가</button>
                {a.holdings.length > 1 && <button type="button" className={`${s.plain} ${s.small}`} onClick={() => setA(i, { holdings: a.holdings.slice(0, -1) })}>마지막 소유자 빼기</button>}
                <button type="button" className={`${s.plain} ${s.small}`} onClick={() => onChange({ ...family, assets: assets.filter((_, k) => k !== i) })}>자산 삭제</button>
              </div>
            </div>
          </details>
        ))}
        <button type="button" className={s.plain} style={{ marginTop: 12 }} disabled={!members.length || assets.length >= 15} onClick={() => onChange({ ...family, assets: [...assets, {
          id: newId('a'), name: '새 자산', kind: 'commercial', market_value: 5 * EOK, tax_value: null, annual_rent: 0, annual_expense: 0, annual_holding_tax: null,
          loan_rate: 0.045, non_business_land: false, no_sale: false, no_transfer: false, price: { kind: 'gbm', mu: 0.03, sigma: 0.1 },
          holdings: [{ owner_id: members[0].id, share: 1, acquisition_cost: 5 * EOK, acquisition_year: 2015, loan: 0, deposit: 0 }] }] })}>자산 추가</button>
      </section>

      <section className={s.section}>
        <h2>과거 증여</h2>
        <p className={s.note}>10년 안의 증여는 공제와 세율에 합산됩니다. 빠뜨리면 세금이 적게 나옵니다.</p>
        {family.prior_gifts.map((g, i) => {
          const set = (p: Partial<typeof g>) => onChange({ ...family, prior_gifts: family.prior_gifts.map((x, k) => (k === i ? { ...x, ...p } : x)) });
          const who = (k: 'donor_id' | 'donee_id', label: string) => (
            <label className={s.field}>{label}<select value={g[k]} onChange={(e) => set({ [k]: e.target.value })}>{members.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></label>);
          return (
            <div key={i} className={s.bar}>
              {who('donor_id', '준 사람')}{who('donee_id', '받은 사람')}
              <Num label="연도" value={g.year} onChange={(v) => set({ year: v ?? 2020 })} />
              <Num label="금액" value={g.amount} scale={EOK} step={0.1} onChange={(v) => set({ amount: v || g.amount })} />
              <button type="button" className={`${s.plain} ${s.small}`} onClick={() => onChange({ ...family, prior_gifts: family.prior_gifts.filter((_, k) => k !== i) })}>삭제</button>
            </div>);
        })}
        <button type="button" className={s.plain} style={{ marginTop: 12 }} disabled={members.length < 2} onClick={() => onChange({ ...family, prior_gifts: [...family.prior_gifts,
          { donor_id: members[0].id, donee_id: members[members.length - 1].id, year: family.assumptions.base_year - 3, amount: EOK / 2 }] })}>증여 기록 추가</button>
      </section>

      <section className={s.section}>
        <h2>분석 가정</h2>
        <div className={s.grid} style={{ marginTop: 12 }}>
          <Num label="기준연도" value={family.assumptions.base_year} onChange={(v) => setAss({ base_year: v ?? 2027 })} />
          <label className={s.field}>분석 기간
            <select value={family.assumptions.horizon} onChange={(e) => setAss({ horizon: Number(e.target.value) })}>{[5, 10, 20, 30].map((y) => <option key={y} value={y}>{y}년</option>)}</select></label>
          <Num label="할인율 (%)" value={family.assumptions.discount_rate} scale={0.01} step={0.5} onChange={(v) => setAss({ discount_rate: v ?? 0 })} />
          <label className={s.field}>상속 시점
            <select value={String(family.assumptions.mortality ?? 'life_table')} onChange={(e) => setAss({ mortality: e.target.value })}>
              <option value="life_table">생명표 기반 확률</option><option value="stress">조기 상속 (사망력 2배)</option></select></label>
        </div>
      </section>
    </>
  );
}
