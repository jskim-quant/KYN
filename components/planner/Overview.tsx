'use client';
import Link from 'next/link';
import { eok } from '@/lib/succession/format';
import { generations, netWorth } from '@/lib/planner/family';
import { josa, tasks } from '@/lib/planner/tasks';
import GenerationMap from './GenerationMap';
import { usePlanner } from './Provider';
import Table from '@/components/succession/Table';
import s from './planner.module.css';

export default function Overview() {
  const p = usePlanner();
  const f = p.family!;
  if (!f.members.length) return (
    <>
      <h1>가족과 자산을 넣으면, 지금 상속될 때 낼 세금부터 보여드립니다</h1>
      <p className={s.lead}>그다음 줄일 방법을 비교하고, 고른 방법을 언제 어떻게 실행할지 정리합니다.</p>
      <div className={s.bar}><Link href={`${p.base}/family`} className={s.primary}>가족부터 입력하기</Link></div>
    </>);

  const worth = netWorth(f);
  const total = Object.entries(worth).filter(([id]) => f.members.some((m) => m.id === id)).reduce((a, [, v]) => a + v, 0);
  const snap = p.snapshot;
  const name = (id: string | null) => f.members.find((m) => m.id === id)?.name ?? '';
  const top = generations(f.members)[0].map((m) => m.id);
  const seniors = snap?.deaths.filter((d) => d.tax_both > 0 || d.tax > 0) ?? [];
  const worst = [...seniors].sort((a, b) => b.tax_both - a.tax_both)[0];
  const best = worst && seniors.find((d) => d.id === worst.spouse_id);
  const nameOf = (id: string) => f.assets.find((a) => a.id === id)?.name ?? '';
  return (
    <>
      <h1>{worst ? `지금 이대로 상속되면 세금이 ${eok(worst.tax_both)}입니다`
        : snap ? '지금 상속되어도 낼 세금이 없습니다' : `가족 순자산은 ${eok(total)}입니다`}</h1>
      {worst && <p className={s.lead}>
        {worst.spouse_id ? `${josa(worst.name, '이/가')} 먼저, ${josa(name(worst.spouse_id), '이/가')} 나중에 사망하는 경우입니다.` : `${josa(worst.name, '이/가')} 사망하는 경우입니다.`}
        {best && best.tax_both < worst.tax_both * 0.98 && ` 순서가 반대면 ${eok(best.tax_both)}입니다.`} 오늘 가격과 {snap!.base_year}년 세법으로 계산했습니다.</p>}
      {p.snapshotError && <p className={s.caution}>세금 계산 서버에 연결하지 못해 재산 현황만 보여드립니다. ({p.snapshotError})</p>}

      <NextStep />

      <section className={s.section}>
        <div className={s.head}><h2>재산이 어느 세대에 있나</h2><p className={s.note}>칸의 폭이 순자산입니다. 가족 전체 {eok(total)}</p></div>
        <GenerationMap family={f} worth={worth} />
      </section>

      {snap && seniors.length > 0 && <section className={s.section}>
        <h2>먼저 사망하는 사람에 따라</h2>
        <Table scroll={s.scroll} table={s.table}>
          <thead><tr><th>먼저 사망</th><th>첫 상속세</th><th>배우자 상속까지 합계</th><th>상속재산 중 현금·금융</th><th>첫 상속 때 모자라는 돈</th></tr></thead>
          <tbody>{seniors.map((d) => <tr key={d.id}><td>{d.name}{top.includes(d.id) ? '' : <small>아랫세대</small>}</td><td>{eok(d.tax)}</td><td>{d.spouse_id ? eok(d.tax_both) : '-'}</td>
            <td>{eok(d.liquid)}</td><td className={d.gap > 0 ? s.bad : ''}>{d.gap > 0 ? eok(d.gap) : '없음'}</td></tr>)}</tbody></Table>
        <p className={s.note}>모자라는 돈은 상속재산에 든 현금과 금융자산만으로 세금을 낼 때 기준입니다. 상속세는 10년까지 나눠 낼 수도 있습니다.</p>
      </section>}

      {snap && snap.sales.some((x) => x.tax > 0) && <section className={s.section}>
        <h2>팔아서 세금을 마련한다면</h2>
        <Table scroll={s.scroll} table={s.table}>
          <thead><tr><th>자산</th><th>시장가격</th><th>양도세</th><th>세금 내고 남는 돈</th></tr></thead>
          <tbody>{snap.sales.filter((x) => x.tax > 0).map((x) => <tr key={x.asset + x.owner}><td>{nameOf(x.asset)}<small>{name(x.owner)} 몫</small></td><td>{eok(x.value)}</td><td>{eok(x.tax)}</td><td>{eok(x.value - x.tax)}</td></tr>)}</tbody></Table>
        <p className={s.note}>빚을 갚거나 중개료를 내기 전 금액입니다.</p>
      </section>}
    </>
  );
}

/** 지금 상태에서 할 일 하나 */
function NextStep() {
  const p = usePlanner();
  const block = p.problems.filter((x) => x.level === 'block');
  const todo = p.selection ? tasks(p.selection).filter((t) => !p.selection!.progress[t.key]?.done) : [];
  const [head, body, to, act] = block.length ? ['계산하려면 입력을 채워야 합니다', block[0].text, '/family', '가족·자산 채우기']
    : p.selection && p.selection.family_key !== p.key ? ['가족·자산이 바뀌었습니다', '고른 계획은 바뀌기 전 값으로 계산했습니다. 다시 계산해서 계획이 그대로 맞는지 확인하세요.', '/plan', '다시 계산하기']
      : p.selection && todo.length ? [`다음 할 일: ${todo[0].title}`, `${todo[0].year}년 예정. 남은 일은 ${todo.length}가지입니다.`, '/execute', '실행 계획 보기']
        : p.selection ? ['계획한 일을 모두 마쳤습니다', '가족이나 자산이 달라지면 입력을 고치고 다시 계산하세요.', '/execute', '실행 계획 보기']
          : p.fresh ? ['비교 결과가 나와 있습니다', '실행할 전략을 하나 고르면 연도별 할 일로 바꿔 드립니다.', '/plan', '전략 고르기']
            : ['이 세금을 줄일 수 있는지 확인하세요', '증여, 매매, 대여, 가족법인을 조합해서 그대로 두는 경우와 비교합니다.', '/plan', '전략 비교하기'];
  return <div className={s.next}><div><b>{head}</b><p>{body}</p></div><Link href={`${p.base}${to}`} className={s.primary}>{act}</Link></div>;
}
