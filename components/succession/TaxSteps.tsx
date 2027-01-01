import { taxLines } from '@/lib/succession/steps';
import Table from './Table';
import s from './succession.module.css';

export default function TaxSteps({ kind, rows }: { kind: string; rows: Record<string, number> }) {
  return (
    <Table scroll={s.scroll} table={`${s.table} ${s.tight}`} stack={false}>
      <thead><tr><th>계산 순서</th><th>금액</th></tr></thead>
      <tbody>{taxLines(kind, rows).map((x) => <tr key={x.label}><td>{x.strong ? <b>{x.label}</b> : x.label}{x.law && <div className={s.note}>{x.law}</div>}</td><td>{x.strong ? <b>{x.value}</b> : x.value}</td></tr>)}</tbody>
    </Table>);
}
