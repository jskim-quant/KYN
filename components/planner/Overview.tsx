'use client';
import Link from 'next/link';
import { eok } from '@/lib/succession/format';
import { generations, netWorth } from '@/lib/planner/family';
import { planName, soft, won } from '@/lib/succession/tone';
import { lensOptions } from '@/lib/succession/brief';
import { josa, tasks } from '@/lib/planner/tasks';
import { FanCompare } from '@/components/succession/charts';
import type { Detail } from '@/lib/succession/types';
import CashFlow from './CashFlow';
import GenerationMap from './GenerationMap';
import { FindButton } from './Finder';
import Ask from './Ask';
import { usePlanner } from './Provider';
import Table from '@/components/succession/Table';
import TaxSteps from '@/components/succession/TaxSteps';
import s from './planner.module.css';

export default function Overview() {
  const p = usePlanner();
  const f = p.family!;
  if (!f.members.length) return (
    <>
      <h1>상속세, 지금 얼마인지부터 확인해요</h1>
      <p className={s.lead}>가족과 자산만 넣으면 바로 계산해요. 줄일 방법도 찾아 드려요.</p>
      <div className={s.bar}><Link href={`${p.base}/family`} className={s.primary}>가족 입력하기</Link></div>
    </>);

  const worth = netWorth(f);
  const total = Object.entries(worth).filter(([id]) => f.members.some((m) => m.id === id)).reduce((a, [, v]) => a + v, 0);
  const snap = p.snapshot;
  const name = (id: string | null) => f.members.find((m) => m.id === id)?.name ?? '';
  const top = generations(f.members)[0].map((m) => m.id);
  const seniors = snap?.deaths.filter((d) => d.tax_both > 0 || d.tax > 0) ?? [];
  const worst = [...seniors].sort((a, b) => b.tax_both - a.tax_both)[0];
  const best = worst && seniors.find((d) => d.id === worst.spouse_id);
  const sheet = snap?.balance_sheet.consolidated ?? {};
  const owed = (sheet.loans ?? 0) + (sheet.deposits ?? 0), liquid = (sheet.cash ?? 0) + (sheet.financial ?? 0);
  const far = snap?.projection;
  const res = p.fresh ? p.done!.result : null, first = res && lensOptions(res).map((x) => res.plans.find((q) => q.id === x.plan_id)!).find((q) => q.status === 'beneficial');
  const lead = p.selection ? { name: planName({ ...p.selection.plan } as never, { [p.selection.plan.id]: { transactions: p.selection.transactions } as never }, p.selection.names, ''), cut: -p.selection.metrics.tax_vs_hold }
    : first ? { name: planName(first, res!.detail, res!.names, res!.benchmark_id), cut: -first.metrics.tax_vs_hold } : null;
  const kinds = ([['부동산', sheet.real_estate], ['금융자산', sheet.financial], ['현금', sheet.cash], ['사업', sheet.business]] as [string, number | undefined][]).map(([n, v]) => ({ n, v: v ?? 0 }));

  const party = (id: string) => name(id) || (f.corporations ?? []).find((c) => c.id === id)?.name || '';
  const nameOf = (id: string) => f.assets.find((a) => a.id === id)?.name ?? '';
  return (
    <>
      <div className={s.hero}>
      <h1>{worst ? <><span>지금 상속되면 낼 세금</span>{won(worst.tax_both)}</>
        : snap ? <><span>지금 상속되면 낼 세금</span>없어요</> : <><span>우리 가족 순자산</span>{won(total)}</>}</h1>
      {worst && <p className={s.lead}>
        {worst.spouse_id ? `${josa(worst.name, '이/가')} 먼저 사망하고 ${josa(name(worst.spouse_id), '이/가')} 나중에 사망할 때 예상 금액이에요.` : `${josa(worst.name, '이/가')} 사망할 때 예상 금액이에요.`}
        {best && best.tax_both < worst.tax_both * 0.98 && ` 순서가 반대면 ${won(best.tax_both)}이에요.`} 오늘 가격과 {snap!.base_year}년 세법 기준이에요.</p>}
      {p.snapshotError && <p className={s.caution}>세금 계산 서버에 연결하지 못해 재산 현황만 보여드려요. ({p.snapshotError})</p>}

      {snap && <dl className={s.facts}>
        <div><dt>가족 순자산</dt><dd>{won(total)}</dd><small>빚 {won(owed)}을 뺀 금액</small></div>
        <div><dt>바로 쓸 수 있는 돈</dt><dd>{won(liquid)}</dd><small>현금과 금융자산</small></div>
        {far && [10, 20].map((n) => far.fan[n] && <div key={n}><dt>{n}년 뒤 순자산</dt><dd>{won(far.fan[n].p50)}</dd><small>대체로 {won(far.fan[n].p5)}에서 {won(far.fan[n].p95)} 사이</small></div>)}
        {far && <div><dt>그대로 두면 돈이 모자랄 확률</dt><dd>{Math.round(far.p_shortfall * 100)}%</dd><small>세금이나 생활비를 내려고 대출이나 급매가 필요해져요</small></div>}
        <div><dt>{p.selection ? '고른 방법' : '먼저 볼 방법'}</dt><dd data-text>{lead ? lead.name : '아직 찾지 않았어요'}</dd><small>{lead ? `세금이 평균 ${won(lead.cut)} 줄어요` : '아래에서 줄일 방법을 찾아보세요'}</small></div>
      </dl>}
      <NextStep />
      </div>

      <section className={s.section}>
        <div className={s.head}><h2>재산이 누구에게 있나요?</h2><p className={s.note}>가족 순자산 {won(total)}. 칸이 넓을수록 많아요.</p></div>
        <GenerationMap family={f} worth={worth} />
        {snap && <><h3 style={{ marginTop: 28 }}>무엇으로 갖고 있나요?</h3>
          <div className={s.parts}>{kinds.filter((x) => x.v > 1e6).map((x) => <span key={x.n} style={{ flexGrow: x.v }}><i /><b>{x.n}</b>{eok(x.v)}</span>)}</div>
          <p className={s.note}>빚 {won(owed)}을 빼기 전이에요. 법인이 가진 자산도 풀어서 함께 셌어요.</p></>}
      </section>

      {far && <section className={s.section}>
        <h2>그대로 두면 순자산은 이렇게 변해요</h2>
        <p className={s.note}>입력한 상승률로 {far.paths}번 계산했어요. 현금과 금융자산이 모자라 대출이나 급매가 필요할 확률은 {Math.round(far.p_shortfall * 100)}%예요. 전망이 아니라 가정한 값의 결과예요.</p>
        <FanCompare hold={far as unknown as Detail} pick={far as unknown as Detail} pickName="" />
      </section>}
      {far && <CashFlow p={far} name={party} />}

      {snap && seniors.length > 0 && <section className={s.section}>
        <h2>누가 먼저 사망하느냐에 따라 달라요</h2>
        <Table scroll={s.scroll} table={s.table}>
          <thead><tr><th>먼저 사망</th><th>첫 상속세</th><th>배우자 상속까지 합계</th><th>상속재산 중 현금·금융</th><th>첫 상속 때 모자란 돈</th></tr></thead>
          <tbody>{seniors.map((d) => <tr key={d.id}><td>{d.name}{top.includes(d.id) ? '' : <small>아랫세대</small>}</td><td>{eok(d.tax)}</td><td>{d.spouse_id ? eok(d.tax_both) : '-'}</td>
            <td>{eok(d.liquid)}</td><td className={d.gap > 0 ? s.bad : ''}>{d.gap > 0 ? eok(d.gap) : '없음'}</td></tr>)}</tbody></Table>
        <p className={s.note}>모자라는 돈은 상속재산에 든 현금과 금융자산만으로 세금을 낼 때 기준이에요. 상속세는 10년까지 나눠 낼 수도 있어요.</p>
        {seniors.filter((d) => d.steps).map((d) => <details key={d.id} className={s.more}><summary>{d.name} 상속세 계산 과정 보기</summary><TaxSteps kind="inheritance" rows={d.steps!} /></details>)}
      </section>}

      {snap && snap.sales.some((x) => x.tax > 0) && <section className={s.section}>
        <h2>팔아서 세금을 낸다면</h2>
        <Table scroll={s.scroll} table={s.table}>
          <thead><tr><th>자산</th><th>시장가격</th><th>양도세</th><th>세금 내고 남는 돈</th></tr></thead>
          <tbody>{snap.sales.filter((x) => x.tax > 0).map((x) => <tr key={x.asset + x.owner}><td>{nameOf(x.asset)}<small>{name(x.owner)} 몫</small></td><td>{eok(x.value)}</td><td>{eok(x.tax)}</td><td>{eok(x.value - x.tax)}</td></tr>)}</tbody></Table>
        <p className={s.note}>빚을 갚거나 중개료를 내기 전 금액이에요.</p>
      </section>}
      {snap && snap.warnings.length > 0 && <section className={s.section}>
        <h2>이렇게 가정하고 계산했어요</h2>
        <p className={s.note}>비워 둔 칸은 아래처럼 봤어요. <Link href={`${p.base}/family`} style={{ textDecoration: 'underline' }}>가족·자산</Link>에서 채우면 더 정확해져요.</p>
        <ul className={s.list}>{snap.warnings.slice(0, 4).map((w) => <li key={w}>{soft(w)}</li>)}</ul>
        {snap.warnings.length > 4 && <details className={s.more}><summary>나머지 {snap.warnings.length - 4}개 보기</summary><ul className={s.list}>{snap.warnings.slice(4).map((w) => <li key={w}>{soft(w)}</li>)}</ul></details>}
      </section>}
      <Ask />
    </>
  );
}

/** 지금 상태에서 할 일 하나 */
function NextStep() {
  const p = usePlanner();
  const block = p.problems.filter((x) => x.level === 'block');
  const todo = p.selection ? tasks(p.selection).filter((t) => !p.selection!.progress[t.key]?.done) : [];
  const [head, body, to, act] = block.length ? ['조금만 더 채우면 계산할 수 있어요', block[0].text, '/family', '가족·자산 채우기']
    : p.selection && p.selection.family_key !== p.key ? ['가족·자산이 바뀌었어요', '고른 계획은 바뀌기 전 값으로 계산했어요. 다시 계산해서 계획이 그대로 맞는지 확인해 주세요.', '/plan', '다시 계산하기']
      : p.selection && todo.length ? [`다음 할 일: ${todo[0].title}`, `${todo[0].year}년 예정. 남은 일은 ${todo.length}가지예요.`, '/execute', '실행 계획 보기']
        : p.selection ? ['계획한 일을 모두 마쳤어요', '가족이나 자산이 달라지면 입력을 고치고 다시 계산하세요.', '/execute', '실행 계획 보기']
          : p.stage ? ['줄일 방법을 찾고 있어요', '보통 1분 안에 끝나요.', '/plan', '진행 상황 보기']
          : p.fresh ? ['비교가 끝났어요', '하나만 고르면 해마다 할 일로 정리해 드려요.', '/plan', '전략 고르기']
            : ['이 세금, 줄일 수 있을까요?', '증여, 매매, 대여, 가족법인을 섞어 보고 그대로 두는 것과 비교해요.', '/plan', ''];
  return <div className={s.next}><div><b>{head}</b><p>{body}</p></div>{act ? <Link href={`${p.base}${to}`} className={s.primary}>{act}</Link> : <FindButton go={to} />}</div>;
}
