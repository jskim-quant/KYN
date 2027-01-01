'use client';
import { useState } from 'react';
import type { GiftWays, SaleTimes, SaleWay } from '@/lib/succession/types';
import { eok, pct } from '@/lib/succession/format';
import { won } from '@/lib/succession/tone';
import { bestSale, giftAnswer, WAY } from '@/lib/succession/yearly';
import { josa } from '@/lib/planner/tasks';
import Table from './Table';
import s from './succession.module.css';
import y from './Yearly.module.css';

/** 부동산마다 파는 때를 바꿔 본 결과. 다른 거래는 하지 않는다 */
export function SaleTimesView({ rows }: { rows: SaleTimes[] }) {
  const [k, setK] = useState(0);
  const x = rows[Math.min(k, rows.length - 1)], a = bestSale(x);
  const now = x.ways.find((w) => w.key === 'now'), soon = x.ways.find((w) => w.key === 'after0');
  const top = Math.max(...x.years.map((q) => q.tax), 1);
  const years = x.years.filter((_, i) => x.years.length <= 11 || i % 2 === 0);
  return (
    <section className={s.section}>
      <h2>부동산은 언제 파는 게 나을까요?</h2>
      {rows.length > 1 && <div className={s.pills} role="group" aria-label="부동산 고르기">{rows.map((q, i) => <button key={q.asset} type="button" aria-pressed={q === x} onClick={() => setK(i)}>{q.name}</button>)}</div>}
      <p className={s.answer}>{a.text}</p>
      {now && soon && <p className={y.why}>{x.since}년에 {won(x.basis)}에 산 값 그대로라 지금 팔면 {x.name}의 양도세가 {won(x.years[0].tax)}이에요. 상속받으면 산 값이 상속 때 평가액으로 바뀌어서, 그 전에 오른 값에는 양도세가 없어요. 대신 팔지 않은 만큼 상속재산이 커서 상속세는 더 내요.</p>}
      <Table scroll={s.scroll} table={`${s.table} ${s.tight}`}>
        <thead><tr><th>파는 때</th><th>양도세</th><th>상속세</th><th>마지막 순자산</th><th>돈이 모자랄 확률</th></tr></thead>
        <tbody>{x.ways.map((w: SaleWay) => <tr key={w.key} className={w.key === a.key ? y.best : undefined}><td>{WAY[w.key] ?? w.key}{w.key === a.key && ' (가장 많이 남음)'}</td><td>{eok(w.cgt)}</td><td>{eok(w.inheritance)}</td><td>{eok(w.wealth)}</td><td>{pct(w.short)}</td></tr>)}</tbody>
      </Table>
      <p className={s.note}>파는 때만 바꾸고 다른 거래는 하지 않았을 때예요. 미래 {x.paths.toLocaleString()}가지 평균이고, 세금은 낼 때 금액, 순자산은 지금 돈 가치예요. 계획 없이 갖고 있으면 상속세 낼 돈이 모자라 싸게 급히 파는 경우가 들어가요.</p>
      <h3 style={{ marginTop: 28 }}>살아 있는 동안 팔면 해마다 내는 양도세</h3>
      <ul className={y.bars}>{years.map((q) => <li key={q.year}><span>{q.year}년</span><i><b style={{ width: `${Math.max((q.tax / top) * 100, 0.5)}%` }} /></i><em>{eok(q.tax)}</em></li>)}</ul>
      {x.idle_land && x.years[0].year < 2028 && x.years.length > 1 && <p className={s.caution}>비사업용 토지는 2028년부터 장기보유공제가 없어지고 세율이 올라요. 살아 있는 동안 팔 거라면 2027년 안에 파는 것과 그 뒤에 파는 것의 차이가 커요. {x.years[1].year}년에 팔면 양도세가 {won(x.years[1].tax)}이에요.</p>}
      <p className={s.note}>{x.name}의 예상 가격 평균으로 계산했어요. 상속받고 6개월 안에 팔면 어느 해든 0원에 가까워요.</p>
    </section>
  );
}

const WHO: Record<string, string> = { none: '주지 않기', person: '개인에게', corp: '법인에' };
/** 같은 돈을 해마다 개인에게 줄 때와 가족법인에 줄 때 */
export function GiftWaysView({ x, names }: { x: GiftWays; names: Record<string, string> }) {
  const a = giftAnswer(x), who = x.holders.map((h) => names[h] ?? h).join(', ');
  return (
    <section className={s.section}>
      <h2>해마다 넘기면 개인이 나을까요, 법인이 나을까요?</h2>
      <p className={s.answer}>{a}</p>
      <p className={y.why}>법인에 준 돈은 주주 한 사람의 이익이 1년에 1억원 아래면 증여세가 없어요. 주주: {who}. 이 법인이면 한 해 {won(x.line)}까지예요. 그래도 법인은 받은 돈에 법인세를 내고, 주주가 그 돈을 꺼낼 때 배당세를 또 내요.</p>
      <Table scroll={s.scroll} table={`${s.table} ${s.tight}`}>
        <thead><tr><th>해마다 {x.years}년 동안</th><th>증여세</th><th>법인세</th><th>모두 꺼내면 순자산</th><th>법인에 두면 순자산</th><th>돈이 모자랄 확률</th></tr></thead>
        <tbody>{x.rows.map((q) => <tr key={`${q.key}${q.yearly}`}><td>{WHO[q.key]}{q.yearly > 0 && ` ${won(q.yearly)}`}{!q.ok && ' (돈이 모자라 못 해요)'}</td><td>{eok(q.gift)}</td><td>{eok(q.corporate)}</td><td>{eok(q.wealth)}</td><td>{q.key === 'corp' ? eok(q.kept) : '-'}</td><td>{pct(q.short)}</td></tr>)}</tbody>
      </Table>
      <p className={s.note}>{x.base === 'lead' ? '추천한 방법에' : `해마다 줄 현금이 필요해서 ${josa(x.base, '을/를')} 지금 판 돈으로`} 이 증여만 더했을 때예요. 개인에게 줄 때는 같은 돈을 이 주주들에게 똑같이 나눴어요. ‘모두 꺼내면’은 분석 마지막 해에 법인을 닫고 한 번에 꺼내는 가장 불리한 경우예요. 1억원 기준을 피하려고 나눈 것으로 보이면 세무서가 합쳐서 과세할 수 있으니 세무사와 확인하세요.</p>
    </section>
  );
}
