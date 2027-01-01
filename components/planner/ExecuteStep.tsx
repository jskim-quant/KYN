'use client';
import Link from 'next/link';
import { useMemo } from 'react';
import { createClient } from '@/lib/supabase';
import { accountStore } from '@/lib/planner/workspace';
import Review, { demoStore } from './Review';
import { eok, pct } from '@/lib/succession/format';
import { atDeath, soft, won } from '@/lib/succession/tone';
import { tasks, type Task } from '@/lib/planner/tasks';
import { FindButton, Picker, Running } from './Finder';
import { usePlanner } from './Provider';
import Table from '@/components/succession/Table';
import s from './planner.module.css';

const day = (iso: string) => { const [y, m, d] = iso.split('-').map(Number); return `${y}년 ${m}월 ${d}일`; };

/** 오늘부터 남은 날 */
const dday = (iso: string) => { const now = new Date(); const n = Math.round((Date.parse(`${iso}T00:00:00Z`) - Date.UTC(now.getFullYear(), now.getMonth(), now.getDate())) / 864e5); return n > 0 ? `D-${n}` : n === 0 ? '오늘까지' : `${-n}일 지남`; };

export default function ExecuteStep() {
  const p = usePlanner();
  const x = p.selection;
  const store = useMemo(() => (p.demo ? demoStore : accountStore(createClient(), p.familyId)), [p.demo, p.familyId]);
  if (!x && p.stage) return <Running />;
  if (!x && p.fresh) return <Picker />;
  if (!x) return (
    <>
      <h1>아직 고른 방법이 없어요</h1>
      <p className={s.lead}>먼저 줄일 방법을 찾고, 하나를 고르면 할 일과 서류, 신고 기한이 여기에 나와요.</p>
      <div className={s.bar}><FindButton /></div>
    </>);
  const all = tasks(x);
  const firm = all.filter((t) => !t.conditional), waits = all.filter((t) => t.conditional);
  const done = all.filter((t) => x.progress[t.key]?.done).length;
  const next = all.find((t) => !x.progress[t.key]?.done);
  const expert = x.plan.findings.filter((f) => f.level === 'expert_review');
  const info = x.plan.findings.filter((f) => f.level === 'info');
  const years = Array.from(new Set(firm.map((t) => t.year)));
  const tax = all.reduce((a, t) => a + (t.conditional ? 0 : t.dues.reduce((q, d) => q + d.amount, 0)), 0);
  const heir = atDeath(x.plan.config);
  const stale = x.family_key !== p.key;
  return (
    <>
      <div className={s.hero}>
      <h1 data-text>{next ? (next.conditional ? <><span>지금 할 일은 끝났어요</span>조건이 맞을 때까지 기다려요</> : <><span>{next.year}년, 다음 할 일</span>{next.title}</>) : all.length ? '계획한 일을 모두 마쳤어요' : <><span>지금 할 거래는 없어요</span>상속 때 이렇게 하면 돼요</>}</h1>
      <p className={s.lead}>{all.length ? '다 마치면' : '이렇게 하면'} 그대로 둘 때보다 세금은 평균 {won(-x.metrics.tax_vs_hold)} 줄고, 순자산은 {won(x.metrics.wealth_vs_hold)} 늘 것으로 예상해요.</p>
      {!all.length && <ul className={s.list}>{heir.map((q) => <li key={q.short}>{q.text}</li>)}</ul>}
      {all.length > 0 && <><div className={s.meter} role="progressbar" aria-label="마친 일" aria-valuemin={0} aria-valuemax={all.length} aria-valuenow={done}><i style={{ width: `${(done / Math.max(1, all.length)) * 100}%` }} /></div>
      <p className={s.note}>{all.length}개 중 {done}개 마쳤어요</p></>}
      {stale && <div className={s.caution}><b>가족·자산이 바뀌었어요.</b> 실행하기 전에 <Link href={`${p.base}/plan`} style={{ textDecoration: 'underline' }}>다시 계산</Link>해 주세요.</div>}

      <dl className={s.facts}>
        {all.length > 0 && <div><dt>거래하며 낼 세금</dt><dd>{won(tax)}</dd><small>예상 금액</small></div>}
        <div><dt>대출이나 급매가 필요할 확률</dt><dd>{pct(x.metrics.p_shortfall)}</dd><small>{x.metrics.max_gap > 1e6 ? `모자란 돈은 평균 ${won(x.metrics.max_gap)}` : ''}</small></div>
      </dl>
      </div>

      {expert.length > 0 && <section className={s.section}>
        <h2>먼저 세무사에게 물어보세요</h2>
        <ul className={s.list}>{expert.map((f) => <li key={f.message}>{soft(f.message)}{f.law && ` (${f.law})`}</li>)}</ul>
      </section>}

      {(p.demo || p.familyId) && <section className={s.section} id="review" style={{ scrollMarginTop: 80 }}><h2>세무사 검토와 승인</h2><p className={s.note}>승인받기 전에는 계산기의 추정이에요. 실제 거래는 승인받은 버전으로 하세요.</p>
        <Review store={store} now={x} family={p.family} shareable /></section>}

      {years.map((y) => (
        <section key={y} className={s.year}><time dateTime={String(y)}>{y}년</time><div>{firm.filter((t) => t.year === y).map((t) => <Item key={t.key} t={t} />)}</div></section>))}
      {waits.length > 0 && <section className={s.year}><strong>{waits.every((t) => t.tx.kind === 'heir_sell') ? '상속 뒤' : '조건부'}</strong><div>
        <p style={{ margin: '0 0 16px' }}>{waits.every((t) => t.tx.kind === 'heir_sell') ? '부모 세대가 모두 떠나고 물려받은 뒤' : Array.from(new Set(x.plan.steps.map((q) => q.trigger).filter(Boolean))).join(' ')}에 실행해요.</p>
        {waits.map((t) => <Item key={t.key} t={t} />)}</div></section>}

      {info.length > 0 && <section className={s.section}><h2>꼭 지켜 주세요</h2><ul className={s.list}>{info.map((f) => <li key={f.message}>{soft(f.message)}{f.law && ` (${f.law})`}</li>)}</ul></section>}
      <section className={s.section}>
        <h2>상속이 일어나면</h2>
        {all.length > 0 && heir.length > 0 && <><p className={s.lead} style={{ marginTop: 8 }}>예상 금액은 상속 때 이렇게 하는 것으로 계산했어요.</p><ul className={s.list}>{heir.map((q) => <li key={q.short}>{q.text}</li>)}</ul></>}
        <p className={s.lead} style={{ marginTop: 8 }}>사망한 달의 말일부터 {x.filing.inheritance_months}개월 안에 상속세를 신고해요. 사망한 사람이나 상속인이 외국에 살면 {x.filing.inheritance_months_abroad}개월이에요. 이 계획은 그때 다시 계산해야 해요.</p>
      </section>
      <div className={s.bar}>
        <button type="button" className={s.plain} onClick={() => window.print()}>인쇄하기</button>
        <Link href={`${p.base}/plan`} className={s.plain}>다른 방법 보기</Link>
        <button type="button" className={s.quiet} onClick={() => { if (window.confirm('실행 계획과 완료 표시를 지울까요?')) p.drop(); }}>이 계획 그만두기</button>
      </div>
      <p className={s.note} style={{ marginTop: 32 }}>금액은 {x.chosen_at.slice(0, 10)}에 계산한 추정치예요. 신고 기한이 휴일이면 다음 날로 넘어가요. 실행 전 세무사에게 확인해 주세요.</p>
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
        <b>{t.title}</b><span>{won(t.amount)}</span>
      </label>
      <div className={s.taskBody}>
        {t.conditional && <p className={s.note}>기간 안에 조건이 맞을 확률 {pct(t.probability)}</p>}
        {debt > 1e6 && ['burdened_gift', 'gift_asset', 'related_sale', 'exchange'].includes(t.tx.kind) && <p className={s.note}>빚 {eok(debt)}을 함께 넘겨요.</p>}
        {t.tx.kind === 'related_sale' && <p className={s.note}>대금은 은행 대출 {won(t.tx.bank_loan ?? 0)}, 파는 사람에게 나눠 갚을 돈 {won(t.tx.family_loan ?? 0)}, 나머지는 사는 사람의 현금으로 내요.</p>}
        {(t.dues.length > 0) && <label className={s.field}>실행한 날을 넣으면 기한을 알려 드려요
          <input type="date" value={st.date ?? ''} onChange={(e) => p.progress(t.key, { date: e.target.value || undefined })} /></label>}
        {t.dues.length > 0 && <Table scroll={s.scroll} table={s.table}>
          <thead><tr><th>낼 세금</th><th>금액</th><th>신고하는 사람</th><th>기한</th></tr></thead>
          <tbody>{t.dues.map((d) => <tr key={d.tax}><td>{d.tax}</td><td>{eok(d.amount, 2)}</td><td>{d.who}</td><td>{d.date ? <>{day(d.date)} <strong>{dday(d.date)}</strong></> : d.rule}{d.date && <small>{d.rule}</small>}</td></tr>)}</tbody></Table>}
        {t.prepare.length > 0 && <><h3 style={{ marginTop: 16 }}>준비할 것</h3><ul className={s.list}>{t.prepare.map((q) => <li key={q}>{q}</li>)}</ul></>}
      </div>
    </div>);
}
