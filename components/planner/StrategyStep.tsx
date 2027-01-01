'use client';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import { useEffect, useRef, useState } from 'react';
import type { Asset, Goal, MarketData, PlanRow } from '@/lib/succession/types';
import { eok, pct, signed } from '@/lib/succession/format';
import { netWorth, ruleText } from '@/lib/planner/family';
import { GOAL, planName, won } from '@/lib/succession/tone';
import { getMarketData, reportUrl } from '@/lib/succession/api';
import { Compare, Corporate, Evidence, Structure, Summary, Timing } from '@/components/succession/Results';
import { Future, Optimal } from '@/components/succession/Model';
import { Allocation, Sankey, Timeline, Waterfall } from '@/components/succession/Flow';
import { Chooser, Space, Spectrum, Stress } from '@/components/succession/Frontier';
import { chosen, firstStop, goals, stops } from '@/lib/succession/frontier';
import r from '@/components/succession/succession.module.css';
import GenerationMap, { generationTotals } from './GenerationMap';
import { Num } from './FamilyStep';
import CorporateDesign from './CorporateDesign';
import { Running } from './Finder';
import Ask from './Ask';
import BriefView from './BriefView';
import { GiftWaysView, SaleTimesView } from '@/components/succession/Yearly';
import { lensOptions } from '@/lib/succession/brief';
import { usePlanner } from './Provider';
import Recipients from './Recipients';
import s from './planner.module.css';

const TABS = [['why', '자세히'], ['range', '최악~최고'], ['stress', '스트레스'], ['space', '가능한 범위'], ['future', '미래 확률'], ['optimal', '최적화'], ['deals', '거래'], ['all', '모든 방법'], ['when', '시점'], ['basis', '근거와 한계']] as const;

export default function StrategyStep() {
  const p = usePlanner();
  const router = useRouter();
  const f = p.family!;
  const [editing, setEditing] = useState(false);
  const [tab, setTab] = useState<(typeof TABS)[number][0]>('why');
  const [after, setAfter] = useState(true);
  const [aim, setAim] = useState<{ goal: Goal; eps: number }>({ goal: 'tax', eps: 0.05 });
  const block = p.problems.filter((x) => x.level === 'block');
  const done = p.done;
  const showRules = !done || editing || !p.fresh;
  useEffect(() => { if (p.fresh) setEditing(false); }, [p.fresh, done]);
  // 처음 조건에 맞는 방법이 없으면 방법이 나오는 가장 좁은 조건에서 시작한다
  useEffect(() => { const x = done?.result.frontier; if (x) setAim({ goal: 'tax', eps: firstStop(x, 'tax') ?? x.shortfall }); }, [done]);
  // 휴대폰에서는 카드가 옆으로 이어진다. 고른 카드가 화면 안에 오게 한다
  const cards = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const box = cards.current, on = box?.querySelector<HTMLElement>("[aria-pressed='true']");
    if (box && on && box.scrollWidth > box.clientWidth) box.scrollLeft = on.offsetLeft - box.offsetLeft - 16;
  }, [done]);

  if (block.length) return (
    <><h1>가족과 자산을 먼저 채워 주세요</h1><ul className={s.list} style={{ marginTop: 16 }}>{block.map((b) => <li key={b.text}>{b.text}</li>)}</ul>
      <div className={s.bar}><Link href={`${p.base}/family`} className={s.primary}>가족·자산 채우기</Link></div></>);

  const res = done?.result;
  const plan = res && (res.plans.find((x) => x.id === p.planId && x.status !== 'rejected') ?? res.plans.find((x) => x.id === res.benchmark_id)!);
  const call = (q: PlanRow) => planName(q, res!.detail, res!.names, res!.benchmark_id);
  const front = res?.frontier;
  const tabs = TABS.filter(([k]) => (front || !['range', 'stress', 'space'].includes(k)) && (p.expert || k === tab || ['why', 'range', 'stress', 'deals', 'basis'].includes(k)));
  const good = res ? new Set(goals(res).map((x) => x.plan_id).filter((id) => res.plans.some((q) => q.id === id && q.status === 'beneficial'))).size : 0;
  const isHold = !!plan && plan.id === res!.benchmark_id;
  const now = netWorth(res?.family ?? f);
  const then = plan && res ? res.detail[plan.id]?.worth_after : null;
  const scale = Math.max(...generationTotals(res?.family ?? f, now), ...(then ? generationTotals(res!.family, then) : [0]));
  const show = (k: typeof tab) => { setTab(k); requestAnimationFrame(() => document.getElementById('more')?.scrollIntoView({ block: 'start' })); };
  const pick = (id: string) => { p.look(id); setTab('why'); document.getElementById('answer')?.scrollIntoView({ block: 'start', behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' }); };

  return (
    <>
      {p.stage ? <Running /> : <>
      <h1>{!res ? '누구에게 넘기고 싶으세요?' : good ? `더 나은 방법 ${good}가지를 찾았어요` : '지금은 그대로 두는 게 나아요'}</h1>
      {!res && <p className={s.lead}>받을 사람과 팔아도 되는 자산만 정하세요. 조합은 저희가 계산하고, 그대로 두는 것보다 나을 때만 추천해요.</p>}

      {showRules ? <Rules /> : (
        <section className={s.section}>
          <div className={s.head}><h2>누가 무엇을 받나요?</h2><button type="button" className={`${s.plain} ${s.small}`} onClick={() => setEditing(true)}>받을 사람·조건 바꾸기</button></div>
          <dl className={s.rules}>{f.assets.filter((a) => a.kind !== 'business').map((a) => <div key={a.id}><dt>{a.name}</dt><dd>{ruleText(a, f)}</dd></div>)}</dl>
          <div className={s.sum}><span>{f.assumptions.horizon}년 기준, {p.opt.law_mode === 'promulgated' ? '공포된 개정 세법 반영' : '현행 세법 유지'}</span>
            {done && p.fresh && <a className={s.quiet} href={reportUrl(done.job, p.planId)} download>PDF 보고서</a>}</div>
        </section>)}

      {showRules && <div className={s.bar}>
        <button type="button" className={s.primary} disabled={!!p.stage} onClick={() => { void p.run(); window.scrollTo({ top: 0 }); }}>{res ? '다시 계산하기' : '줄일 방법 찾기'}</button>
      </div>}
      {done && !p.fresh && <p className={s.caution}>조건이 바뀌었어요. 다시 계산하면 전략을 고를 수 있어요.</p>}
      </>}

      {res && plan && (<div style={p.fresh ? undefined : { opacity: 0.55 }}>
        <section className={s.section}>
          <h2>{front ? '조건을 정하면 가장 나은 방법을 골라요' : '무엇이 가장 중요하세요?'}</h2>
          {front && <div className={r.root} style={{ padding: 0, maxWidth: 'none' }}>
            {aim.eps > front.shortfall && chosen(front, aim.goal, front.shortfall) === null && <p className={r.caution}>돈이 모자랄 확률 {pct(front.shortfall)} 안에서는 방법이 없었어요.</p>}
            <Chooser r={res} plan={plan} goal={aim.goal} eps={aim.eps} stops={stops(front)} onPick={pick}
              set={(goal, eps) => { setAim({ goal, eps }); p.look(chosen(front, goal, eps)?.replace('HOLD', res.benchmark_id) ?? res.benchmark_id); }} /></div>}
          {res && front && lensOptions(res).length > 0 && <><h3 style={{ marginTop: 28 }}>목적이 다르면 답도 달라요</h3>
            {front.lenses!.eps > front.shortfall && <p className={s.note}>{front.lenses!.eps >= 1 ? '돈이 모자랄 확률을 따지지 않고 골랐어요.' : `돈이 모자랄 확률 ${pct(front.lenses!.eps)} 안에서 골랐어요.`}</p>}
            <div className={s.options}>{lensOptions(res).map((x) => { const q = res.plans.find((y) => y.id === x.plan_id)!, m = front.points.find((y) => y.id === x.plan_id)?.m; return (
              <button key={x.plan_id} type="button" className={s.option} aria-pressed={q.id === plan.id} onClick={() => pick(q.id)}><span>{x.title}</span><b>{call(q)}{q.id !== plan.id && call(q) === call(plan) && ' (비율·투자가 조금 달라요)'}</b>
                <em>세금 <strong>{signed(q.metrics.tax_vs_hold)}</strong> 순자산 <strong>{signed(q.metrics.wealth_vs_hold)}</strong>{m?.kept != null && <><br />부동산 {pct(m.kept)} 남김</>}{m?.balance != null && `, 형제 몫 차이 ${pct(1 - m.balance)}`}</em></button>); })}</div></>}
          {front && <h3 style={{ marginTop: 28 }}>법인, 개인, 가격 조건으로 나눠 보면</h3>}
          <div className={s.options} ref={cards}>
            {res.recommendations.filter((x) => !front || ['family_corporation', 'personal_only', 'conditional'].includes(x.slot)).filter((x, i, xs) => x.plan_id && xs.findIndex((y) => y.plan_id === x.plan_id) === i).map((x) => {
              const q = res.plans.find((y) => y.id === x.plan_id)!;
              return (
                <button key={x.slot} type="button" className={s.option} aria-pressed={q.id === plan.id} onClick={() => p.look(q.id)}>
                  <span>{res.recommendations.filter((y) => y.plan_id === x.plan_id && (!front || ['family_corporation', 'personal_only', 'conditional'].includes(y.slot))).map((y) => GOAL[y.title] ?? y.title).join(', ')}</span><b>{call(q)}</b>
                  <em>{q.id === res.benchmark_id ? '더 나은 방법이 없어요' : q.status === 'beneficial' ? <>세금 <strong>{signed(q.metrics.tax_vs_hold)}</strong> 순자산 <strong>{signed(q.metrics.wealth_vs_hold)}</strong></> : '추천하지 않아요'}</em>
                </button>);
            })}
          </div>
        </section>

        <section className={s.section} id="answer" style={{ scrollMarginTop: 80 }}>
          <Answer plan={plan} name={call(plan)} hold={isHold} end={res.family.assumptions.base_year + res.family.assumptions.horizon} />
          <div className={s.next}><div><b>{isHold ? `방법 ${res.plans.length}가지를 비교했어요` : `미래 100가지 중 ${Math.round(plan.metrics.p_better_than_hold * 100)}가지에서 그대로 두는 것보다 나아요`}</b>
            <p>가격, 금리, 상속 시점이 다른 미래 {res.meta.paths.toLocaleString()}가지에서 거래 조합을 {(res.meta.evaluations + (front?.search.simulations ?? 0)).toLocaleString()}번 계산했어요.</p></div>
            <div className={s.chips}><button type="button" className={s.plain} onClick={() => show('future')}>확률 보기</button><button type="button" className={s.plain} onClick={() => show(front ? 'space' : 'optimal')}>고른 과정 보기</button></div></div>
          <div className={s.head} style={{ marginTop: 32 }}><h3>{isHold ? '지금 재산' : '재산이 이렇게 옮겨 가요'}</h3>
            {then && !isHold && <div className={s.chips} role="group" aria-label="비교 시점">
              <button type="button" className={s.chip} aria-pressed={!after} onClick={() => setAfter(false)}>지금</button>
              <button type="button" className={s.chip} aria-pressed={after} onClick={() => setAfter(true)}>실행 후</button></div>}</div>
          <GenerationMap family={res.family} worth={after && then ? then : now} scale={scale} />
          <p className={s.note}>{then ? '오늘 가격으로 거래만 마쳤을 때예요. 상속은 넣지 않았어요.' : '가격 조건이 붙은 전략이라 실행 후 모습은 미리 알 수 없어요.'}</p>
        </section>

        {front && <div className={r.root} style={{ padding: 0, maxWidth: 'none' }}>
          {front.sales && front.sales.length > 0 && <SaleTimesView rows={front.sales} />}
          {front.gifts && <GiftWaysView x={front.gifts} names={res.names} />}
        </div>}

        <CorporateDesign r={res} onPick={pick} />

        <div className={s.mode}><label className={s.check}><input type="checkbox" checked={p.expert} onChange={(e) => p.setExpert(e.target.checked)} />전문가용 화면까지 보기</label></div>
        <div className={s.tabs} role="tablist" id="more" style={{ scrollMarginTop: 72 }}>{tabs.map(([k, label]) => <button key={k} type="button" role="tab" aria-selected={tab === k} onClick={(e) => { setTab(k); e.currentTarget.scrollIntoView({ block: 'nearest', inline: 'center' }); }}>{label}</button>)}</div>
        <div className={r.root} style={{ padding: 0, maxWidth: 'none' }}>
          {tab === 'why' && <><BriefView r={res} plan={plan} onPick={pick} /><Waterfall r={res} plan={plan} /><Summary r={res} plan={plan} /></>}
          {front && tab === 'range' && <><Allocation r={res} plan={plan} /><Spectrum key={plan.id} r={res} plan={plan} /></>}
          {front && tab === 'stress' && <Stress r={res} plan={plan} />}
          {front && tab === 'space' && <Space key={plan.id} r={res} plan={plan} goal={aim.goal} eps={aim.eps} onPick={pick} />}
          {tab === 'future' && <Future r={res} plan={plan} />}
          {tab === 'optimal' && <Optimal r={res} plan={plan} onPick={pick} />}
          {tab === 'deals' && <><Timeline r={res} plan={plan} /><Sankey r={res} plan={plan} /><Structure r={res} plan={plan} /></>}
          {tab === 'all' && <Compare r={res} plan={plan} onPick={pick} />}
          {tab === 'when' && <Timing r={res} />}
          {tab === 'basis' && <Evidence r={res} />}
        </div>

        <Ask plan={plan.id === res.benchmark_id ? undefined : plan.id} />

        <div className={s.dock}>
          <p><b>{call(plan)}</b><span>{isHold ? '그대로 두면 할 일이 없어요. 위에서 다른 방법을 골라 보세요' : plan.status !== 'beneficial' ? '그대로 두는 것보다 낫지 않아 고를 수 없어요' : <>세금 {signed(plan.metrics.tax_vs_hold)}, 순자산 {signed(plan.metrics.wealth_vs_hold)}<i>, 대출이나 급매가 필요할 확률 {pct(plan.metrics.p_shortfall)}</i></>}</span></p>
          <div className={s.chips}>
            <button type="button" className={s.primary} disabled={isHold || !p.fresh || plan.status !== 'beneficial'} onClick={async () => {
              const old = p.selection;
              if (old && old.plan.id !== plan.id && Object.values(old.progress).some((x) => x.done) && !window.confirm('지금 계획의 완료 표시가 사라져요. 새 계획으로 바꿀까요?')) return;
              await p.choose(plan); router.push(`${p.base}/execute`); window.scrollTo({ top: 0 });
            }}>이 방법으로 하기</button></div>
        </div>
      </div>)}

      {!res && <section className={s.section}><details className={s.more}><summary>가족법인에 투자할 때와 개인으로 투자할 때를 따로 비교하기</summary><div className={r.root} style={{ padding: 0, maxWidth: 'none' }}><Corporate /></div></details></section>}
    </>
  );
}
function Answer({ plan, name, hold, end }: { plan: PlanRow; name: string; hold: boolean; end: number }) {
  const m = plan.metrics;
  const w = `${end}년 가족 순자산은 그대로 둘 때보다 평균 ${won(Math.abs(m.wealth_vs_hold))} ${m.wealth_vs_hold < 0 ? '적어요' : '많아요'}.`;
  return (
    <div className={s.answer}>
      <p>{name}</p>
      {hold ? <><b>세금 {won(m.tax_pv)}</b><span>아무것도 하지 않고 상속까지 갈 때 예상 금액이에요.</span></>
        : plan.status === 'beneficial' ? <><b data-good>세금 평균 {won(-m.tax_vs_hold)} 줄어요</b><span>{w} 여러 상황을 계산한 예상치라 실제와 다를 수 있어요.</span></>
          : <><b>추천하지 않아요</b><span>{m.wealth_vs_hold < 0 ? w : '그대로 두는 것보다 뚜렷하게 낫지 않아요.'}</span></>}
    </div>);
}
function Rules() {
  const p = usePlanner();
  const f = p.family!;
  const set = (id: string, x: Partial<Asset>) => p.edit({ ...f, assets: f.assets.map((a) => (a.id === id ? { ...a, ...x } : a)) });
  const ass = (x: Record<string, unknown>) => p.edit({ ...f, assumptions: { ...f.assumptions, ...x } });
  const [said, setSaid] = useState('');
  const load = async (fn: (d: MarketData) => void) => { try { fn(await getMarketData()); } catch { setSaid('자료를 불러오지 못했어요. 잠시 후 다시 골라 주세요.'); } };
  const rates = (v: string) => (v === 'ou' ? Promise.resolve(ass({ rate_model: 'ou', rate_kappa: 0.3, rate_sigma: 0.008 })) : load(({ rate }) => {
    ass({ rate_model: 'cir', rate_now: rate.now, rate_mean: +rate.cir.theta.toFixed(5), rate_kappa: +rate.cir.kappa.toFixed(4), rate_sigma: +rate.cir.sigma.toFixed(5) });
    setSaid(`${rate.last_year}년 말 기준금리 ${(rate.now * 100).toFixed(2)}%에서 장기 평균 ${(rate.cir.theta * 100).toFixed(1)}%로 돌아간다고 봐요.`);
  }));
  const linked = (v: string) => (v === 'base' ? Promise.resolve(ass({ macro: null })) : load(({ macro }) => {
    const r3 = (x: number) => +x.toFixed(3);
    ass({ macro: { land_stock: r3(macro.corr.land_stock), land_rate: r3(macro.corr.land_rate), stock_rate: r3(macro.corr.stock_rate) } });
    setSaid(`${macro.years[0]}~${macro.years[1]}년 땅값과 주가의 상관은 ${macro.corr.land_stock.toFixed(2)}예요. 자료가 ${macro.n}년뿐이라 실제로는 ${macro.lo.land_stock.toFixed(2)}~${macro.hi.land_stock.toFixed(2)}일 수 있어요.`);
  }));
  const people = f.members.map((m) => m.id);
  const mine = f.assets.filter((a) => a.kind !== 'business' && a.holdings.some((h) => people.includes(h.owner_id)));
  return (
    <section className={s.section}>
      {mine.map((a) => {
        return (
          <div key={a.id} className={s.rule}>
            <div><b>{a.name}</b><p className={s.note} style={{ margin: 0 }}>{eok(a.market_value)}, {a.holdings.map((h) => [...f.members, ...(f.corporations ?? [])].find((m) => m.id === h.owner_id)?.name).join(', ')}</p></div>
            <Recipients a={a} f={f} set={(x) => set(a.id, x)} />
          </div>);
      })}
      <p className={s.note} style={{ borderTop: '1px solid var(--line)', paddingTop: 12, marginTop: 0 }}>색이 있는 사람만 생전에 받을 수 있어요. 상속 때 나누는 비율에는 적용되지 않아요.</p>
      <div className={s.bar}>
        <Num label="몇 년 뒤까지 볼까요 (1~40)" value={f.assumptions.horizon} onChange={(v) => ass({ horizon: Math.min(40, Math.max(1, Math.round(v || 20))) })} />
        <label className={s.field}>앞으로의 세법
          <select value={p.opt.law_mode} onChange={(e) => p.setOpt({ ...p.opt, law_mode: e.target.value as 'current' | 'promulgated' })}><option value="promulgated">공포된 개정 반영</option><option value="current">지금 세법 유지</option></select></label>
        <label className={s.field}>계산 정밀도
          <select value={p.opt.depth} onChange={(e) => p.setOpt({ ...p.opt, depth: e.target.value as 'quick' | 'standard' })}><option value="standard">표준 (2~3분)</option><option value="quick">빠르게</option></select></label>
        <details className={s.more}><summary>다른 가정</summary><div className={s.grid}>
          <Num label="할인율 (%)" value={f.assumptions.discount_rate} scale={0.01} step={0.5} onChange={(v) => ass({ discount_rate: v ?? 0 })} />
          <label className={s.field}>사망 시점<select value={String(f.assumptions.mortality ?? 'life_table')} onChange={(e) => ass({ mortality: e.target.value })}><option value="life_table">생명표대로</option><option value="stress">평균보다 이르게</option></select></label>
          <label className={s.field}>금리<select value={String(f.assumptions.rate_model ?? 'ou')} onChange={(e) => void rates(e.target.value)}><option value="ou">기본 가정</option><option value="cir">실제 자료 (CIR)</option></select></label>
          <label className={s.field}>자산끼리 함께 움직이는 정도<select value={f.assumptions.macro ? 'data' : 'base'} onChange={(e) => void linked(e.target.value)}><option value="base">기본 가정</option><option value="data">실제 자료</option></select></label>
          <label className={s.field}>한꺼번에 급락할 가능성<select value={f.assumptions.t_dof ? '4' : ''} onChange={(e) => ass({ t_dof: e.target.value ? 4 : null })}><option value="">보통</option><option value="4">크게 (t-코퓰러)</option></select></label>
        </div>{said && <p className={s.note} role="status">{said}</p>}</details>
      </div>
    </section>);
}
