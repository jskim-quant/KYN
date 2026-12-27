'use client';
import { pct } from '@/lib/succession/format';
import { atDeath, soft, won } from '@/lib/succession/tone';
import { tasks } from '@/lib/planner/tasks';
import { eok } from '@/lib/succession/format';
import type { Payload } from '@/lib/planner/workspace';
import Table from '@/components/succession/Table';
import s from './planner.module.css';

/** 저장된 버전을 그대로 보여 준다. 다시 계산하지 않는다. */
export default function VersionView({ payload }: { payload: Payload }) {
  const x = payload.selection, all = tasks(x), heir = atDeath(x.plan.config);
  const info = x.plan.findings.filter((f) => f.level === 'info');
  return (
    <>
      <dl className={s.facts}>
        <div><dt>평생 낼 세금</dt><dd>{won(x.metrics.tax_pv)}</dd><small>그대로 둘 때보다 {won(-x.metrics.tax_vs_hold)} 적어요</small></div>
        <div><dt>늘어나는 순자산</dt><dd>{won(x.metrics.wealth_vs_hold)}</dd><small>그대로 둘 때와 비교한 평균</small></div>
        <div><dt>대출이나 급매가 필요할 확률</dt><dd>{pct(x.metrics.p_shortfall)}</dd></div>
        <div><dt>계산한 날</dt><dd>{x.chosen_at.slice(0, 10)}</dd><small>엔진 {payload.meta.engine}, 시나리오 {payload.meta.scenario}</small></div>
      </dl>
      {all.length > 0 && <Table scroll={s.scroll} table={s.table}>
        <thead><tr><th>할 일</th><th>시기</th><th>금액</th><th>낼 세금</th></tr></thead>
        <tbody>{all.map((t) => <tr key={t.key}><td>{t.title}</td><td>{t.conditional ? '조건부' : `${t.year}년`}</td><td>{eok(t.amount)}</td>
          <td>{t.dues.length ? t.dues.map((d) => <div key={d.tax}>{d.tax} {eok(d.amount, 2)}</div>) : '-'}</td></tr>)}</tbody></Table>}
      {heir.length > 0 && <><h3 style={{ marginTop: 20 }}>상속이 일어나면</h3><ul className={s.list}>{heir.map((q) => <li key={q.short}>{q.text}</li>)}</ul></>}
      {info.length > 0 && <><h3 style={{ marginTop: 20 }}>꼭 지켜야 할 것</h3><ul className={s.list}>{info.map((f) => <li key={f.message}>{soft(f.message)}{f.law && ` (${f.law})`}</li>)}</ul></>}
    </>);
}
