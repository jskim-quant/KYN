'use client';
import { useState } from 'react';
import Table from '@/components/succession/Table';
import { FLOW_LABEL, monthly, yearly } from '@/lib/planner/cashflow';
import type { Projection } from '@/lib/planner/types';
import { eok } from '@/lib/succession/format';
import { won } from '@/lib/succession/tone';
import s from './planner.module.css';

export default function CashFlow({ p, name }: { p: Projection; name: (id: string) => string }) {
  const [who, setWho] = useState('');
  const [byMonth, setByMonth] = useState(false);
  const [all, setAll] = useState(false);
  const years = yearly(p, who || null);
  const rows = byMonth ? monthly(years[0]) : all ? years : years.slice(0, 5);
  const cols = FLOW_LABEL.filter(([k]) => years.some((r) => Math.abs(r.items[k] ?? 0) >= 5e5));
  const low = years.find((r) => r.net < -5e5);
  const first = years[0];
  return (
    <section className={s.section}>
      <h2>{first.net < 0 ? `첫해에 현금이 ${won(-first.net)} 줄어요` : `첫해에 현금이 ${won(first.net)} 늘어요`}</h2>
      <p className={s.note}>{low && first.net >= 0 ? `${low.label}부터는 나가는 돈이 더 많아요. ` : ''}아무 거래도 하지 않을 때의 평균 예상이에요. 상속이 일어날 가능성도 들어 있어요.</p>
      <div className={s.head} style={{ marginTop: 16 }}>
        <label className={s.pick}>누구 <select value={who} onChange={(e) => setWho(e.target.value)}><option value="">가족 전체</option>{p.ids.map((id) => <option key={id} value={id}>{name(id)}</option>)}</select></label>
        <div className={s.chips} role="group" aria-label="기간 단위">
          <button type="button" className={s.chip} aria-pressed={!byMonth} onClick={() => setByMonth(false)}>해마다</button>
          <button type="button" className={s.chip} aria-pressed={byMonth} onClick={() => setByMonth(true)}>첫해 월별</button></div>
      </div>
      <Table scroll={s.scroll} table={s.table}>
        <thead><tr><th>기간</th>{cols.map(([k, v]) => <th key={k}>{v}</th>)}<th>늘거나 준 돈</th><th>남은 현금</th></tr></thead>
        <tbody>{rows.map((r) => <tr key={r.label}><td>{r.label}</td>{cols.map(([k]) => <td key={k}>{eok(r.items[k] ?? 0, 2)}</td>)}<td className={r.net < -5e5 ? s.bad : ''}>{eok(r.net, 2)}</td><td>{eok(r.closing, 2)}</td></tr>)}</tbody>
      </Table>
      {!byMonth && years.length > 5 && <button type="button" className={s.quiet} onClick={() => setAll(!all)}>{all ? '5년만 보기' : `${years.length}년 모두 보기`}</button>}
      {byMonth && <p className={s.note}>소득과 생활비는 열두 달로 나누고, 보유세는 7월과 9월, 소득세는 5월에 낸다고 봤어요. 실제 납부일과 다를 수 있어요.</p>}
    </section>);
}
