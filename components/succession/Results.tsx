'use client';
import { useEffect, useMemo, useState } from 'react';
import type { Analysis, CorpResult, PlanRow, SplitResult, StoppingResult, Transaction } from '@/lib/succession/types';
import { checkLaw, getLawStatus, runCorporate, runStopping, type LawStatus } from '@/lib/succession/api';
import { EOK, eok, KIND_LABEL, pct, RULE_STATUS, signed, TAX_LABEL } from '@/lib/succession/format';
import { atDeath, plainCase, planName, soft, won } from '@/lib/succession/tone';
import { FanCompare, Ownership, TradeOff, TransactionGraph, type GraphEdge } from './charts';
import Table from './Table';
import TaxSteps from './TaxSteps';
import s from './succession.module.css';

const STATUS: Record<PlanRow['status'], [string, string]> = {
  beneficial: ['더 유리', s.good], not_beneficial: ['실익 없음', s.warn], benchmark: ['비교 기준', ''], rejected: ['제외', s.bad],
};

export function Summary({ r, plan }: { r: Analysis; plan: PlanRow }) {
  const hold = r.plans.find((p) => p.id === r.benchmark_id)!;
  const m = plan.metrics, b = hold.metrics;
  const types = Object.keys(TAX_LABEL).filter((k) => b.tax_by_type[k] || m.tax_by_type[k]);
  const expert = plan.findings.filter((f) => f.level === 'expert_review');
  return (
    <>
      <section className={s.section}>
        <dl className={s.figures}>
          <div><dt>예상 총세금</dt><dd>{eok(m.tax_pv)}</dd><small>그대로 두면 {eok(b.tax_pv)}, 지금 돈 가치</small></div>
          <div><dt>세금 낸 뒤 순자산</dt><dd>{eok(m.wealth_mean)}</dd><small>운이 나쁜 5%는 {eok(m.wealth.p5)} 이하</small></div>
          <div><dt>대출이나 급매가 필요할 확률</dt><dd>{pct(m.p_shortfall)}</dd><small>그대로 두면 {pct(b.p_shortfall)}</small></div>
          <div><dt>부동산을 급히 팔 확률</dt><dd>{pct(m.p_forced_sale)}</dd><small>그대로 두면 {pct(b.p_forced_sale)}</small></div>
        </dl>
        {m.p_shortfall > 0.3 && <p className={s.caution}>이 방법으로도 대출이나 급매가 필요할 확률이 {pct(m.p_shortfall)}예요. 평균 {won(m.max_gap)}, 운이 나쁜 5%는 {won(m.max_gap_p95)} 이상 모자라요. 따로 준비해 두세요.</p>}
      </section>

      {plan.steps.length > 0 && (
        <section className={s.section}>
          <h2>이렇게 진행해요</h2>
          <ol className={s.steps}>{plan.steps.map((x, i) => <li key={i}><time>{x.trigger ? '조건부' : `${x.year}년`}</time><div>{x.text}{x.trigger && <div className={s.note}>{x.trigger}</div>}</div></li>)}</ol>
          {expert.length > 0 && <><h3 style={{ marginTop: 20 }}>세무사에게 확인할 것</h3><ul className={s.list}>{expert.map((f) => <li key={f.message}>{soft(f.message)}{f.law && ` (${f.law})`}</li>)}</ul></>}
          {plan.findings.some((f) => f.level === 'info') && <><h3 style={{ marginTop: 20 }}>꼭 지켜야 할 것</h3><ul className={s.list}>{plan.findings.filter((f) => f.level === 'info').map((f) => <li key={f.message}>{soft(f.message)}{f.law && ` (${f.law})`}</li>)}</ul></>}
        </section>
      )}

      {(plan.config.invest_weight ?? 1) < 1 || (plan.config.dividend_payout ?? 0) > 0 ? <section className={s.section}>
        <h2>돈은 이렇게 굴리는 것으로 봤어요</h2>
        <ul className={s.list}>{(plan.config.invest_weight ?? 1) < 1 && <li>투자하는 돈의 {pct(plan.config.invest_weight)}만 주식 같은 위험자산에 넣고 나머지는 예금 이자로 굴려요. 해마다 이 비중을 맞춰요.</li>}
          {(plan.config.dividend_payout ?? 0) > 0 && r.detail[plan.id]?.transactions.some((t) => t.kind === 'contribution') && <li>법인은 해마다 순이익의 {pct(plan.config.dividend_payout)}를 배당해요.</li>}</ul>
      </section> : null}

      <Funding r={r} plan={plan} />

      {atDeath(plan.config).length > 0 && <section className={s.section}>
        <h2>상속 때는 이렇게 하는 것으로 계산했어요</h2>
        <ul className={s.list}>{atDeath(plan.config).map((q) => <li key={q.short}>{q.text}</li>)}</ul>
      </section>}

      <section className={s.section}>
        <h2>가족 순자산은 이렇게 변해요</h2>
        <p className={s.note}>마지막에 남은 상속세를 내기 전 금액이에요.</p>
        {r.detail[plan.id] ? <FanCompare hold={r.detail[hold.id]} pick={r.detail[plan.id]} pickName="이 방법" />
          : <p className={s.note}>이 전략의 연도별 전망이 없어요.</p>}
      </section>

      <section className={s.section}>
        <h2>세금별로 보면</h2>
        <Table scroll={s.scroll} table={`${s.table} ${s.tight}`} stack={false}>
          <thead><tr><th>세금 (평균 예상)</th><th>그대로 두면</th><th>이 방법</th><th>차이</th></tr></thead>
          <tbody>{types.map((k) => <tr key={k}><td>{TAX_LABEL[k]}</td><td>{eok(b.tax_by_type[k] ?? 0)}</td><td>{eok(m.tax_by_type[k] ?? 0)}</td><td>{signed((m.tax_by_type[k] ?? 0) - (b.tax_by_type[k] ?? 0))}</td></tr>)}</tbody>
        </Table>
      </section>
    </>
  );
}

export function Compare({ r, plan, onPick }: { r: Analysis; plan: PlanRow; onPick: (id: string) => void }) {
  const ok = useMemo(() => r.plans.filter((p) => p.status !== 'rejected').sort((a, b) => a.metrics.tax_pv - b.metrics.tax_pv), [r]);
  const out = r.plans.filter((p) => p.status === 'rejected');
  const [all, setAll] = useState(false);
  const rows = ok.filter((p, i) => all || i < 10 || p.id === plan.id || p.id === r.benchmark_id);
  return (
    <>
      <section className={s.section}>
        <h2>세금과 순자산을 함께 보면</h2>
        <p className={s.note}>후보 {r.meta.evaluations}개를 계산했어요. 가장 좋은 방법이라고 보장하지는 않아요.</p>
        <TradeOff plans={ok} pareto={r.pareto} selected={plan.id} benchmark={r.benchmark_id} onPick={onPick} />
      </section>
      <section className={s.section}>
        <h2>모든 방법</h2>
        <Table scroll={s.scroll} table={s.table}>
          <thead><tr><th>전략</th><th>총세금</th><th>순자산</th><th>그대로 둘 때보다</th><th>운이 나쁜 5%</th><th>대출이나 급매가 필요할 확률</th><th>판정</th></tr></thead>
          <tbody>{rows.map((p) => (
            <tr key={p.id} data-on={p.id === plan.id}>
              <td><button onClick={() => onPick(p.id)}>{planName(p, r.detail, r.names, r.benchmark_id)}</button></td><td>{eok(p.metrics.tax_pv)}</td><td>{eok(p.metrics.wealth_mean)}</td>
              <td>{signed(p.metrics.wealth_vs_hold)}</td><td>{eok(p.metrics.wealth.p5)}</td><td>{pct(p.metrics.p_shortfall)}</td>
              <td className={`${s.tag} ${STATUS[p.status][1]}`}>{STATUS[p.status][0]}</td>
            </tr>))}</tbody></Table>
        {rows.length < ok.length && <button type="button" className={s.plain} style={{ marginTop: 16 }} onClick={() => setAll(true)}>나머지 {ok.length - rows.length}개 보기</button>}
      </section>
      {r.robustness.length > 0 && (!r.reference_id || r.reference_id === plan.id) && (
        <section className={s.section}>
          <h2>예상이 빗나가도 괜찮을까요?</h2>
          <p className={s.note}>이 방법이 그대로 둘 때보다 얼마나 나은지예요.</p>
          <Table scroll={s.scroll} table={s.table}>
            <thead><tr><th>상황</th><th>순자산 차이</th><th>세금 차이</th></tr></thead>
            <tbody>{r.robustness.map((x) => <tr key={x.case}><td>{plainCase(x.case)}</td><td>{signed(x.wealth_vs_hold)}</td><td>{signed(x.tax_vs_hold)}</td></tr>)}</tbody></Table>
        </section>)}
      {r.sequence.length > 0 && (!r.reference_id || r.reference_id === plan.id) && (
        <section className={s.section}>
          <h2>순서를 바꾸면</h2>
          <Table scroll={s.scroll} table={s.table}>
            <thead><tr><th>순서</th><th>총세금</th><th>순자산</th></tr></thead>
            <tbody>{r.sequence.map((x, i) => <tr key={i} data-on={x.is_current}><td>{x.order.join(' → ')}</td><td>{eok(x.tax_pv)}</td><td>{eok(x.wealth)}</td></tr>)}</tbody></Table>
        </section>)}
      {out.length > 0 && (
        <section className={s.section}>
          <h2>이런 방법은 뺐어요</h2>
          <ul className={s.list}>{out.map((p) => <li key={p.id}><b>{p.name}</b>: {p.findings.filter((f) => f.level === 'reject').map((f) => soft(f.message)).join('. ')}</li>)}</ul>
        </section>)}
    </>
  );
}

/** 가족끼리 사고팔 때 사는 사람이 돈을 어떻게 마련하는지 */
function Funding({ r, plan }: { r: Analysis; plan: PlanRow }) {
  const deals = (r.detail[plan.id]?.transactions ?? []).filter((t) => t.kind === 'related_sale' && t.probability > 0.005);
  if (!deals.length) return null;
  return (
    <section className={s.section}>
      <h2>사는 사람은 돈을 이렇게 마련해요</h2>
      {deals.map((t, i) => {
        const bank = t.bank_loan ?? 0, owe = t.family_loan ?? 0, took = t.debt ?? 0;
        const rate = r.family.assets.find((a) => a.id === t.asset)?.loan_rate ?? 0.045;
        return (
          <div key={i} style={{ marginTop: 16 }}>
            <h3>{r.names[t.to ?? '']}: {r.names[t.asset ?? '']} {t.fraction && t.fraction < 0.995 ? `${Math.round(t.fraction * 100)}% ` : ''}매매가 {won(t.price ?? 0)}</h3>
            <ul className={s.list}>
              <li>가진 현금 {won(Math.max(0, (t.cash ?? 0) + (t.acquisition_tax ?? 0) - bank))} (취득세 {won(t.acquisition_tax ?? 0)} 포함)</li>
              <li>은행 대출 {won(bank)}{bank > 0 && `. 이자는 해마다 약 ${won(bank * rate)}`}</li>
              <li>{r.names[t.from ?? '']}에게 나눠 갚을 돈 {won(owe)}{owe > 0 && `. 첫해 원금은 약 ${won(owe * 0.1)}`}</li>
              {took > 1e6 && <li>함께 넘겨받는 대출과 보증금 {won(took)}</li>}
            </ul>
          </div>);
      })}
      <p className={s.note}>소득과 임대료로 갚지 못하는 경우가 많으면 방법에서 뺐어요. 은행 대출은 담보 가치의 {Math.round(((r.family.assumptions.bridge_ltv as number | undefined) ?? 0.4) * 100)}%까지로 가정했고, 은행 심사 결과는 달라질 수 있어요.</p>
    </section>);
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
  if (!d) return <section className={s.section}><p>이 전략의 거래 구조가 없어요. 전략 비교에서 다른 전략을 고르세요.</p></section>;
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
        <h2>돈과 자산이 이렇게 움직여요</h2>
        {edges.length ? <TransactionGraph nodes={nodes} edges={edges} names={r.names} /> : <p>거래가 없는 전략이에요.</p>}
        {first.length > 0 && (
          <Table scroll={s.scroll} table={s.table}>
            <thead><tr><th>거래</th><th>연도</th><th>시가</th><th>넘긴 채무</th><th>증여세</th><th>양도세</th><th>취득세</th>{dividend && <th>의제배당세</th>}<th>실행 확률</th></tr></thead>
            <tbody>{first.map((t, i) => (
              <tr key={i}><td>{i + 1}. {r.names[t.from ?? ''] ?? '외부'} → {r.names[t.to ?? ''] ?? '외부'} {t.asset && !['merge', 'capital_increase', 'capital_reduction', 'contribution'].includes(t.kind) ? r.names[t.asset] : ''} {KIND_LABEL[t.kind]}{dealNote(t) && <div className={s.note}>{dealNote(t)}</div>}</td>
                <td>{t.year}</td><td>{eok(t.market_value ?? t.cash)}</td><td>{eok(t.kind === 'sell' || t.kind === 'borrow' ? 0 : t.debt ?? 0)}</td><td>{eok(t.gift_tax ?? 0, 2)}</td><td>{eok(t.cgt ?? 0, 2)}</td><td>{eok(t.acquisition_tax ?? 0, 2)}</td>{dividend && <td>{eok(t.income_tax ?? 0, 2)}</td>}<td>{pct(t.probability)}</td></tr>))}</tbody></Table>)}
      </section>
      {(d.steps ?? []).length > 0 && <section className={s.section}>
        <h2>세금은 이렇게 계산했어요</h2>
        <p className={s.note}>오늘 가격으로 거래할 때의 계산이에요. 위 표는 여러 미래의 평균이라 조금 다를 수 있어요.</p>
        {d.steps!.map((x, i) => <details key={i} className={s.more} open={i === 0}><summary>{x.year}년 {r.names[x.from]}{x.to ? `에서 ${r.names[x.to]}에게` : ''} {x.asset ? r.names[x.asset] : ''} {x.kind === 'gift' ? '증여세' : '양도세'}</summary><TaxSteps kind={x.kind} rows={x.rows} /></details>)}
      </section>}
      <section className={s.section}>
        <h2>주인이 이렇게 바뀌어요</h2>
        <div className={s.two} style={{ marginTop: 12 }}><Ownership title="지금" own={start} names={r.names} /><Ownership title="실행 후 (상속 전)" own={after} names={r.names} /></div>
      </section>
      <section className={s.section}>
        <h2>가족 전체 재산</h2>
        <p className={s.note}>가족끼리 빌려준 돈과 법인 지분은 합계에서 빼요.</p>
        <Table scroll={s.scroll} table={s.table}>
          <thead><tr><th>{corps.length ? '구성원·법인' : '구성원'}</th>{cols.map((k) => <th key={k}>{COL[k]}</th>)}</tr></thead>
          <tbody>
            {[...r.balance_sheet.members, ...r.balance_sheet.corporations].map((m) => <tr key={String(m.id)}><td>{String(m.name)}</td>{cols.map((k) => <td key={k}>{eok(Number(m[k] ?? 0))}</td>)}</tr>)}
            <tr><td><b>가족 합계</b></td>{cols.map((k) => <td key={k}><b>{k === 'corporate_equity' ? '상계' : eok(r.balance_sheet.consolidated[k])}</b></td>)}</tr>
          </tbody></Table>
      </section>
    </>
  );
}

const Field = ({ label, value, set, step = 1 }: { label: string; value: number; set: (v: number) => void; step?: number }) => (
  <label className={s.field}>{label}<input type="number" step={step} value={value} onChange={(e) => set(Number(e.target.value))} /></label>
);

const POLICY: [keyof SplitResult['policies'], string][] = [['split', '나눠서 가장 좋은 때에'], ['once', '한꺼번에 가장 좋은 때에'], ['now', '지금 모두'], ['decade', '지금 절반, 10년 뒤 절반'], ['never', '상속까지 보유']];

/** 여러 번에 나눠 넘기는 시점 문제의 답 */
function SplitPlan({ x }: { x: SplitResult }) {
  const p = x.policies, gain = p.once.cost - p.split.cost, real = gain > 3 * Math.hypot(p.once.se, p.split.se) && gain > 1e6;
  const rows = x.plan.filter((q) => q.share > 0 || q.mean_share > 0.03);
  return (
    <>
      <h3 style={{ marginTop: 28 }}>나눠서 넘기면 더 나을까요?</h3>
      <p className={s.answer}>{real ? `네, 나눠 넘기면 한꺼번에 넘길 때보다 평균 ${eok(gain, 2)} 더 줄어요.` : '아니요, 나눠도 세금이 더 줄지 않아요.'}</p>
      <Table scroll={s.scroll} table={`${s.table} ${s.tight}`} stack={false}><thead><tr><th>넘기는 방법</th><th>평균 세금 (현재가치)</th></tr></thead>
        <tbody>{POLICY.map(([k, t]) => <tr key={k}><td>{t}</td><td>{eok(p[k].cost, 2)}</td></tr>)}</tbody></Table>
      {rows.length > 0 && <Table scroll={s.scroll} table={s.table}>
        <thead><tr><th>연도</th><th>넘길 몫</th><th style={{ textAlign: 'left' }}>가격이 다르면</th></tr></thead>
        <tbody>{rows.map((q) => { const other = q.if_price.filter((o) => o.share !== q.share); return (
          <tr key={q.year}><td style={{ minWidth: 60 }}>{q.year}</td><td>{q.share ? pct(q.share) : `상황에 따라 (평균 ${pct(q.mean_share)})`}</td>
            <td style={{ textAlign: 'left', whiteSpace: 'normal' }}>{other.length ? other.map((o) => `예상 가격의 ${pct(o.ratio)}면 ${o.share ? `${pct(o.share)} 넘기기` : '기다리기'}`).join(', ') : '가격이 30% 달라도 같아요'}</td></tr>); })}</tbody></Table>}
      <p className={s.note}>자산을 {x.tranches}조각으로 나누고 최근 10년 증여 합산과 상속 시점까지 따진 상태 {x.states.toLocaleString()}개를 거꾸로 풀었어요(multiple stopping).</p>
    </>);
}

export function Timing({ r }: { r: Analysis }) {
  const fam = r.family;
  const pairs = fam.assets.filter((a) => a.kind !== 'home').flatMap((a) => a.holdings.filter((h) => fam.members.some((m) => m.parent_ids.includes(h.owner_id))).map((h) => ({ a, h })));
  const [k, setK] = useState(0);
  const [value, setValue] = useState(4);
  const [to, setTo] = useState('');
  const [x, setX] = useState<StoppingResult | null>(null);
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState(false);
  if (!pairs.length) return <section className={s.section}><p>자녀가 있는 구성원이 가진 자산이 없어요.</p></section>;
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
      <h2>언제 넘기는 게 좋을까요?</h2>
      <p className={s.note}>해마다 가격을 보고 넘길지 기다릴지 계산해요. 세금 낼 돈이 있는지는 따지지 않아요.</p>
      <div className={s.bar}>
        <label className={s.field}>자산<select value={k} onChange={(e) => { setK(Number(e.target.value)); setX(null); }}>{pairs.map((p, i) => <option key={i} value={i}>{p.a.name} ({r.names[p.h.owner_id]})</option>)}</select></label>
        <label className={s.field}>받는 사람<select value={donee.id} onChange={(e) => { setTo(e.target.value); setX(null); }}>{heirs.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></label>
        <Field label="이전할 금액 (억)" value={value} set={setValue} step={0.5} />
        <button className={s.primary} onClick={run} disabled={busy || !(value > 0)}>{busy ? '계산 중' : '시점 계산하기'}</button>
      </div>
      {err && <div className={s.alert}>{err}</div>}
      {x && (<>
        <p className={s.answer}>{x.gift_now_is_optimal ? `지금 넘기는 편이 유리해요. 상속까지 보유하는 것보다 세금이 평균 ${eok(x.saving_vs_never)} 적어요.`
          : x.p_gift_exercised < 0.02 ? '이 가정에서는 증여하지 않고 상속하는 편이 세금이 적어요.' : `기다리는 편이 유리해요. 지금 넘기는 것보다 세금이 평균 ${eok(x.saving_vs_now, 2)} 적어요.`}</p>
        <dl className={s.figures}>
          <div><dt>지금 증여</dt><dd>{eok(x.cost_gift_now, 2)}</dd></div><div><dt>상속까지 보유</dt><dd>{eok(x.cost_never_gift, 2)}</dd></div>
          <div><dt>최적 정책</dt><dd>{eok(x.cost_optimal, 2)}</dd></div><div><dt>다른 방법(LSMC)으로 검산</dt><dd>{eok(x.lsmc_check, 2)}</dd></div>
        </dl>
        <h3 style={{ marginTop: 24 }}>해마다 적용할 규칙</h3>
        {x.rule.slice(0, 11).every((q) => q.always) ? <p className={s.note}>어느 해든, 가격이 얼마든 기다리지 않고 바로 넘기는 편이 세금이 적어요.</p> : <Table scroll={s.scroll} table={s.table}>
          <thead><tr><th>연도</th><th style={{ textAlign: 'left' }}>아직 넘기지 않았다면</th><th>그해에 넘길 확률</th></tr></thead>
          <tbody>{x.rule.slice(0, 11).map((q) => (
            <tr key={q.t}><td style={{ minWidth: 60 }}>{q.year}</td><td style={{ textAlign: 'left', whiteSpace: 'normal' }}>{q.never ? '기다려요' : q.always ? '가격과 관계없이 넘겨요'
              : `가격이 지금의 ${pct(q.gift_if_ratio_from)}~${pct(q.gift_if_ratio_to)}이면 넘겨요`}</td><td>{pct(q.exercise_probability)}</td></tr>))}</tbody></Table>}
        {x.split && <SplitPlan x={x.split} />}
        <ul className={s.list}>{[...x.limits.filter((l) => !(x.split && l.startsWith('한 자산을 한 번에'))), ...(x.split?.limits ?? [])].map((l) => <li key={l}>{soft(l)}</li>)}</ul>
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
      <h2>가족법인이 정말 유리할까요?</h2>
      <p className={s.note}>같은 투자를 일곱 가지 자금구조로 실행해 비교해요. 수익률은 확률분포로 다뤄요.</p>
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
        <p className={s.answer}>{x.corporate_is_better ? `이 조건에서는 '${nm(x.best_corporate)}' 구조가 개인 투자보다 가족 순자산이 평균 ${eok(x.corporate_advantage)} 많아요.`
          : `이 조건에서는 법인이 유리하지 않아요. '${nm(x.best_personal)}'이 가장 좋은 법인 구조보다 평균 ${eok(-x.corporate_advantage)} 나아요.`}</p>
        <Table scroll={s.scroll} table={s.table}>
          <thead><tr><th>구조</th><th>가족 순자산</th><th>다음 세대 몫</th><th>총세금</th><th>IRR (5~95%)</th><th>ROE</th><th>최저 DSCR</th><th>상환 불능</th></tr></thead>
          <tbody>{[...x.structures].sort((a, b) => b.family_wealth_end - a.family_wealth_end).map((q) => (
            <tr key={q.id}><td>{q.name}</td><td>{eok(q.family_wealth_end)}</td><td>{eok(q.next_generation_end)}</td><td>{eok(q.tax_pv)}</td>
              <td>{pct(q.irr_mean, 1)} ({pct(q.irr_p5)}~{pct(q.irr_p95)})</td><td>{pct(q.roe, 1)}</td><td>{q.dscr_min == null ? '-' : q.dscr_min.toFixed(2)}</td><td>{pct(q.p_insolvent)}</td></tr>))}</tbody></Table>
        <p className={s.note} style={{ marginTop: 12 }}>{x.note}.{x.breakeven_growth != null && ` 가장 좋은 법인 구조가 요구수익률 8%를 맞추려면 가격이 해마다 ${pct(x.breakeven_growth, 1)} 이상 올라야 해요.`}</p>
        <ul className={s.list}>{Array.from(new Set(x.structures.flatMap((q) => q.warnings))).map((w) => <li key={w}>{soft(w)}</li>)}</ul>
      </>)}
    </section>
  );
}

/** 법제처 원문과 규칙이 그대로 맞는지 */
export function LawApi() {
  const [x, setX] = useState<LawStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [fail, setFail] = useState('');
  useEffect(() => { getLawStatus().then(setX).catch(() => setX(null)); }, []);
  async function again() {
    setBusy(true); setFail('');
    try {
      await checkLaw();
      for (;;) { await new Promise((r) => setTimeout(r, 1500)); const s = await getLawStatus(); setX(s); if (!s.running) break; }
    } catch (e) { setFail(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  }
  if (!x) return null;
  const day = (d: string) => `${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6)}`;
  return (
    <div className={x.changes.length ? s.caution : undefined} style={{ marginTop: 12 }}>
      <p style={{ margin: 0 }}>{busy || x.running ? '법제처에서 조문을 받고 있어요. 처음에는 몇 분 걸려요.'
        : !x.checked_at ? '법제처 원문을 아직 받지 않았어요.'
          : <>법제처 원문을 {new Date(x.checked_at).toLocaleString('ko-KR', { dateStyle: 'medium', timeStyle: 'short' })}에 확인했어요. 법령 {x.laws}개, 조문 {x.articles}개예요. {x.changes.length ? '규칙을 맞춰 본 뒤 달라진 조문이 있어요.' : '규칙을 맞춰 본 원문과 같아요.'}</>}</p>
      {x.changes.length > 0 && <ul className={s.list}>{x.changes.map((c) => <li key={c.law + c.article + c.effective}>{c.law} {c.article}, {day(c.effective)} 시행{c.number && ` (제${c.number}호)`}</li>)}</ul>}
      {(fail || x.error) && !busy && <p className={s.note} role="alert">{soft(fail || x.error!)}</p>}
      <button type="button" className={`${s.plain} ${s.small}`} style={{ marginTop: 10 }} disabled={busy || x.running} onClick={again}>지금 확인</button>
    </div>
  );
}

export function Evidence({ r }: { r: Analysis }) {
  return (
    <>
      {r.input_warnings.length > 0 && <section className={s.section}>
        <h2>입력값에서 확인할 것</h2>
        <ul className={s.list}>{r.input_warnings.map((w) => <li key={w}>{soft(w)}</li>)}</ul>
      </section>}
      <section className={s.section}>
        <h2>적용한 세법</h2>
        <p className={s.note}>&lsquo;원문 대조&rsquo;는 법령 원문과 숫자를 맞춰 봤다는 뜻이에요. 세무사 검토를 마친 규칙은 아직 없어요. 시행일이 다른 규칙은 거래 연도에 맞춰 적용해요.</p>
        <LawApi />
        <Table scroll={s.scroll} table={s.table}>
          <thead><tr><th>법령</th><th style={{ textAlign: 'left' }}>조문</th><th>시행일</th><th>검증 상태</th><th>출처</th></tr></thead>
          <tbody>{r.rules.map((x) => (
            <tr key={`${x.rule_id}${x.version}`}><td>{x.law}{x.note && <div className={s.note}>{soft(x.note)}</div>}</td><td style={{ textAlign: 'left', whiteSpace: 'normal', minWidth: 120 }}>{x.article}</td>
              <td>{x.effective_from}{x.effective_to && <><br />~ {x.effective_to}</>}</td><td className={x.status === 'pending_review' ? s.warn : ''}>{RULE_STATUS[x.status]}</td>
              <td>{x.source_url ? <a href={x.source_url} target="_blank" rel="noreferrer noopener" style={{ textDecoration: 'underline' }}>보기</a> : '없음'}</td></tr>))}</tbody></Table>
      </section>
      <section className={s.section}>
        <h2>한계</h2>
        <ul className={s.list}>{r.limitations.map((w) => <li key={w}>{soft(w)}</li>)}</ul>
        <p className={s.note} style={{ marginTop: 16 }}>시나리오 {r.meta.scenario_id} · 규칙 {r.meta.rule_version} · 엔진 {r.meta.engine_version} · 경로 {r.meta.paths.toLocaleString()}개 · 전문가 승인 {r.meta.professional_review}</p>
      </section>
    </>
  );
}
