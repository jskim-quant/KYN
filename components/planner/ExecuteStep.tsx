'use client';
import Link from 'next/link';
import { eok, pct } from '@/lib/succession/format';
import { tasks, type Task } from '@/lib/planner/tasks';
import { usePlanner } from './Provider';
import Table from '@/components/succession/Table';
import s from './planner.module.css';

const day = (iso: string) => { const [y, m, d] = iso.split('-').map(Number); return `${y}년 ${m}월 ${d}일`; };

export default function ExecuteStep() {
  const p = usePlanner();
  const x = p.selection;
  if (!x) return (
    <>
      <h1>아직 고른 전략이 없습니다</h1>
      <p className={s.lead}>전략을 하나 고르면 해마다 할 일, 준비할 서류, 세금 신고 기한이 여기에 정리됩니다.</p>
      <div className={s.bar}><Link href={`${p.base}/plan`} className={s.primary}>{p.fresh ? '전략 고르기' : '전략 비교하기'}</Link></div>
    </>);
  const all = tasks(x);
  const firm = all.filter((t) => !t.conditional), waits = all.filter((t) => t.conditional);
  const done = all.filter((t) => x.progress[t.key]?.done).length;
  const next = all.find((t) => !x.progress[t.key]?.done);
  const expert = x.plan.findings.filter((f) => f.level === 'expert_review');
  const info = x.plan.findings.filter((f) => f.level === 'info');
  const years = Array.from(new Set(firm.map((t) => t.year)));
  const tax = all.reduce((a, t) => a + (t.conditional ? 0 : t.dues.reduce((q, d) => q + d.amount, 0)), 0);
  const stale = x.family_key !== p.key;
  return (
    <>
      <h1>{next ? (next.conditional ? '지금 할 일은 끝났습니다. 조건이 맞을 때까지 기다리세요' : `다음 할 일은 ${next.title}입니다`) : '계획한 일을 모두 마쳤습니다'}</h1>
      <p className={s.lead}>{x.plan.name}. 그대로 보유할 때보다 세금은 평균 {eok(-x.metrics.tax_vs_hold)} 줄고 순자산은 {eok(x.metrics.wealth_vs_hold)} 많아지는 계획입니다.</p>
      {stale && <div className={s.caution}><b>가족·자산이 바뀌었습니다.</b> 이 계획은 바뀌기 전 값으로 계산했습니다. 실행하기 전에 <Link href={`${p.base}/plan`} style={{ textDecoration: 'underline' }}>다시 계산</Link>하세요.</div>}

      <dl className={s.facts}>
        <div><dt>마친 일</dt><dd>{done} / {all.length}</dd></div>
        <div><dt>거래할 때 낼 세금</dt><dd>{eok(tax)}</dd><small>계산 시점 추정치</small></div>
        <div><dt>그래도 자금이 모자랄 확률</dt><dd>{pct(x.metrics.p_shortfall)}</dd><small>{x.metrics.max_gap > 1e6 ? `부족액은 평균 ${eok(x.metrics.max_gap)}` : ''}</small></div>
      </dl>

      {expert.length > 0 && <section className={s.section}>
        <h2>시작하기 전에 세무사에게 확인할 것</h2>
        <ul className={s.list}>{expert.map((f) => <li key={f.message}>{f.message}{f.law && ` (${f.law})`}</li>)}</ul>
      </section>}

      {years.map((y) => (
        <section key={y} className={s.year}><time dateTime={String(y)}>{y}년</time><div>{firm.filter((t) => t.year === y).map((t) => <Item key={t.key} t={t} />)}</div></section>))}
      {waits.length > 0 && <section className={s.year}><strong>조건부</strong><div>
        <p style={{ margin: '0 0 16px' }}>{Array.from(new Set(x.plan.steps.map((q) => q.trigger).filter(Boolean))).join(' ')}</p>
        {waits.map((t) => <Item key={t.key} t={t} />)}</div></section>}

      {info.length > 0 && <section className={s.section}><h2>실행하면서 지킬 것</h2><ul className={s.list}>{info.map((f) => <li key={f.message}>{f.message}{f.law && ` (${f.law})`}</li>)}</ul></section>}
      <section className={s.section}>
        <h2>상속이 일어나면</h2>
        <p className={s.lead} style={{ marginTop: 8 }}>사망한 달의 말일부터 {x.filing.inheritance_months}개월 안에 상속세를 신고합니다. 사망한 사람이나 상속인이 외국에 살면 {x.filing.inheritance_months_abroad}개월입니다. 이 계획은 그때 다시 계산해야 합니다.</p>
      </section>
      <div className={s.bar}>
        <button type="button" className={s.plain} onClick={() => window.print()}>인쇄하기</button>
        <Link href={`${p.base}/plan`} className={s.plain}>다른 전략 보기</Link>
        <button type="button" className={s.quiet} onClick={() => { if (window.confirm('실행 계획과 완료 표시를 지울까요?')) p.drop(); }}>이 계획 그만두기</button>
      </div>
      <p className={s.note} style={{ marginTop: 32 }}>금액은 {x.chosen_at.slice(0, 10)}에 계산한 추정치입니다. 세무사 검토를 받은 계획이 아니며, 신고 기한이 휴일이면 다음 날로 넘어갑니다. 실행 전 세무사에게 확인하세요.</p>
    </>
  );
}

function Item({ t }: { t: Task }) {
  const p = usePlanner();
  const st = p.selection!.progress[t.key] ?? {};
  const debt = t.tx.debt ?? 0;
  return (
    <div className={s.task}>
      <label className={s.taskHead} data-done={!!st.done}>
        <input type="checkbox" checked={!!st.done} onChange={(e) => p.progress(t.key, { done: e.target.checked })} />
        <b>{t.title}</b><span>{eok(t.amount)}</span>
      </label>
      <div className={s.taskBody}>
        {t.conditional && <p className={s.note}>기간 안에 조건이 맞을 확률 {pct(t.probability)}</p>}
        {debt > 1e6 && ['burdened_gift', 'gift_asset', 'related_sale', 'exchange'].includes(t.tx.kind) && <p className={s.note}>빚 {eok(debt)}을 함께 넘깁니다.</p>}
        {(t.dues.length > 0) && <label className={s.field}>실행한 날 (기한 계산용)
          <input type="date" value={st.date ?? ''} onChange={(e) => p.progress(t.key, { date: e.target.value || undefined })} /></label>}
        {t.dues.length > 0 && <Table scroll={s.scroll} table={s.table}>
          <thead><tr><th>낼 세금</th><th>금액</th><th>신고하는 사람</th><th>기한</th></tr></thead>
          <tbody>{t.dues.map((d) => <tr key={d.tax}><td>{d.tax}</td><td>{eok(d.amount, 2)}</td><td>{d.who}</td><td>{d.date ? day(d.date) : d.rule}{d.date && <small>{d.rule}</small>}</td></tr>)}</tbody></Table>}
        {t.prepare.length > 0 && <><h3 style={{ marginTop: 16 }}>준비할 것</h3><ul className={s.list}>{t.prepare.map((q) => <li key={q}>{q}</li>)}</ul></>}
      </div>
    </div>);
}
