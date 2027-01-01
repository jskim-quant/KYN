'use client';
import { useState } from 'react';
import Table from '@/components/succession/Table';
import type { Analysis, CorporateRow } from '@/lib/succession/types';
import { eok, pct, signed } from '@/lib/succession/format';
import { soft, won } from '@/lib/succession/tone';
import s from './planner.module.css';

/** 법인을 만든다면 누구를 주주로, 몇 개로, 얼마를 빌려줄지 */
export default function CorporateDesign({ r, onPick }: { r: Analysis; onPick: (id: string) => void }) {
  const c = r.corporate;
  const best = c?.rows.find((x) => x.plan_id === c.best);
  const [open, setOpen] = useState('');
  if (!c) return null;
  if (!best) return (
    <section className={s.section}><h2>법인을 만든다면</h2><p className={s.lead}>{c.reason}</p></section>);
  const shown = c.rows.find((x) => x.plan_id === open) ?? best;
  const more = c.wealth_vs_personal ?? 0;
  const ref = c.rows.length ? r.plans.find((x) => x.id === c.personal)?.metrics : undefined;
  const near = c.rows.filter((x) => c.close?.includes(x.plan_id));
  const title = c.verdict === 'corporation' ? '법인을 만드는 게 나아요' : c.verdict === 'similar' ? '법인을 만들어도 결과가 비슷해요' : '지금은 법인을 안 만드는 게 나아요';
  return (
    <section className={s.section}>
      <h2>{title}</h2>
      <p className={s.lead} style={{ marginTop: 8 }}>법인을 가장 잘 짜도 법인 없는 최선의 방법보다 가족 순자산이 평균 {won(Math.abs(more))} {more < 0 ? '적어요' : '많아요'}.{more > 0 && c.verdict === 'personal' && ref && best.metrics ? ` 대신 세금은 ${won(best.metrics.tax_vs_hold - ref.tax_vs_hold)} 더 나오고, 대출이나 급매가 필요할 확률이 ${pct(ref.p_shortfall)}에서 ${pct(best.metrics.p_shortfall)}로 바뀌어요.` : ''} 주주와 개수를 바꿔 {c.rows.filter((x) => x.count > 0).length}가지를 비교했어요.</p>
      <h3 style={{ marginTop: 24 }}>{shown === best ? '그래도 만든다면 이렇게' : '보고 있는 구성'}</h3>
      <Shape x={shown} r={r} limit={c.deemed_limit ?? 0} />
      {shown === best && near.length > 0 && <p className={s.note}>{near.map((x) => x.title).slice(0, 3).join(', ')}{near.length > 3 ? ` 외 ${near.length - 3}가지` : ''}도 결과가 거의 같아요. 이 안에서는 세금보다 누가 경영하고 누가 받을지로 정하세요.</p>}
      <div className={s.bar}><button type="button" className={s.plain} disabled={shown.status === 'rejected'} onClick={() => onPick(shown.plan_id)}>이 구성으로 자세히 보기</button></div>
      <h3 style={{ marginTop: 28 }}>비교한 구성</h3>
      <Table scroll={s.scroll} table={s.table}>
        <thead><tr><th>구성</th><th>법인 수</th><th>넣는 돈</th><th>세금</th><th>가족 순자산</th><th>대출이나 급매가 필요할 확률</th><th>결과</th></tr></thead>
        <tbody>{c.rows.map((x) => (
          <tr key={x.plan_id} data-on={x === shown}>
            <td>{x.count ? <button type="button" className={s.quiet} style={{ minHeight: 0, padding: 0 }} onClick={() => setOpen(x.plan_id)}>{x.title}</button> : x.title}</td>
            <td>{x.count || '없음'}</td><td>{x.loan ? eok(x.loan) : '없음'}</td>
            <td>{x.metrics ? signed(x.metrics.tax_vs_hold) : '계산 제외'}</td><td>{x.metrics ? signed(x.metrics.wealth_vs_hold) : '계산 제외'}</td>
            <td>{x.metrics ? pct(x.metrics.p_shortfall) : '계산 제외'}</td>
            <td>{x === best ? '가장 나은 법인' : x.status === 'rejected' ? '어려움' : x.status === 'beneficial' ? '더 유리' : '실익 없음'}</td>
          </tr>))}</tbody>
      </Table>
      <p className={s.note}>세금과 순자산은 그대로 둘 때와의 차이예요. 모두 같은 재원({c.funding})으로 비교했고, 넣는 돈은 구성마다 가장 나은 금액을 골랐어요. 부동산을 사는 구성은 재원이 달라요.</p>
    </section>);
}

function Shape({ x, r, limit }: { x: CorporateRow; r: Analysis; limit: number }) {
  return (
    <>
      {x.corps.map((c) => (
        <div key={c.name} className={s.corp}>
          <div className={s.head}><b>{c.name}</b><span>{x.asset ? `${r.names[x.asset]} 매수, ` : ''}빌려주는 돈 {won(c.loan)}</span></div>
          <div className={s.shares}>{c.shareholders.map((h, i) => <span key={h.id} data-tone={i % 3} style={{ flexGrow: h.share }}>{r.names[h.id]} <strong>{Math.round(h.share * 100)}%</strong></span>)}</div>
        </div>))}
      <ul className={s.list}>
        {x.reason && <li>이 구성은 어려워요. {soft(x.reason)}</li>}
        <li>법인 유지비로 해마다 약 {won(x.annual_cost)}이 들어요. 기장과 신고 비용을 가정한 값이에요.</li>
        {x.deemed > 0 && <li>무이자로 빌려줘 주주 한 사람이 해마다 얻는 이익은 최대 {won(x.deemed)}이에요. {x.deemed >= limit ? `${won(limit)} 이상이라 증여세를 계산에 넣었어요.` : `${won(limit)}보다 적어서 증여세가 없다고 계산했어요.`}</li>}
        {x.count > 1 && <li>여러 법인에 나눠 빌려주면 기준금액을 피하려는 분할로 볼 수 있어요. 법인마다 실제 사업 목적이 따로 있어야 하고, 세무사 확인이 필요해요.</li>}
        <li>주주는 자기 돈으로 출자한 기록이 있어야 해요. 현금이 없는 주주에게는 자본금을 먼저 증여하는 것으로 계산했어요.</li>
      </ul>
    </>);
}
