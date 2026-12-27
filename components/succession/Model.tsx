'use client';
import { useEffect, useState } from 'react';
import type { Analysis, MarketData, MethodRow, ModelView, PlanRow } from '@/lib/succession/types';
import { EOK, eok, pct, signed } from '@/lib/succession/format';
import { planName, won } from '@/lib/succession/tone';
import { TradeOff, ticks, useWidth } from './charts';
import Backtest from './Backtest';
import Precision from './Precision';
import Table from './Table';
import { getMarketData } from '@/lib/succession/api';
import s from './succession.module.css';

const HOLD = '#2F5C9E', PICK = '#A97C1E', GRID = 'rgba(20,21,24,.1)';
const RULE: Record<string, string> = {
  TAX_FUNDING_GAP: '거래 세금을 낼 현금이 모자람', LOAN_NOT_REPAID: '빌린 돈을 갚지 못함', INSOLVENT: '팔아도 빚이 남음', UNFUNDED: '살 돈이나 넘길 지분이 모자람', PARTIAL_SALE: '남에게 지분만 파는 거래',
  RECIPIENT: '받을 사람으로 정하지 않은 상대', PROTECTED_SALE: '팔지 않기로 한 자산', PROTECTED_TRANSFER: '옮기지 않기로 한 자산', HOME: '살고 있는 집', CIRCULAR: '되돌아오는 거래', UNSUPPORTED_TAX: '세금을 계산할 수 없는 거래',
};

export function Lines({ years, sets, fmt, label, band, main: word = '중앙값', at: mark = String }: {
  main?: string; at?: (v: number) => string;
  years: number[]; sets: { v: number[]; color: string; width?: number; opacity?: number }[]; fmt: (v: number) => string; label: string; band?: { lo: number[]; hi: number[]; color: string };
}) {
  const [at, setAt] = useState<number | null>(null);
  const W = useWidth(), H = W < 720 ? 220 : 260, L = 60, R = 16, T = 12, B = 28;
  const main = band ? [...band.lo, ...band.hi] : sets.flatMap((x) => x.v);
  const lo = Math.min(...main), hi = Math.max(...main), gap = (hi - lo || 1) * 0.06;
  const X = (i: number) => L + (i * (W - L - R)) / Math.max(1, years.length - 1);
  const Y = (v: number) => H - B - ((Math.min(Math.max(v, lo - gap), hi + gap) - lo + gap) / (hi - lo + 2 * gap)) * (H - T - B);
  const path = (v: number[]) => `M${v.map((y, i) => `${X(i)},${Y(y)}`).join('L')}`;
  const every = Math.ceil(years.length / (W < 720 ? 4 : 6));
  const last = sets[sets.length - 1];
  return (
    <div className={s.chart}>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label} onPointerLeave={() => setAt(null)} onPointerMove={(e) => {
        const r = e.currentTarget.getBoundingClientRect();
        setAt(Math.max(0, Math.min(years.length - 1, Math.round((((e.clientX - r.left) / r.width) * W - L) / ((W - L - R) / Math.max(1, years.length - 1))))));
      }}>
        {ticks(lo, hi).map((v) => <g key={v}><line x1={L} x2={W - R} y1={Y(v)} y2={Y(v)} stroke={GRID} /><text x={L - 8} y={Y(v) + 4} textAnchor="end">{fmt(v)}</text></g>)}
        {years.map((y, i) => (i % every === 0 ? <text key={y} x={X(i)} y={H - 8} textAnchor={X(i) > W - 40 ? 'end' : 'middle'}>{mark(y)}</text> : null))}
        {band && <path d={`${path(band.hi)}L${band.lo.map((y, i) => `${X(i)},${Y(y)}`).reverse().join('L')}Z`} fill={band.color} opacity={0.12} />}
        {sets.map((x, i) => <path key={i} d={path(x.v)} fill="none" stroke={x.color} strokeWidth={x.width ?? 2} opacity={x.opacity ?? 1} />)}
        {at !== null && <line x1={X(at)} x2={X(at)} y1={T} y2={H - B} stroke="rgba(20,21,24,.4)" />}
      </svg>
      {at !== null && <div className={s.tip} style={at > years.length / 2 ? { left: 64 } : { right: 12 }}><b>{mark(years[at])}</b><br />{band ? <>{word} {fmt(last.v[at])}<br />{fmt(band.lo[at])} ~ {fmt(band.hi[at])}</> : fmt(last.v[at])}</div>}
    </div>);
}

function Histogram({ bins, hold, pick }: { bins: number[]; hold: number[]; pick?: number[] }) {
  const [at, setAt] = useState<number | null>(null);
  const W = useWidth(), H = W < 720 ? 240 : 280, L = 48, R = 16, T = 12, B = 32;
  const top = Math.max(...hold, ...(pick ?? []));
  const X = (v: number) => L + ((v - bins[0]) / (bins[bins.length - 1] - bins[0])) * (W - L - R);
  const Y = (v: number) => H - B - (v / top) * (H - T - B);
  const step = (h: number[]) => `M${X(bins[0])},${Y(0)}${h.map((v, i) => `L${X(bins[i])},${Y(v)}L${X(bins[i + 1])},${Y(v)}`).join('')}L${X(bins[bins.length - 1])},${Y(0)}`;
  return (
    <div className={s.chart}>
      <div className={s.legend}><span><i style={{ background: HOLD }} />그대로 두면</span>{pick && <span><i style={{ background: PICK }} />이 방법</span>}<span>높을수록 그 금액이 될 가능성이 커요</span></div>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="마지막에 남는 가족 순자산의 확률분포" onPointerLeave={() => setAt(null)} onPointerMove={(e) => {
        const r = e.currentTarget.getBoundingClientRect(), x = ((e.clientX - r.left) / r.width) * W;
        const i = Math.floor(((x - L) / (W - L - R)) * hold.length); setAt(i >= 0 && i < hold.length ? i : null);
      }}>
        {ticks(0, top, 3).map((v) => <g key={v}><line x1={L} x2={W - R} y1={Y(v)} y2={Y(v)} stroke={GRID} /><text x={L - 8} y={Y(v) + 4} textAnchor="end">{Math.round(v * 100)}%</text></g>)}
        {ticks(bins[0] / EOK, bins[bins.length - 1] / EOK, W < 720 ? 3 : 6).map((v) => <text key={v} x={X(v * EOK)} y={H - 10} textAnchor="middle">{v}억</text>)}
        <path d={step(hold)} fill={HOLD} fillOpacity={0.12} stroke={HOLD} strokeWidth={2} />
        {pick && <path d={step(pick)} fill={PICK} fillOpacity={0.12} stroke={PICK} strokeWidth={2} />}
        {at !== null && <rect x={X(bins[at])} y={T} width={X(bins[at + 1]) - X(bins[at])} height={H - T - B} fill="rgba(20,21,24,.06)" />}
      </svg>
      {at !== null && <div className={s.tip} style={at > hold.length / 2 ? { left: 56 } : { right: 12 }}><b>{eok(bins[at])} ~ {eok(bins[at + 1])}</b><br />그대로 {pct(hold[at])}{pick && <><br />이 방법 {pct(pick[at])}</>}</div>}
    </div>);
}

const SDE: Record<string, [string, string]> = {
  gbm: ['기하 브라운 운동', 'dS = μS dt + σS dW'], jump: ['점프 확산', 'dS/S = (μ − λk) dt + σ dW + (J − 1) dN'], mean_reverting: ['평균회귀', 'dX = −κX dt + σ dW,  S = 추세 × e^X'],
};

/** 미래 확률: 분포, 가격 모형, 상관, 금리, 상속 시점, 수렴 */
export function Future({ r, plan }: { r: Analysis; plan: PlanRow }) {
  const m = r.model;
  const [k, setK] = useState(0);
  const [data, setData] = useState<MarketData | null>(null);
  useEffect(() => { let on = true; getMarketData().then((x) => on && setData(x)).catch(() => undefined); return () => { on = false; }; }, []);
  if (!m) return <section className={s.section}><p>다시 계산하면 확률 모델을 볼 수 있어요.</p></section>;
  const hold = r.plans.find((p) => p.id === r.benchmark_id)!;
  const same = plan.id === hold.id;
  const a = m.assets[Math.min(k, m.assets.length - 1)], q = a.params, real = a.id !== 'PF';
  const price = (v: number) => (real ? eok(v * a.value) : `${v.toFixed(1)}배`);
  const conv = r.detail[plan.id]?.convergence ?? [];
  const names = [...m.assets.map((x) => x.name), '금리'];
  return (
    <>
      <section className={s.section}>
        <h2>{same ? `미래 ${r.meta.paths.toLocaleString()}가지를 계산했어요` : `미래 ${r.meta.paths.toLocaleString()}가지 중 ${pct(plan.metrics.p_better_than_hold)}에서 이 방법이 더 나았어요`}</h2>
        <p className={s.note}>상속세까지 모두 내고 마지막에 남는 가족 순자산이에요. 같은 미래에 두 방법을 똑같이 넣어 비교했어요.</p>
        {r.detail[hold.id]?.hist && <Histogram bins={m.bins} hold={r.detail[hold.id].hist!} pick={same ? undefined : r.detail[plan.id]?.hist} />}
        <Table scroll={s.scroll} table={`${s.table} ${s.tight}`} stack={false}>
          <thead><tr><th>마지막 순자산</th><th>그대로 두면</th>{!same && <th>이 방법</th>}</tr></thead>
          <tbody>
            {([['운이 나쁜 5%', 'p5'], ['운이 나쁜 25%', 'p25'], ['가운데', 'p50'], ['운이 좋은 25%', 'p75'], ['운이 좋은 5%', 'p95']] as const).map(([t, w]) => <tr key={w}><td>{t}</td><td>{eok(hold.metrics.wealth[w])}</td>{!same && <td>{eok(plan.metrics.wealth[w])}</td>}</tr>)}
            <tr><td>가장 나쁜 5%의 평균 손실 (CVaR 95%)</td><td>{lossText(hold.metrics.es95)}</td>{!same && <td>{lossText(plan.metrics.es95)}</td>}</tr>
          </tbody></Table>
        <p className={s.note}>손실은 지금 순자산과 비교한 값이에요.</p>
      </section>
      <Precision r={r} plan={plan} />
      <section className={s.section}>
        <h2>자산 가격은 이렇게 움직인다고 봤어요</h2>
        <div className={s.bar}><label className={s.field}>자산<select value={k} onChange={(e) => setK(Number(e.target.value))}>{m.assets.map((x, i) => <option key={x.id} value={i}>{x.name}</option>)}</select></label></div>
        <p style={{ marginTop: 12 }}><b>{SDE[q.kind]?.[0]}</b> <code>{SDE[q.kind]?.[1]}</code></p>
        <p className={s.note}>μ {(q.mu * 100).toFixed(1)}%, σ {(q.sigma * 100).toFixed(1)}%{q.mu_se ? `, μ의 추정 오차 ${(q.mu_se * 100).toFixed(1)}%p` : ''}{q.kind === 'jump' ? `, 급변 연 ${(q.jump_intensity ?? 0).toFixed(2)}번, 한 번에 평균 ${((Math.exp((q.jump_mean ?? 0) + (q.jump_sd ?? 0) ** 2 / 2) - 1) * 100).toFixed(0)}%` : ''}{q.kind === 'mean_reverting' ? `, κ ${(q.kappa ?? 0).toFixed(2)}` : ''}{q.value_se ? `, 지금 가격의 평가 오차 ${(q.value_se * 100).toFixed(0)}%` : ''}{a.development ? `. ${a.development.year}년 개발 완료 확률 ${pct(a.development.probability)}, 완료되면 ${(a.development.uplift * 100).toFixed(0)}% 변화` : ''}</p>
        <Lines years={m.years} fmt={price} label={`${a.name} 가격 전망`} band={{ lo: a.p5, hi: a.p95, color: PICK }}
          sets={[...a.samples.map((v) => ({ v, color: '#8A8D94', width: 1, opacity: 0.35 })), { v: a.p50, color: PICK }]} />
        <p className={s.note}>회색 선은 실제 계산에 쓴 미래 {a.samples.length}개, 굵은 선은 중앙값, 띠는 5~95% 범위예요. {q.source ? `상승률은 ${q.source} 자료로 추정했어요. 과거 평균이지 전망은 아니에요.` : '상승률과 변동성은 입력한 가정이에요. 가족·자산에서 실제 자료로 추정해 바꿀 수 있어요.'}</p>
      </section>
      {data && <section className={s.section}>
        <h2>과거에 썼다면 맞았을까요?</h2>
        <p className={s.note}>해마다 그때까지의 전국 땅값 자료만 보고 다음 해를 예측한 뒤 실제와 비교했어요(walk-forward).</p>
        <Backtest c={data.series.land} note={s.note} />
      </section>}
      <section className={s.section}>
        <h2>자산은 함께 움직여요</h2>
        <p className={s.note}>1에 가까우면 같이 오르내리고, 음수면 반대로 움직여요. {m.t_dof ? `급락 때 함께 떨어지는 정도는 자유도 ${m.t_dof}의 t-코퓰러로 봤어요.` : '의존구조는 가우시안 코퓰러예요.'} {m.macro ? '땅값, 주가, 금리의 실제 상관에서 자산끼리의 상관을 구했어요(거시 요인 모형).' : '상관은 기본 가정이에요. 조건 바꾸기에서 실제 자료로 바꿀 수 있어요.'}</p>
        <Table scroll={s.scroll} table={`${s.table} ${s.tight}`} stack={false}>
          <thead><tr><th>상관계수</th>{names.map((n) => <th key={n}>{n}</th>)}</tr></thead>
          <tbody>{m.correlation.map((row, i) => <tr key={i}><td>{names[i]}</td>{row.map((v, j) => <td key={j}>{i === j ? '1' : v.toFixed(2)}</td>)}</tr>)}</tbody></Table>
      </section>
      <section className={s.section}>
        <h2>금리와 상속 시점도 확률로 봤어요</h2>
        <p style={{ marginTop: 12 }}><b>{m.rate.kind === 'cir' ? 'CIR 금리' : '금리 변화'}</b> <code>{m.rate.kind === 'cir' ? 'dr = κ(θ − r) dt + σ√r dW' : 'dr = −κr dt + σ dW'}</code></p>
        <p className={s.note}>{m.rate.kind === 'cir' ? `κ ${m.rate.kappa.toFixed(2)}, θ ${((m.rate.mean ?? 0) * 100).toFixed(1)}%, σ ${m.rate.sigma.toFixed(3)}. 금리가 0% 아래로 내려가지 않아요.` : `κ ${m.rate.kappa}, σ ${(m.rate.sigma * 100).toFixed(1)}%p.`} 지금 금리에서 얼마나 달라지는지예요.</p>
        <Lines years={m.years} fmt={(v) => `${(v * 100).toFixed(1)}%p`} label="금리 변화 전망" band={{ lo: m.rate.p5, hi: m.rate.p95, color: HOLD }} sets={[{ v: m.rate.p50, color: HOLD }]} />
        <Table scroll={s.scroll} table={`${s.table} ${s.tight}`} stack={false}>
          <thead><tr><th>생존 확률</th>{marks(m).map((t) => <th key={t}>{t}년 뒤</th>)}</tr></thead>
          <tbody>{m.survival.map((x) => <tr key={x.id}><td>{x.name}</td>{marks(m).map((t) => <td key={t}>{pct(x.p[t])}</td>)}</tr>)}</tbody></Table>
        <p className={s.note}>{m.mortality === 'life_table' ? '통계청 생명표의 기대여명에 맞춘 근사예요. 개인의 건강은 반영하지 않아요.' : '직접 정한 상속 시점이나 조기 상속 가정을 썼어요.'}</p>
      </section>
      {conv.length > 2 && <section className={s.section}>
        <h2>계산을 늘려도 결론이 같은지 확인했어요</h2>
        <p className={s.note}>그대로 둘 때와의 순자산 차이예요. 미래 수를 늘릴수록 띠(95% 신뢰구간)가 좁아져요. 마지막 값은 {signed(conv[conv.length - 1].mean)}, 구간은 {signed(conv[conv.length - 1].lo)}에서 {signed(conv[conv.length - 1].hi)}예요. 가정이 틀릴 가능성은 들어 있지 않아요.</p>
        <Lines years={conv.map((x) => x.paths)} at={(v) => v.toLocaleString()} fmt={(v) => eok(v)} label="Monte Carlo 수렴" band={{ lo: conv.map((x) => x.lo), hi: conv.map((x) => x.hi), color: PICK }} sets={[{ v: conv.map((x) => x.mean), color: PICK }]} />
      </section>}
    </>);
}
const METHOD: Record<MethodRow['method'], [string, string]> = {
  BEAM: ['조합 탐색 + 미세 조정', '거래를 하나씩 쌓아 가며 좋은 조합만 남겨요'], LP: ['확률 선형계획 (LP)', '증여 금액과 시점을 한꺼번에 풀어요'],
  MIP: ['혼합정수계획 (MIP)', '거래 4건 이하, 한 건 1억원 이상만 허용해요'], ROBUST: ['강건 최적화', '상승률과 상속 시점이 달라도 후회가 가장 작은 답이에요'], BAYES: ['베이지안 최적화', '가장 나은 조합의 금액과 시점을 다시 찾아요'],
};
const lossText = (v: number) => (v <= 0 ? '손실 없음' : won(v));
const marks = (m: ModelView) => [5, 10, 15, 20, 30].filter((t) => t < m.years.length);

/** 최적화: 목적함수, 탐색 단계, 걸러낸 이유, 점수 비교 */
export function Optimal({ r, plan, onPick }: { r: Analysis; plan: PlanRow; onPick: (id: string) => void }) {
  const m = r.model;
  if (!m) return <section className={s.section}><p>다시 계산하면 최적화 과정을 볼 수 있어요.</p></section>;
  const name = (p: PlanRow) => planName(p, r.detail, r.names, r.benchmark_id);
  const ok = r.plans.filter((p) => p.status !== 'rejected');
  const score = (p: PlanRow) => p.metrics.wealth_mean - m.risk_aversion * Math.max(p.metrics.es95, 0) - m.liquidity_aversion * p.metrics.max_gap;
  const hold = r.plans.find((p) => p.id === r.benchmark_id)!;
  // 대출 금액 같은 세부만 다른 방법은 가장 나은 것 하나만 보여 준다
  const rows = [...ok].sort((a, b) => score(b) - score(a)).filter((p, i, xs) => xs.findIndex((q) => name(q) === name(p)) === i).slice(0, 8);
  [hold, plan].forEach((p) => { if (!rows.includes(p)) rows.push(p); });
  const drop = Object.entries(r.meta.pruned).sort((a, b) => b[1] - a[1]);
  const within = r.meta.stage1_limit;
  return (
    <>
      <section className={s.section}>
        <h2>세금을 먼저 줄이고, 그 안에서 가장 나은 방법을 골랐어요</h2>
        <ol className={s.steps}>
          <li><time>1단계</time><div><code>min E[세금]</code><div className={s.note}>가족 순자산이 줄지 않는 방법 중에서 평생 낼 세금이 가장 적은 방법을 찾아요.</div></div></li>
          <li><time>2단계</time><div><code>max E[W] − {m.risk_aversion}·CVaR₉₅ − {m.liquidity_aversion}·E[모자란 돈]</code><div className={s.note}>1단계 세금보다 {pct(r.meta.tax_tolerance)} 넘게 더 내지 않는 방법{within ? ` (세금 ${eok(within)} 이하)` : ''} 중에서, 남는 자산은 많고 위험과 현금 부족은 적은 방법을 골라요.</div></div></li>
        </ol>
      </section>
      <section className={s.section}>
        <h2>모두 {r.meta.evaluations.toLocaleString()}번 계산했어요</h2>
        <p className={s.note}>거래를 하나씩 시험하고, 좋은 것끼리 묶어 다시 시험한 뒤(beam search), 가장 나은 방법은 금액과 시점을 조금씩 바꿔 봤어요(pattern search). 처음에는 미래 {m.search_paths}가지로 빠르게 거르고, 남은 방법은 {r.meta.paths.toLocaleString()}가지로 다시 계산했어요.</p>
        <Table scroll={s.scroll} table={`${s.table} ${s.tight}`} stack={false}>
          <thead><tr><th>탐색 단계</th><th>시험한 조합</th><th>실행 가능</th><th>이 단계의 최고 점수</th></tr></thead>
          <tbody>{m.trace.map((x, i) => <tr key={i}><td>{x.step}</td><td>{x.tried.toLocaleString()}</td><td>{x.passed.toLocaleString()}</td><td>{x.best_utility == null ? '없음' : eok(x.best_utility)}</td></tr>)}</tbody></Table>
        {drop.length > 0 && <><h3 style={{ marginTop: 24 }}>걸러낸 이유</h3>
          <Table scroll={s.scroll} table={`${s.table} ${s.tight}`} stack={false}><thead><tr><th>이유</th><th>횟수</th></tr></thead><tbody>{drop.map(([c, n]) => <tr key={c}><td>{RULE[c] ?? '거래 규칙에 맞지 않음'}</td><td>{n}</td></tr>)}</tbody></Table></>}
        <p className={s.note}>모든 경우를 다 본 것은 아니라서 수학적으로 가장 좋은 답이라고 증명된 것은 아니에요.</p>
      </section>
      {m.methods && <section className={s.section}>
        <h2>{m.methods.length}가지 최적화 기법으로 따로 풀어 비교했어요</h2>
        <p className={s.note}>어떤 기법이 낸 답이든 똑같은 미래 {r.meta.paths.toLocaleString()}가지로 채점했어요. 점수가 높아도 세금이 위의 1단계 기준보다 많으면 추천에서는 빠져요.</p>
        <Table scroll={s.scroll} table={s.table}>
          <thead><tr><th>기법</th><th style={{ textAlign: 'left' }}>찾은 방법</th><th>점수</th><th>세금 변화</th><th>계산</th></tr></thead>
          <tbody>{m.methods.map((x) => { const p = r.plans.find((q) => q.id === x.plan_id && q.status !== 'rejected'); return (
            <tr key={x.method} data-on={x.plan_id === plan.id}><td><b>{METHOD[x.method][0]}</b><div className={s.note}>{METHOD[x.method][1]}</div></td>
              <td style={{ textAlign: 'left', whiteSpace: 'normal' }}>{p ? <button type="button" onClick={() => onPick(p.id)}>{name(p)}</button> : '실제로 실행할 수 있는 답이 없었어요'}</td><td><b>{p ? eok(score(p)) : '없음'}</b></td><td>{p ? signed(p.metrics.tax_vs_hold) : '없음'}</td><td>{x.evaluations}번, {x.seconds}초</td></tr>); })}</tbody></Table>
        {m.methods.some((x) => x.gap != null) && <p className={s.note}>LP와 MIP는 증여를 누구에게, 언제, 얼마나 할지만 남긴 단순한 문제에서는 가장 좋은 답임이 증명됐어요(남은 차이 {(Math.max(...m.methods.map((x) => x.gap ?? 0)) * 100).toFixed(2)}%). 그 답을 전체 세금과 현금흐름에 맞게 줄이고 다듬었기 때문에 전체 문제에서도 최고라는 뜻은 아니에요.</p>}
      </section>}
      <section className={s.section}>
        <h2>점수는 이렇게 나왔어요</h2>
        <Table scroll={s.scroll} table={s.table}>
          <thead><tr><th>방법</th><th>평균 순자산</th><th>위험 차감</th><th>현금 부족 차감</th><th>점수</th><th>세금</th></tr></thead>
          <tbody>{rows.map((p) => <tr key={p.id} data-on={p.id === plan.id}><td><button type="button" onClick={() => onPick(p.id)}>{name(p)}</button></td><td>{eok(p.metrics.wealth_mean)}</td><td>{eok(-m.risk_aversion * Math.max(p.metrics.es95, 0))}</td>
            <td>{eok(-m.liquidity_aversion * p.metrics.max_gap)}</td><td><b>{eok(score(p))}</b></td><td>{eok(p.metrics.tax_pv)}</td></tr>)}</tbody></Table>
      </section>
      <section className={s.section}>
        <h2>세금과 순자산을 함께 보면</h2>
        <p className={s.note}>왼쪽 위로 갈수록 좋아요. 위험과 현금 부족까지 따져 다른 방법에 밀리지 않으면 효율이 좋은 방법(파레토 최적)이에요.</p>
        <TradeOff plans={ok} pareto={r.pareto} selected={plan.id} benchmark={r.benchmark_id} onPick={onPick} />
      </section>
    </>);
}
