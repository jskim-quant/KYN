'use client';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import { useEffect, useRef, useState } from 'react';
import type { Asset } from '@/lib/succession/types';
import { eok, pct, signed } from '@/lib/succession/format';
import { heirsFirst, netWorth } from '@/lib/planner/family';
import { reportUrl } from '@/lib/succession/api';
import { Compare, Corporate, Evidence, Structure, Summary, Timing } from '@/components/succession/Results';
import r from '@/components/succession/succession.module.css';
import GenerationMap, { generationTotals } from './GenerationMap';
import { Num } from './FamilyStep';
import { usePlanner } from './Provider';
import s from './planner.module.css';

const TABS = [['why', '세금과 전망'], ['deals', '거래와 소유권'], ['all', '모든 전략'], ['when', '넘기는 시점'], ['basis', '세법 근거와 한계']] as const;

export default function StrategyStep() {
  const p = usePlanner();
  const router = useRouter();
  const f = p.family!;
  const [editing, setEditing] = useState(false);
  const [tab, setTab] = useState<(typeof TABS)[number][0]>('why');
  const [after, setAfter] = useState(true);
  const block = p.problems.filter((x) => x.level === 'block');
  const done = p.done;
  const showRules = !done || editing || !p.fresh;
  useEffect(() => { if (p.fresh) setEditing(false); }, [p.fresh, done]);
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
  const isHold = !!plan && plan.id === res!.benchmark_id;
  const now = netWorth(res?.family ?? f);
  const then = plan && res ? res.detail[plan.id]?.worth_after : null;
  const scale = Math.max(...generationTotals(res?.family ?? f, now), ...(then ? generationTotals(res!.family, then) : [0]));
  const pick = (id: string) => { p.look(id); setTab('why'); document.getElementById('answer')?.scrollIntoView({ block: 'start', behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' }); };

  return (
    <>
      <h1>{res ? '어떤 방법으로 넘길까요?' : '무엇을 누구에게 넘길 수 있나요?'}</h1>
      {!res && <p className={s.lead}>안 되는 것부터 정하세요. 나머지 조합은 계산해서, 그대로 보유하는 경우보다 나은 것만 추천합니다.</p>}

      {showRules ? <Rules /> : (
        <div className={s.sum}><span>{summary(f.assets)}, {f.assumptions.horizon}년 기준, {p.opt.law_mode === 'promulgated' ? '공포된 개정 세법 반영' : '현행 세법 유지'}</span>
          <span className={s.links}>{done && p.fresh && <a className={s.quiet} href={reportUrl(done.job)} download>PDF 보고서</a>}
            <button type="button" className={s.quiet} onClick={() => setEditing(true)}>조건 바꾸기</button></span></div>)}

      {showRules && <div className={s.bar}>
        <button type="button" className={s.primary} disabled={!!p.stage} onClick={() => p.run()}>{p.stage ? `계산 중: ${p.stage}` : res ? '이 조건으로 다시 계산' : '전략 계산하기'}</button>
        <span className={s.note} role="status">{p.stage ? '1분 안팎 걸립니다. 다른 메뉴로 옮겨도 계산은 계속됩니다.' : ''}</span>
      </div>}
      {done && !p.fresh && <p className={s.caution}>아래 결과는 바꾸기 전 값으로 계산했습니다. 다시 계산해야 전략을 고를 수 있습니다.</p>}

      {res && plan && (<div style={p.fresh ? undefined : { opacity: 0.55 }}>
        <section className={s.section}>
          <h2>목적에 맞는 전략</h2>
          <div className={s.options} ref={cards}>
            {res.recommendations.filter((x) => x.plan_id).map((x) => {
              const q = res.plans.find((y) => y.id === x.plan_id)!;
              return (
                <button key={x.slot} type="button" className={s.option} aria-pressed={q.id === plan.id} onClick={() => p.look(q.id)}>
                  <span>{x.title}</span><b>{q.id === res.benchmark_id ? '그대로 보유' : q.name}</b>
                  <em>{q.id === res.benchmark_id ? '보유보다 나은 후보가 없습니다' : q.status === 'beneficial' ? `세금 ${signed(q.metrics.tax_vs_hold)}, 순자산 ${signed(q.metrics.wealth_vs_hold)}` : '추천하지 않음'}</em>
                </button>);
            })}
          </div>
        </section>

        <section className={s.section} id="answer" style={{ scrollMarginTop: 80 }}>
          <div className={s.head}><h2>{isHold ? '그대로 두면' : '이 전략을 실행하면'}</h2>
            {then && !isHold && <div className={s.chips} role="group" aria-label="비교 시점">
              <button type="button" className={s.chip} aria-pressed={!after} onClick={() => setAfter(false)}>지금</button>
              <button type="button" className={s.chip} aria-pressed={after} onClick={() => setAfter(true)}>거래를 마친 뒤</button></div>}</div>
          <GenerationMap family={res.family} worth={after && then ? then : now} scale={scale} />
          <p className={s.note}>{then ? '오늘 가격 그대로 계획한 거래만 했을 때의 순자산입니다. 상속은 넣지 않았습니다.' : '가격 조건이 붙은 전략이라 거래 뒤의 모습은 미리 정할 수 없습니다.'}</p>
        </section>

        <div className={s.tabs} role="tablist">{TABS.map(([k, label]) => <button key={k} type="button" role="tab" aria-selected={tab === k} onClick={(e) => { setTab(k); e.currentTarget.scrollIntoView({ block: 'nearest', inline: 'center' }); }}>{label}</button>)}</div>
        <div className={r.root} style={{ padding: 0, maxWidth: 'none' }}>
          {tab === 'why' && <Summary r={res} plan={plan} />}
          {tab === 'deals' && <Structure r={res} plan={plan} />}
          {tab === 'all' && <Compare r={res} plan={plan} onPick={pick} />}
          {tab === 'when' && <Timing r={res} />}
          {tab === 'basis' && <Evidence r={res} />}
        </div>

        <div className={s.dock}>
          <p><b>{isHold ? '그대로 보유' : plan.name}</b><span>{isHold ? '실행할 거래가 없습니다' : <>세금 {signed(plan.metrics.tax_vs_hold)}, 순자산 {signed(plan.metrics.wealth_vs_hold)}<i>, 자금부족 확률 {pct(plan.metrics.p_shortfall)}</i></>}</span></p>
          <div className={s.chips}>
            <button type="button" className={s.primary} disabled={isHold || !p.fresh || plan.status !== 'beneficial'} onClick={async () => {
              const old = p.selection;
              if (old && old.plan.id !== plan.id && Object.values(old.progress).some((x) => x.done) && !window.confirm('지금 실행 중인 계획의 완료 표시가 사라집니다. 새 계획으로 바꿀까요?')) return;
              await p.choose(plan); router.push(`${p.base}/execute`); window.scrollTo({ top: 0 });
            }}>실행 계획 만들기</button></div>
        </div>
      </div>)}

      {!res && <section className={s.section}><details className={s.more}><summary>가족법인에 투자할 때와 개인으로 투자할 때를 따로 비교하기</summary><div className={r.root} style={{ padding: 0, maxWidth: 'none' }}><Corporate /></div></details></section>}
    </>
  );
}
function summary(assets: Asset[]) {
  const fixed = assets.filter((a) => a.no_transfer).length;
  const limited = assets.filter((a) => !a.no_transfer && Array.isArray(a.recipients)).length;
  const keep = assets.filter((a) => a.no_sale && !a.no_transfer).length;
  const parts = [fixed && `옮기지 않는 자산 ${fixed}개`, limited && `받을 사람을 정한 자산 ${limited}개`, keep && `팔지 않는 자산 ${keep}개`].filter(Boolean);
  return parts.length ? parts.join(', ') : '자산 제한 없음';
}

function Rules() {
  const p = usePlanner();
  const f = p.family!;
  const set = (id: string, x: Partial<Asset>) => p.edit({ ...f, assets: f.assets.map((a) => (a.id === id ? { ...a, ...x } : a)) });
  const ass = (x: Record<string, unknown>) => p.edit({ ...f, assumptions: { ...f.assumptions, ...x } });
  const people = f.members.map((m) => m.id);
  const mine = f.assets.filter((a) => a.kind !== 'business' && a.holdings.some((h) => people.includes(h.owner_id)));
  return (
    <section style={{ marginTop: 32 }}>
      {mine.map((a) => {
        const who = heirsFirst(a, f);
        const on = (id: string) => !Array.isArray(a.recipients) || a.recipients.includes(id);
        const flip = (id: string) => {
          const next = who.map((m) => m.id).filter((x) => (x === id ? !on(x) : on(x)));
          set(a.id, { recipients: next.length === who.length ? null : next });
        };
        return (
          <div key={a.id} className={s.rule}>
            <div><b>{a.name}</b><p className={s.note} style={{ margin: 0 }}>{eok(a.market_value)}, {a.holdings.map((h) => [...f.members, ...(f.corporations ?? [])].find((m) => m.id === h.owner_id)?.name).join(', ')}</p></div>
            <div className={s.chips} role="group" aria-label={`${a.name} 받을 사람`}>
              {a.no_transfer ? <span className={s.note} style={{ margin: 0 }}>이 자산은 그대로 두고 계산합니다.</span>
                : who.map((m) => <button key={m.id} type="button" className={s.chip} aria-pressed={on(m.id)} onClick={() => flip(m.id)}>{m.name}</button>)}
            </div>
            <div className={s.chips}>
              {a.kind !== 'home' && <label className={s.check}><input type="checkbox" checked={!a.no_sale && !a.no_transfer} disabled={a.no_transfer} onChange={(e) => set(a.id, { no_sale: !e.target.checked })} />팔아도 됨</label>}
              <label className={s.check}><input type="checkbox" checked={a.no_transfer} onChange={(e) => set(a.id, { no_transfer: e.target.checked })} />옮기지 않음</label>
            </div>
          </div>);
      })}
      <p className={s.note} style={{ borderTop: '1px solid var(--line)', paddingTop: 12, marginTop: 0 }}>진하게 표시된 사람만 생전에 그 자산을 받을 수 있습니다. 상속 때 나누는 비율에는 적용되지 않습니다.</p>
      <div className={s.bar}>
        <label className={s.field}>몇 년 뒤까지 볼까요
          <select value={f.assumptions.horizon} onChange={(e) => ass({ horizon: Number(e.target.value) })}>{[5, 10, 20, 30].map((y) => <option key={y} value={y}>{y}년</option>)}</select></label>
        <label className={s.field}>앞으로의 세법
          <select value={p.opt.law_mode} onChange={(e) => p.setOpt({ ...p.opt, law_mode: e.target.value as 'current' | 'promulgated' })}><option value="promulgated">공포된 개정 반영</option><option value="current">지금 세법 유지</option></select></label>
        <label className={s.field}>계산 정밀도
          <select value={p.opt.depth} onChange={(e) => p.setOpt({ ...p.opt, depth: e.target.value as 'quick' | 'standard' })}><option value="standard">표준 (1분 안팎)</option><option value="quick">빠르게</option></select></label>
        <details className={s.more}><summary>다른 가정</summary><div className={s.grid}>
          <Num label="할인율 (%)" value={f.assumptions.discount_rate} scale={0.01} step={0.5} onChange={(v) => ass({ discount_rate: v ?? 0 })} />
          <label className={s.field}>사망 시점<select value={String(f.assumptions.mortality ?? 'life_table')} onChange={(e) => ass({ mortality: e.target.value })}><option value="life_table">생명표대로</option><option value="stress">평균보다 이르게</option></select></label>
        </div></details>
      </div>
    </section>);
}
