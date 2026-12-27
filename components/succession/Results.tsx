'use client';
import { useEffect, useMemo, useState } from 'react';
import type { Analysis, CorpResult, PlanRow, StoppingResult, Transaction } from '@/lib/succession/types';
import { getLawStatus, runCorporate, runStopping, type LawStatus } from '@/lib/succession/api';
import { EOK, eok, KIND_LABEL, pct, RULE_STATUS, signed, TAX_LABEL } from '@/lib/succession/format';
import { FanCompare, Ownership, TradeOff, TransactionGraph, type GraphEdge } from './charts';
import s from './succession.module.css';

const STATUS: Record<PlanRow['status'], [string, string]> = {
  beneficial: ['유지보다 유리', s.good], not_beneficial: ['실익 없음', s.warn], benchmark: ['비교 기준', ''], rejected: ['제외', s.bad],
};

export function Summary({ r, plan, onPick }: { r: Analysis; plan: PlanRow; onPick: (id: string) => void }) {
  const hold = r.plans.find((p) => p.id === r.benchmark_id)!;
  const m = plan.metrics, b = hold.metrics;
  const end = r.family.assumptions.base_year + r.family.assumptions.horizon;
  const isHold = plan.id === hold.id;
  const types = Object.keys(TAX_LABEL).filter((k) => b.tax_by_type[k] || m.tax_by_type[k]);
  const expert = plan.findings.filter((f) => f.level === 'expert_review');
  return (
    <>
      <section className={s.section}>
        <p className={s.note}>{isHold ? '비교 기준' : plan.name}</p>
        <p className={s.answer}>
          {isHold ? '아무 거래도 하지 않고 상속까지 보유하는 경우입니다.'
            : plan.status === 'beneficial'
              ? `그대로 보유할 때보다 세금은 평균 ${eok(-m.tax_vs_hold)} 줄고, ${end}년 가족 순자산은 평균 ${eok(m.wealth_vs_hold)} 많습니다.`
              : m.wealth_vs_hold < 0
                ? `추천하지 않습니다. 그대로 보유할 때보다 가족 순자산이 평균 ${eok(-m.wealth_vs_hold)} 적습니다.`
                : '추천하지 않습니다. 그대로 보유하는 것보다 분명하게 낫지 않습니다.'}
        </p>
        <dl className={s.figures}>
          <div><dt>기대 총세금(현재가치)</dt><dd>{eok(m.tax_pv)}</dd><small>유지 {eok(b.tax_pv)}</small></div>
          <div><dt>정산 후 순자산</dt><dd>{eok(m.wealth_mean)}</dd><small>나쁜 5% 경우 {eok(m.wealth.p5)} 이하</small></div>
          <div><dt>자금부족을 겪을 확률</dt><dd>{pct(m.p_shortfall)}</dd><small>유지 {pct(b.p_shortfall)}</small></div>
          <div><dt>부동산을 급히 팔 확률</dt><dd>{pct(m.p_forced_sale)}</dd><small>유지 {pct(b.p_forced_sale)}</small></div>
        </dl>
        {m.p_shortfall > 0.3 && <p className={s.caution}>이 전략으로도 자금부족 확률이 {pct(m.p_shortfall)}입니다. 상속세 납부 재원을 따로 준비해야 합니다. 부족액은 평균 {eok(m.max_gap)}, 나쁜 5% 경우 {eok(m.max_gap_p95)} 이상입니다.</p>}
      </section>

      {plan.steps.length > 0 && (
        <section className={s.section}>
          <h2>실행 순서</h2>
          <ol className={s.steps}>{plan.steps.map((x, i) => <li key={i}><time>{x.trigger ? '조건부' : `${x.year}년`}</time><div>{x.text}{x.trigger && <div className={s.note}>{x.trigger}</div>}</div></li>)}</ol>
          {expert.length > 0 && <><h3 style={{ marginTop: 20 }}>전문가 확인이 필요한 부분</h3><ul className={s.list}>{expert.map((f) => <li key={f.message}>{f.message}{f.law && ` (${f.law})`}</li>)}</ul></>}
          {plan.findings.some((f) => f.level === 'info') && <><h3 style={{ marginTop: 20 }}>갖춰야 할 조건</h3><ul className={s.list}>{plan.findings.filter((f) => f.level === 'info').map((f) => <li key={f.message}>{f.message}{f.law && ` (${f.law})`}</li>)}</ul></>}
        </section>
      )}

      <section className={s.section}>
        <h2>목적별 전략</h2>
        <div className={s.scroll}><table className={s.table}>
          <thead><tr><th>목적</th><th style={{ textAlign: 'left' }}>전략</th><th>세금 차이</th><th>순자산 차이</th><th>판정</th></tr></thead>
          <tbody>{r.recommendations.map((x) => {
            const p = r.plans.find((q) => q.id === x.plan_id);
            return (
              <tr key={x.slot} data-on={p?.id === plan.id}>
                <td>{x.title}</td>
                <td style={{ textAlign: 'left', whiteSpace: 'normal', minWidth: 260 }}>{p ? <button onClick={() => onPick(p.id)}>{p.name}</button> : '-'}</td>
                <td>{p ? signed(p.metrics.tax_vs_hold) : '-'}</td><td>{p ? signed(p.metrics.wealth_vs_hold) : '-'}</td>
                <td style={{ whiteSpace: 'normal', minWidth: 120 }}>{x.verdict}</td>
              </tr>);
          })}</tbody></table></div>
      </section>

      <section className={s.section}>
        <h2>가족 순자산 전망</h2>
        <p className={s.note}>기간 말에 남은 상속세를 정산하기 전 금액입니다.</p>
        {r.detail[plan.id] ? <FanCompare hold={r.detail[hold.id]} pick={r.detail[plan.id]} pickName="보고 있는 전략" />
          : <p className={s.note}>이 전략의 연도별 전망이 없습니다.</p>}
      </section>

      <section className={s.section}>
        <h2>어떤 세금이 바뀌나</h2>
        <div className={s.scroll}><table className={s.table}>
          <thead><tr><th>세목 (명목 기대값)</th><th>현재 구조 유지</th><th>보고 있는 전략</th><th>차이</th></tr></thead>
          <tbody>{types.map((k) => <tr key={k}><td>{TAX_LABEL[k]}</td><td>{eok(b.tax_by_type[k] ?? 0)}</td><td>{eok(m.tax_by_type[k] ?? 0)}</td><td>{signed((m.tax_by_type[k] ?? 0) - (b.tax_by_type[k] ?? 0))}</td></tr>)}</tbody>
        </table></div>
      </section>
    </>
  );
}

export function Compare({ r, plan, onPick }: { r: Analysis; plan: PlanRow; onPick: (id: string) => void }) {
  const ok = useMemo(() => r.plans.filter((p) => p.status !== 'rejected').sort((a, b) => a.metrics.tax_pv - b.metrics.tax_pv), [r]);
  const out = r.plans.filter((p) => p.status === 'rejected');
  return (
    <>
      <section className={s.section}>
        <h2>세금과 순자산의 맞바꿈</h2>
        <p className={s.note}>후보 {r.meta.evaluations}개를 계산했습니다. 전역 최적임을 증명한 결과는 아닙니다.</p>
        <TradeOff plans={ok} pareto={r.pareto} selected={plan.id} benchmark={r.benchmark_id} onPick={onPick} />
      </section>
      <section className={s.section}>
        <h2>전체 전략</h2>
        <div className={s.scroll}><table className={s.table}>
          <thead><tr><th>전략</th><th>총세금</th><th>순자산</th><th>유지 대비</th><th>하위 5%</th><th>자금부족</th><th>판정</th></tr></thead>
          <tbody>{ok.map((p) => (
            <tr key={p.id} data-on={p.id === plan.id}>
              <td><button onClick={() => onPick(p.id)}>{p.name}</button></td><td>{eok(p.metrics.tax_pv)}</td><td>{eok(p.metrics.wealth_mean)}</td>
              <td>{signed(p.metrics.wealth_vs_hold)}</td><td>{eok(p.metrics.wealth.p5)}</td><td>{pct(p.metrics.p_shortfall)}</td>
              <td className={`${s.tag} ${STATUS[p.status][1]}`}>{STATUS[p.status][0]}</td>
            </tr>))}</tbody></table></div>
      </section>
      {r.robustness.length > 0 && (
        <section className={s.section}>
          <h2>가정이 틀렸을 때</h2>
          <p className={s.note}>균형 전략에서 같은 상황의 보유 전략을 뺀 값입니다.</p>
          <div className={s.scroll}><table className={s.table}>
            <thead><tr><th>상황</th><th>순자산 차이</th><th>세금 차이</th></tr></thead>
            <tbody>{r.robustness.map((x) => <tr key={x.case}><td>{x.case}</td><td>{signed(x.wealth_vs_hold)}</td><td>{signed(x.tax_vs_hold)}</td></tr>)}</tbody></table></div>
        </section>)}
      {r.sequence.length > 0 && (
        <section className={s.section}>
          <h2>거래 순서를 바꾸면</h2>
          <div className={s.scroll}><table className={s.table}>
            <thead><tr><th>순서</th><th>총세금</th><th>순자산</th></tr></thead>
            <tbody>{r.sequence.map((x, i) => <tr key={i} data-on={x.is_current}><td>{x.order.join(' → ')}</td><td>{eok(x.tax_pv)}</td><td>{eok(x.wealth)}</td></tr>)}</tbody></table></div>
        </section>)}
      {out.length > 0 && (
        <section className={s.section}>
          <h2>제외한 전략</h2>
          <ul className={s.list}>{out.map((p) => <li key={p.id}><b>{p.name}</b>: {p.findings.filter((f) => f.level === 'reject').map((f) => f.message).join(' ')}</li>)}</ul>
        </section>)}
    </>
  );
}

/** 증자·감자·합병 행에 붙이는 한 줄 설명 */
function dealNote(t: Transaction): string {
  const gain = Math.abs(t.benefit ?? 0) > 1e6 ? ` · 주주 사이에 옮겨간 이익 ${eok(Math.abs(t.benefit!), 2)}` : '';
  if (t.kind === 'merge') return `합병비율 1 : ${(t.price ?? 0).toFixed(3)} · ${(t.qualified ?? 0) > 0.5 ? '적격 가정' : '비적격'}${gain}`;
  if (t.kind === 'capital_increase' || t.kind === 'capital_reduction') return `전체 주식 기준 단가 ${eok(t.price ?? 0)}${gain}`;
  return t.kind === 'contribute' ? gain.replace(' · ', '') : '';
}

export function Structure({ r, plan }: { r: Analysis; plan: PlanRow }) {
  const d = r.detail[plan.id];
  if (!d) return <section className={s.section}><p>이 전략의 거래 구조가 없습니다. 전략 비교에서 다른 전략을 고르세요.</p></section>;
  const shown = d.transactions;
  const first: Transaction[] = [];
  const keys = new Set<string>();
  for (const t of shown) {
    if (t.kind === 'invest') continue;
    const k = `${t.kind}${t.from}${t.to}${t.asset}`;
    if (!keys.has(k) || !plan.steps.some((x) => x.trigger)) first.push(t);
    keys.add(k);
  }
  const depth = (id: string, seen = 0): number => {
    const kids = r.family.members.filter((m) => m.parent_ids.includes(id));
    return kids.length && seen < 6 ? 1 + Math.max(...kids.map((k) => depth(k.id, seen + 1))) : 0;
  };
  const nodes = r.family.members.map((m) => ({ id: m.id, name: m.name, level: Math.max(depth(m.id), m.spouse_id ? depth(m.spouse_id) : 0) }));
  const edges: GraphEdge[] = first.map((t, i) => ({ from: t.from ?? 'OUT', to: t.to ?? 'OUT', label: KIND_LABEL[t.kind] ?? t.kind, order: i + 1 }));
  const corps = r.family.corporations ?? [];
  const start: Record<string, Record<string, number>> = Object.fromEntries([
    ...r.family.assets.map((a) => [a.id, a.holdings] as const), ...corps.map((c) => [`${c.id}_EQ`, c.shareholders] as const),
  ].map(([id, hs]) => [id, Object.fromEntries(hs.map((h) => [h.owner_id, h.share]))]));
  const after = d.ownership_after;
  const dividend = first.some((t) => (t.income_tax ?? 0) > 1);
  const cols = ['real_estate', ...(corps.length ? ['business'] : []), 'financial', 'cash', ...(corps.length ? ['corporate_equity'] : []), 'loans', 'deposits', 'net_worth'];
  const COL: Record<string, string> = { real_estate: '부동산', business: '사업', financial: '금융자산', cash: '현금', corporate_equity: '법인 지분', loans: '대출', deposits: '보증금', net_worth: '순자산' };
  return (
    <>
      <section className={s.section}>
        <h2>거래 그래프</h2>
        {edges.length ? <TransactionGraph nodes={nodes} edges={edges} names={r.names} /> : <p>거래가 없는 전략입니다.</p>}
        {first.length > 0 && (
          <div className={s.scroll}><table className={s.table}>
            <thead><tr><th>거래</th><th>연도</th><th>시가</th><th>넘긴 채무</th><th>증여세</th><th>양도세</th><th>취득세</th>{dividend && <th>의제배당세</th>}<th>실행 확률</th></tr></thead>
            <tbody>{first.map((t, i) => (
              <tr key={i}><td>{i + 1}. {r.names[t.from ?? ''] ?? '외부'} → {r.names[t.to ?? ''] ?? '외부'} {t.asset && !['merge', 'capital_increase', 'capital_reduction', 'contribution'].includes(t.kind) ? r.names[t.asset] : ''} {KIND_LABEL[t.kind]}{dealNote(t) && <div className={s.note}>{dealNote(t)}</div>}</td>
                <td>{t.year}</td><td>{eok(t.market_value ?? t.cash)}</td><td>{eok(t.kind === 'sell' || t.kind === 'borrow' ? 0 : t.debt ?? 0)}</td><td>{eok(t.gift_tax ?? 0, 2)}</td><td>{eok(t.cgt ?? 0, 2)}</td><td>{eok(t.acquisition_tax ?? 0, 2)}</td>{dividend && <td>{eok(t.income_tax ?? 0, 2)}</td>}<td>{pct(t.probability)}</td></tr>))}</tbody></table></div>)}
      </section>
      <section className={s.section}>
        <h2>소유구조 변화</h2>
        <div className={s.two} style={{ marginTop: 12 }}><Ownership title="현재" own={start} names={r.names} /><Ownership title="거래를 모두 실행한 뒤 (상속 전)" own={after} names={r.names} /></div>
      </section>
      <section className={s.section}>
        <h2>연결 재무상태표</h2>
        <p className={s.note}>가족끼리 빌려준 돈과 법인 지분은 합계에서 상계합니다.</p>
        <div className={s.scroll}><table className={s.table}>
          <thead><tr><th>{corps.length ? '구성원·법인' : '구성원'}</th>{cols.map((k) => <th key={k}>{COL[k]}</th>)}</tr></thead>
          <tbody>
            {[...r.balance_sheet.members, ...r.balance_sheet.corporations].map((m) => <tr key={String(m.id)}><td>{String(m.name)}</td>{cols.map((k) => <td key={k}>{eok(Number(m[k] ?? 0))}</td>)}</tr>)}
            <tr><td><b>가족 합계</b></td>{cols.map((k) => <td key={k}><b>{k === 'corporate_equity' ? '상계' : eok(r.balance_sheet.consolidated[k])}</b></td>)}</tr>
          </tbody></table></div>
      </section>
    </>
  );
}

const Field = ({ label, value, set, step = 1 }: { label: string; value: number; set: (v: number) => void; step?: number }) => (
  <label className={s.field}>{label}<input type="number" step={step} value={value} onChange={(e) => set(Number(e.target.value))} /></label>
);

export function Timing({ r }: { r: Analysis }) {
  const fam = r.family;
  const pairs = fam.assets.filter((a) => a.kind !== 'home').flatMap((a) => a.holdings.filter((h) => fam.members.some((m) => m.parent_ids.includes(h.owner_id))).map((h) => ({ a, h })));
  const [k, setK] = useState(0);
  const [value, setValue] = useState(4);
  const [to, setTo] = useState('');
  const [x, setX] = useState<StoppingResult | null>(null);
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState(false);
  if (!pairs.length) return <section className={s.section}><p>자녀가 있는 구성원이 가진 자산이 없습니다.</p></section>;
  const { a, h } = pairs[k];
  const donor = fam.members.find((m) => m.id === h.owner_id)!;
  const up = (id: string, n = 1): Record<string, number> => {
    const m = fam.members.find((q) => q.id === id);
    const out: Record<string, number> = {};
    for (const p of m?.parent_ids ?? []) { out[p] = Math.min(out[p] ?? 9, n); for (const [q, d] of Object.entries(up(p, n + 1))) out[q] = Math.min(out[q] ?? 9, d); }
    return n > 5 ? {} : out;
  };
  const heirs = fam.members.filter((m) => up(m.id)[donor.id]);
  const donee = heirs.find((m) => m.id === to) ?? heirs[heirs.length - 1];

  async function run() {
    setBusy(true); setErr('');
    try {
      const row = r.balance_sheet.members.find((m) => m.id === donor.id)!;
      const amount = Math.round(value * EOK);
      const gap = up(donee.id)[donor.id];
      const recent = fam.prior_gifts.filter((g) => g.donee_id === donee.id && up(donee.id)[g.donor_id] && fam.assumptions.base_year - g.year < 10);
      const used = Math.min(5e7, recent.reduce((q, g) => q + g.amount, 0));
      setX(await runStopping({
        asset_value: amount, other_estate: Math.max(0, Math.round(Number(row.net_worth) - amount)), mu: a.price.mu, sigma: Math.max(0.01, a.price.sigma),
        donor_sex: donor.sex, donor_age: fam.assumptions.base_year - donor.birth_year, donee_is_heir: gap === 1, generation_gap: gap,
        donee_resident: donee.tax_residency === 'KR', spouse_alive: !!donor.spouse_id, n_children: fam.members.filter((m) => m.parent_ids.includes(donor.id)).length,
        deduction_used: used, deduction_reset_year: used ? Math.max(0, ...recent.map((g) => g.year + 10 - fam.assumptions.base_year)) : 0,
        discount_rate: fam.assumptions.discount_rate, base_year: fam.assumptions.base_year,
      }));
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  }
  return (
    <section className={s.section}>
      <h2>한 자산을 언제 넘길까</h2>
      <p className={s.note}>매년 그때까지의 가격만 보고 증여할지 기다릴지 정하는 문제를 풉니다. 납세 재원은 고려하지 않습니다.</p>
      <div className={s.bar}>
        <label className={s.field}>자산<select value={k} onChange={(e) => { setK(Number(e.target.value)); setX(null); }}>{pairs.map((p, i) => <option key={i} value={i}>{p.a.name} ({r.names[p.h.owner_id]})</option>)}</select></label>
        <label className={s.field}>받는 사람<select value={donee.id} onChange={(e) => { setTo(e.target.value); setX(null); }}>{heirs.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></label>
        <Field label="이전할 금액 (억)" value={value} set={setValue} step={0.5} />
        <button className={s.primary} onClick={run} disabled={busy || !(value > 0)}>{busy ? '계산 중' : '최적 시점 계산'}</button>
      </div>
      {err && <div className={s.alert}>{err}</div>}
      {x && (<>
        <p className={s.answer}>{x.gift_now_is_optimal ? `지금 넘기는 편이 유리합니다. 상속까지 보유하는 것보다 세금이 평균 ${eok(x.saving_vs_never)} 적습니다.`
          : x.p_gift_exercised < 0.02 ? '이 가정에서는 증여하지 않고 상속하는 편이 세금이 적습니다.' : `기다리는 편이 유리합니다. 지금 넘기는 것보다 세금이 평균 ${eok(x.saving_vs_now, 2)} 적습니다.`}</p>
        <dl className={s.figures}>
          <div><dt>지금 증여</dt><dd>{eok(x.cost_gift_now, 2)}</dd></div><div><dt>상속까지 보유</dt><dd>{eok(x.cost_never_gift, 2)}</dd></div>
          <div><dt>최적 정책</dt><dd>{eok(x.cost_optimal, 2)}</dd></div><div><dt>다른 방법(LSMC)으로 검산</dt><dd>{eok(x.lsmc_check, 2)}</dd></div>
        </dl>
        <h3 style={{ marginTop: 24 }}>해마다 적용할 규칙</h3>
        <div className={s.scroll}><table className={s.table}>
          <thead><tr><th>연도</th><th style={{ textAlign: 'left' }}>아직 넘기지 않았다면</th><th>그해에 넘길 확률</th></tr></thead>
          <tbody>{x.rule.slice(0, 11).map((q) => (
            <tr key={q.t}><td style={{ minWidth: 60 }}>{q.year}</td><td style={{ textAlign: 'left', whiteSpace: 'normal' }}>{q.never ? '기다린다' : q.always ? '가격과 관계없이 넘긴다'
              : `가격이 지금의 ${pct(q.gift_if_ratio_from)}~${pct(q.gift_if_ratio_to)}이면 넘긴다`}</td><td>{pct(q.exercise_probability)}</td></tr>))}</tbody></table></div>
        <ul className={s.list}>{x.limits.map((l) => <li key={l}>{l}</li>)}</ul>
      </>)}
    </section>
  );
}

export function Corporate() {
  const [f, setF] = useState({ investment: 10, income_yield: 4, growth_mu: 2.5, growth_sigma: 10, bank_rate: 5, parent_loan_rate: 0, horizon: 15, estate: 40 });
  const [re, setRe] = useState(true);
  const [x, setX] = useState<CorpResult | null>(null);
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState(false);
  const F = (k: keyof typeof f, label: string, step = 0.5) => <Field label={label} value={f[k]} step={step} set={(v) => setF({ ...f, [k]: v })} />;
  async function run() {
    setBusy(true); setErr('');
    try {
      setX(await runCorporate({ investment: Math.round(f.investment * EOK), income_yield: f.income_yield / 100, growth_mu: f.growth_mu / 100, growth_sigma: f.growth_sigma / 100,
        bank_rate: f.bank_rate / 100, parent_loan_rate: f.parent_loan_rate / 100, horizon: f.horizon, parent_marginal_estate_rate: f.estate / 100, is_real_estate: re }));
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  }
  const nm = (id: string) => x?.structures.find((q) => q.id === id)?.name;
  return (
    <section className={s.section}>
      <h2>가족법인이 정말 유리한가</h2>
      <p className={s.note}>같은 투자를 일곱 가지 자금구조로 실행해 비교합니다. 수익률은 확률분포로 다룹니다.</p>
      <div className={s.grid} style={{ marginTop: 16 }}>
        {F('investment', '투자금 (억)', 1)}{F('income_yield', '연 운영수익률 (%)')}{F('growth_mu', '연 가격상승률 (%)')}{F('growth_sigma', '변동성 (%)', 1)}
        {F('bank_rate', '은행 금리 (%)')}{F('parent_loan_rate', '부모 대여 금리 (%)')}{F('horizon', '기간 (년)', 1)}{F('estate', '부모 한계 상속세율 (%)', 10)}
      </div>
      <div className={s.bar}>
        <label className={s.check}><input type="checkbox" checked={re} onChange={(e) => setRe(e.target.checked)} />부동산 투자</label>
        <button className={s.primary} onClick={run} disabled={busy}>{busy ? '계산 중' : '구조 비교'}</button>
      </div>
      {err && <div className={s.alert}>{err}</div>}
      {x && (<>
        <p className={s.answer}>{x.corporate_is_better ? `이 조건에서는 '${nm(x.best_corporate)}' 구조가 개인 투자보다 가족 순자산이 평균 ${eok(x.corporate_advantage)} 많습니다.`
          : `이 조건에서는 법인이 유리하지 않습니다. '${nm(x.best_personal)}'이 가장 좋은 법인 구조보다 평균 ${eok(-x.corporate_advantage)} 낫습니다.`}</p>
        <div className={s.scroll}><table className={s.table}>
          <thead><tr><th>구조</th><th>가족 순자산</th><th>다음 세대 몫</th><th>총세금</th><th>IRR (5~95%)</th><th>ROE</th><th>최저 DSCR</th><th>상환 불능</th></tr></thead>
          <tbody>{[...x.structures].sort((a, b) => b.family_wealth_end - a.family_wealth_end).map((q) => (
            <tr key={q.id}><td>{q.name}</td><td>{eok(q.family_wealth_end)}</td><td>{eok(q.next_generation_end)}</td><td>{eok(q.tax_pv)}</td>
              <td>{pct(q.irr_mean, 1)} ({pct(q.irr_p5)}~{pct(q.irr_p95)})</td><td>{pct(q.roe, 1)}</td><td>{q.dscr_min == null ? '-' : q.dscr_min.toFixed(2)}</td><td>{pct(q.p_insolvent)}</td></tr>))}</tbody></table></div>
        <p className={s.note} style={{ marginTop: 12 }}>{x.note}.{x.breakeven_growth != null && ` 가장 좋은 법인 구조가 요구수익률 8%를 맞추려면 가격이 해마다 ${pct(x.breakeven_growth, 1)} 이상 올라야 합니다.`}</p>
        <ul className={s.list}>{Array.from(new Set(x.structures.flatMap((q) => q.warnings))).map((w) => <li key={w}>{w}</li>)}</ul>
      </>)}
    </section>
  );
}

function LawApi() {
  const [x, setX] = useState<LawStatus | null>(null);
  useEffect(() => { getLawStatus().then(setX).catch(() => setX(null)); }, []);
  if (!x) return null;
  const hits = (x.report?.laws ?? []).flatMap((l) => [{ law: l.law, effective: l.effective, rules: l.rules }, ...l.upcoming.map((u) => ({ law: l.law, ...u }))]).filter((q) => q.rules.length);
  return (
    <div className={hits.length ? s.caution : s.note} style={{ marginTop: 12 }}>
      {!x.configured ? '국가법령정보 API 인증값이 없어 법령 변경을 자동으로 확인하지 않습니다.'
        : !x.report ? '국가법령정보 API 인증값은 있지만 아직 수집하지 않았습니다.'
          : `국가법령정보 API로 ${x.report.checked_at.slice(0, 10)}에 ${x.report.laws.length}개 법령을 확인했습니다.${hits.length ? ' 아래 조문이 바뀌어 규칙을 다시 봐야 합니다.' : ' 규칙에 영향을 주는 변경은 없었습니다.'}`}
      {hits.length > 0 && <ul className={s.list}>{hits.map((h) => <li key={h.law + h.effective}>{h.law} (시행 {h.effective}): {h.rules.join(', ')}</li>)}</ul>}
    </div>
  );
}

export function Evidence({ r }: { r: Analysis }) {
  return (
    <>
      {r.input_warnings.length > 0 && <section className={s.section}>
        <h2>입력값에서 확인할 것</h2>
        <ul className={s.list}>{r.input_warnings.map((w) => <li key={w}>{w}</li>)}</ul>
      </section>}
      <section className={s.section}>
        <h2>적용한 세법</h2>
        <p className={s.note}>&lsquo;원문 대조&rsquo;는 법령 원문과 숫자를 맞춰 봤다는 뜻입니다. 세무사 검토를 마친 규칙은 아직 없습니다. 시행일이 다른 규칙은 거래 연도에 맞춰 적용합니다.</p>
        <LawApi />
        <div className={s.scroll}><table className={s.table}>
          <thead><tr><th>법령</th><th style={{ textAlign: 'left' }}>조문</th><th>시행일</th><th>검증 상태</th><th>출처</th></tr></thead>
          <tbody>{r.rules.map((x) => (
            <tr key={`${x.rule_id}${x.version}`}><td>{x.law}{x.note && <div className={s.note}>{x.note}</div>}</td><td style={{ textAlign: 'left', whiteSpace: 'normal', minWidth: 120 }}>{x.article}</td>
              <td>{x.effective_from}{x.effective_to && <><br />~ {x.effective_to}</>}</td><td className={x.status === 'pending_review' ? s.warn : ''}>{RULE_STATUS[x.status]}</td>
              <td>{x.source_url ? <a href={x.source_url} target="_blank" rel="noreferrer noopener" style={{ textDecoration: 'underline' }}>보기</a> : '없음'}</td></tr>))}</tbody></table></div>
      </section>
      <section className={s.section}>
        <h2>한계</h2>
        <ul className={s.list}>{r.limitations.map((w) => <li key={w}>{w}</li>)}</ul>
        <p className={s.note} style={{ marginTop: 16 }}>시나리오 {r.meta.scenario_id} · 규칙 {r.meta.rule_version} · 엔진 {r.meta.engine_version} · 경로 {r.meta.paths.toLocaleString()}개 · 전문가 승인 {r.meta.professional_review}</p>
      </section>
    </>
  );
}
