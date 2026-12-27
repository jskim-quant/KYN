'use client';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useEffect, useState } from 'react';
import type { PlanRow } from '@/lib/succession/types';
import { signed } from '@/lib/succession/format';
import { planName, won } from '@/lib/succession/tone';
import { goals } from '@/lib/succession/frontier';
import { usePlanner } from './Provider';
import s from './planner.module.css';

/** 누르면 바로 계산을 시작한다. go를 주면 그 화면으로 옮겨 진행 상황을 보여 준다. */
export function FindButton({ go }: { go?: string }) {
  const p = usePlanner();
  const router = useRouter();
  const blocked = p.problems.some((x) => x.level === 'block');
  if (blocked) return <Link href={`${p.base}/family`} className={s.primary}>가족·자산 채우기</Link>;
  return (
    <button type="button" className={s.primary} disabled={!!p.stage || p.saving} onClick={() => { void p.run(); if (go) router.push(`${p.base}${go}`); window.scrollTo({ top: 0 }); }}>
      {p.stage ? '계산하고 있어요' : '줄일 방법 찾기'}</button>);
}

export function Running() {
  const p = usePlanner();
  const [sec, setSec] = useState(0);
  useEffect(() => { const t = setInterval(() => setSec((x) => x + 1), 1000); return () => clearInterval(t); }, []);
  return (
    <div className={s.hero} role="status">
      <h1 data-text>줄일 방법을 찾고 있어요</h1>
      <p className={s.lead}>{p.stage} 중이에요. 보통 2~3분 걸려요. 다른 화면을 봐도 계속 계산해요.</p>
      <div className={`${s.meter} ${s.busy}`} aria-hidden="true"><i /></div>
      <p className={s.note} aria-hidden="true">{sec}초째</p>
      <div className={s.bar}><button type="button" className={s.plain} onClick={p.stop}>계산 멈추기</button></div>
    </div>);
}

/** 계산이 끝난 뒤 실행 화면에서 바로 고른다 */
export function Picker() {
  const p = usePlanner();
  const r = p.done!.result;
  const found: { plan: PlanRow; goals: string[] }[] = [];
  goals(r).forEach((x) => {
    const plan = r.plans.find((q) => q.id === x.plan_id && q.status === 'beneficial');
    if (!plan) return;
    const same = found.find((f) => f.plan.id === plan.id);
    const goal = x.title;
    if (same) same.goals.push(goal); else found.push({ plan, goals: [goal] });
  });
  if (!found.length) return (
    <div className={s.hero}>
      <h1 data-text>지금은 그대로 두는 게 나아요</h1>
      <p className={s.lead}>방법 {r.meta.evaluations}개를 계산했지만 그대로 두는 것보다 뚜렷하게 나은 방법이 없었어요. 그래서 지금 실행할 일도 없어요. 받을 사람이나 팔아도 되는 자산을 바꾸면 결과가 달라질 수 있어요.</p>
      <div className={s.bar}><Link href={`${p.base}/plan`} className={s.primary}>조건 바꾸기</Link></div>
    </div>);
  return (
    <>
      <h1>방법 {found.length}가지 중 하나를 골라 주세요</h1>
      <p className={s.lead}>고르면 할 일, 서류, 신고 기한이 바로 여기에 나와요. 나중에 바꿀 수 있어요.</p>
      {found.map(({ plan, goals }) => (
        <section key={plan.id} className={`${s.section} ${s.choice}`}>
          <div className={s.answer}>
            <p>{goals.join(', ')}</p>
            <h2>{planName(plan, r.detail, r.names, r.benchmark_id)}</h2>
            <b data-good>세금 평균 {won(-plan.metrics.tax_vs_hold)} 줄어요</b>
            <span>가족 순자산 {signed(plan.metrics.wealth_vs_hold)}, 대출이나 급매가 필요할 확률 {Math.round(plan.metrics.p_shortfall * 100)}%. 예상 금액이에요.</span>
          </div>
          <button type="button" className={s.primary} onClick={async () => { await p.choose(plan); window.scrollTo({ top: 0 }); }}>이 방법으로 하기</button>
        </section>))}
      <div className={s.bar}><Link href={`${p.base}/plan`} className={s.plain}>자세히 비교하기</Link></div>
    </>);
}
