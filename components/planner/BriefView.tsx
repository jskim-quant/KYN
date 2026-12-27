'use client';
import type { Analysis, PlanRow } from '@/lib/succession/types';
import { brief } from '@/lib/succession/brief';
import { eok, pct } from '@/lib/succession/format';
import { won } from '@/lib/succession/tone';
import s from './planner.module.css';

/** 고르기 전에 한 번에 보는 요약 */
export default function BriefView({ r, plan, onPick }: { r: Analysis; plan: PlanRow; onPick: (id: string) => void }) {
  const b = brief(r, plan);
  return (
    <section className={s.section} style={{ marginTop: 0 }}>
      <h2>고르기 전에 확인하세요</h2>
      <dl className={s.brief}>
        <div><dt>할 수 있을까요</dt><dd><b>{b.feasible.text}</b>{b.feasible.reasons.length > 0 && <ul className={s.list}>{b.feasible.reasons.map((x) => <li key={x}>{x}</li>)}</ul>}</dd></div>
        <div><dt>필요한 현금</dt><dd><b>{b.cash.text}</b><p>{b.cash.loan > 1e6 ? `그 밖에 은행에서 ${won(b.cash.loan)}을 빌려야 해요.` : '새로 받을 은행 대출은 없어요.'}{b.cash.low != null && ` 운이 나쁜 5%에서는 가족의 현금과 금융자산이 ${won(Math.max(b.cash.low, 0))}까지 줄어요.`}</p></dd></div>
        <div><dt>실패할 가능성</dt><dd><ul className={s.list}>{b.fail.map((x) => <li key={x}>{x}</li>)}</ul></dd></div>
        <div><dt>이렇게 가정했어요</dt><dd><ul className={s.list}>{b.assume.map((x) => <li key={x}>{x}</li>)}</ul></dd></div>
        <div><dt>법적 근거</dt><dd>{b.laws.length ? <ul className={s.list}>{b.laws.map((x) => <li key={x.law + x.article}>{x.url ? <a href={x.url} target="_blank" rel="noreferrer" style={{ textDecoration: 'underline' }}>{x.law} {x.article}</a> : `${x.law} ${x.article}`} <small>{x.checked}</small></li>)}</ul> : '새로 하는 거래가 없어 상속세 규정만 적용해요.'}</dd></div>
        {b.alternatives.length > 0 && <div><dt>대신할 방법</dt><dd><ul className={s.checks} style={{ marginTop: 0 }}>{b.alternatives.map((x) => <li key={x.id}><div><b>{x.name}</b><p>{x.title}: 세금 {eok(x.tax)}, 순자산 {eok(x.wealth)}, 돈이 모자랄 확률 {pct(x.short)}</p></div><button type="button" className={`${s.plain} ${s.small}`} onClick={() => onPick(x.id)}>보기</button></li>)}</ul></dd></div>}
      </dl>
    </section>);
}
